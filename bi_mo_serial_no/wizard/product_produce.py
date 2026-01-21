# -*- coding: utf-8 -*-
# Part of Browseinfo. See LICENSE file for full copyright and licensing details.

from datetime import datetime

from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.tools import float_compare
import base64
import xlrd
import logging
_logger = logging.getLogger(__name__)

class MrpProductProduce(models.TransientModel):
    _name = "mrp.product.produce"
    _description = "Record Production"
    _inherit = ["mrp.abstract.workorder"]

    @api.model
    def default_get(self, fields):
        res = super(MrpProductProduce, self).default_get(fields)
        production = self.env['mrp.production']
        production_id = self.env.context.get('default_production_id') or self.env.context.get('active_id')
        if production_id:
            production = self.env['mrp.production'].browse(production_id)
        if production.exists():
            serial_finished = (production.product_id.tracking == 'serial')
            todo_uom = production.product_uom_id.id
            todo_quantity = self._get_todo(production)
            if serial_finished:
                todo_quantity = 1.0
                if production.product_uom_id.uom_type != 'reference':
                    todo_uom = self.env['uom.uom'].search(
                        [('category_id', '=', production.product_uom_id.category_id.id),
                         ('uom_type', '=', 'reference')]).id
            if 'production_id' in fields:
                res['production_id'] = production.id
            if 'product_id' in fields:
                res['product_id'] = production.product_id.id
            if 'product_uom_id' in fields:
                res['product_uom_id'] = todo_uom
            if 'serial' in fields:
                res['serial'] = bool(serial_finished)
            if 'qty_producing' in fields:
                res['qty_producing'] = todo_quantity
            if 'consumption' in fields:
                res['consumption'] = 'flexible'
            if 'is_lot' in fields and production.product_id.tracking == 'lot':
                res['is_lot'] = True

            if 'actual_product_qty' in fields:
                res['actual_product_qty'] = production.product_qty

            if 'count_qty_producing' in fields:
                res['count_qty_producing'] = production.product_qty
        return res

    serial = fields.Boolean('Requires Serial')
    is_lot = fields.Boolean('Is LOT', default=False)

    product_tracking = fields.Selection(related="product_id.tracking")
    is_pending_production = fields.Boolean(compute='_compute_pending_production')

    move_raw_ids = fields.One2many(related='production_id.move_raw_ids', string="PO Components")
    move_finished_ids = fields.One2many(related='production_id.move_finished_ids')

    raw_workorder_line_ids = fields.One2many('mrp.product.produce.line',
                                             'raw_product_produce_id', string='Components')
    finished_workorder_line_ids = fields.One2many('mrp.product.produce.line',
                                                  'finished_product_produce_id', string='By-products')
    production_id = fields.Many2one('mrp.production', 'Manufacturing Order',
                                    required=True, ondelete='cascade')
    lot_id = fields.Many2one('stock.lot', string='Lot', required=False)
    import_file = fields.Binary(string='File To Import')
    file_name = fields.Char("File Name")
    to_serial_number_generator = fields.Selection([('batch', 'Create Batch Serial Number '), ('import_file', 'File To Import')], default='batch')
    actual_product_qty = fields.Float('Actual Qty')
    count_qty_producing = fields.Float('Qty Producing')

    def import_xls_file(self):
        if not self.import_file:
            raise UserError('Please select the file.')

        data = base64.decodebytes(self.import_file)
        workbook = xlrd.open_workbook(file_contents=data)
        worksheet = workbook.sheet_by_index(0)

        production_id = self.env.context.get('default_production_id') or self.env.context.get('active_id')
        production = self.env['mrp.production'].browse(production_id)

        lot_list = []
        for row in range(worksheet.nrows):
            for col in range(worksheet.ncols):
                lot_number = worksheet.cell_value(row, col)
                if not lot_number:
                    continue

                lot_serial = self.env['stock.lot'].create({
                    'name': lot_number,
                    'product_id': production.product_id.id,
                    'company_id': production.company_id.id,
                })

                lot_list.append(lot_serial)

        if not lot_list:
            raise UserError("No LOT numbers found in file.")

        for lot in lot_list:
            self.qty_producing = 1.0
            self.finished_lot_id = lot

            production.write({
                'producing_quantity': (production.producing_quantity or 0.0) + 1.0,
                'qty_producing': (production.qty_producing or 0.0) + 1.0,
                'is_producing_qty': True,
            })

            try:
                if self.raw_workorder_line_ids:
                    self.raw_workorder_line_ids.unlink()
                if self.finished_workorder_line_ids:
                    self.finished_workorder_line_ids.unlink()
            except Exception:
                pass

            line_values = self._update_workorder_lines()
            for vals in line_values.get('to_create', []):
                self.env['mrp.product.produce.line'].create(vals)
            for line, vals in line_values.get('to_update', {}).items():
                try:
                    line.write(vals)
                except Exception:
                    pass

            self._record_production()

        try:
            production.invalidate_model(['move_raw_ids', 'move_finished_ids'])
        except Exception as e:
            _logger.warning("Could not invalidate production model cache: %s", e)

        moves = production.move_raw_ids | production.move_finished_ids
        if moves:
            try:
                moves.invalidate_model(['product_uom_qty', 'quantity_done', 'unit_factor'])
            except Exception as e:
                _logger.warning("Could not invalidate moves model cache: %s", e)

        move_lines = moves.mapped('move_line_ids')
        if move_lines:
            try:
                move_lines.invalidate_model(['qty_done', 'reserved_uom_qty', 'lot_id', 'lot_produced_ids'])
            except Exception as e:
                _logger.warning("Could not invalidate move_lines model cache: %s", e)

        try:
            if hasattr(production, '_compute_raw_material_status'):
                production._compute_raw_material_status()
        except Exception as e:
            _logger.warning("Error while calling _compute_raw_material_status(): %s", e)

        try:
            if hasattr(production, '_compute_state'):
                production._compute_state()
        except Exception as e:
            _logger.warning("Error while calling _compute_state(): %s", e)
        return {'type': 'ir.actions.act_window_close'}


    @api.depends('qty_producing')
    def _compute_pending_production(self):
        """ Compute if it exits remaining quantity once the quantity on the
        current wizard will be processed. The purpose is to display or not
        button 'continue'.
        """
        for product_produce in self:
            remaining_qty = product_produce._get_todo(product_produce.production_id)
            product_produce.is_pending_production = remaining_qty - product_produce.qty_producing > 0.0

    def create_all_qty(self):
        """ to create all qty using batch serial number """
        count = self.qty_producing
        self.qty_producing = 1
        for i in range(int(count)):
            self.continue_production()

    def continue_production(self):
        """ Save current wizard and directly opens a new. """
        self.ensure_one()
        self._check_company()
        company = self.env.company
        result = self.env['res.config.settings'].sudo().search([], order="id desc", limit=1)

        if result.apply_method == "global":
            digit = result.digits_serial_no
            prefix = result.prefix_serial_no
        else:
            digit = self.product_id.digits_serial_no
            prefix = self.product_id.prefix_serial_no

        if self.production_id.producing_quantity != 0:
            serial_no = company.serial_no + 1
        else:
            serial_no = company.serial_no
        serial_no_digit = len(str(company.serial_no))

        diffrence = abs(serial_no_digit - digit)
        if diffrence > 0:
            no = "0"
            for i in range(diffrence - 1):
                no = no + "0"
        else:
            no = ""

        if prefix != False:
            lot_no = prefix + no + str(serial_no)
        else:
            lot_no = str(serial_no)
        company.sudo().update({'serial_no': serial_no})
        if self.production_id.producing_quantity == 0:
            self.finished_lot_id = self.production_id.lot_producing_id.id
        else:
            lot_serial_no = self.env['stock.lot'].create(
                {'name': lot_no, 'product_id': self.product_id.id, 'company_id': self.env.company.id})
            self.finished_lot_id = lot_serial_no
        """ Save the current wizard and go back to the MO. """
        # self.ensure_one()
        # production = self.env['mrp.production']
        production_id = self.env.context.get('default_production_id') or self.env.context.get('active_id')

        if production_id:
            production = self.env['mrp.production'].browse(production_id)
            production.write({'producing_quantity': (production.qty_producing + self.qty_producing),
                              'is_producing_qty': True})
            production.write({'qty_producing': production.producing_quantity})

            if production.product_tracking == 'serial' :
                
                for line in production.move_raw_ids:
            
                    for wizard_line in self.raw_workorder_line_ids :
            
                        if line.product_id.id == wizard_line.product_id.id :
                            if line.product_id.tracking == 'serial':
                                line.write({
                                    'product_uom_qty': self.qty_producing,
                                    'quantity_done' :self.qty_producing,
                                })
                            else:
                                line.write({
                                    'product_uom_qty': (self.qty_producing * wizard_line.qty_to_consume)/self.actual_product_qty,
                                    'quantity_done' :(self.qty_producing * wizard_line.qty_to_consume)/self.actual_product_qty,
                                })
                            if line.product_id.tracking == 'lot' :
                                line.move_line_ids.write({
                                    'lot_id':wizard_line.lot_id.id,
                                    'qty_done':(self.qty_producing * wizard_line.qty_to_consume)/self.actual_product_qty ,
                                    })
                            elif line.product_id.tracking == 'serial' :
                                line.move_line_ids.write({
                                    'lot_id':wizard_line.lot_id.id,
                                    'qty_done':self.qty_producing,
                                    })
            elif production.product_tracking == 'lot' :
                for line in production.move_raw_ids:
            
                    for wizard_line in self.raw_workorder_line_ids :
            
                        if line.product_id.id == wizard_line.product_id.id :
                            if line.product_id.tracking == 'serial':
                                line.write({
                                    'product_uom_qty': self.qty_producing,
                                    'quantity_done' :self.qty_producing,
                                })
                            else:
                                line.write({
                                    'product_uom_qty': (self.qty_producing * wizard_line.qty_to_consume)/self.actual_product_qty,
                                    'quantity_done' :(self.qty_producing * wizard_line.qty_to_consume)/self.actual_product_qty,
                                })
                            if line.product_id.tracking == 'lot' :
                                line.move_line_ids.write({
                                    'lot_id':wizard_line.lot_id.id,
                                    'qty_done':(self.qty_producing * wizard_line.qty_to_consume)/self.actual_product_qty ,
                                    })
                            elif line.product_id.tracking == 'serial' :
                                line.move_line_ids.write({
                                    'lot_id':wizard_line.lot_id.id,
                                    'qty_done':self.qty_producing,
                                    })
       

        self._record_cont_production()
        action = self.production_id.open_produce_product()
        action['context'] = {'default_production_id': self.production_id.id}
        return action

    def action_generate_serial(self):
        self.ensure_one()
        product_produce_wiz = self.env.ref('mrp.view_mrp_product_produce_wizard', False)
        self.finished_lot_id = self.env['stock.lot'].create({
            'product_id': self.product_id.id,
            'company_id': self.production_id.company_id.id
        })
        return {
            'name': _('Produce'),
            'type': 'ir.actions.act_window',
            'view_mode': 'form',
            'res_model': 'mrp.product.produce',
            'res_id': self.id,
            'view_id': product_produce_wiz,
            'target': 'new',
        }

    def do_produce(self):
        self._check_company()
        company = self.env.company
        result = self.env['res.config.settings'].sudo().search([], order="id desc", limit=1)

        if result.apply_method == "global":
            digit = result.digits_serial_no
            prefix = result.prefix_serial_no
        else:
            digit = self.product_id.digits_serial_no
            prefix = self.product_id.prefix_serial_no

        if self.production_id.producing_quantity != 0:
            serial_no = company.serial_no + 1
        else:
            serial_no = company.serial_no
        serial_no_digit = len(str(company.serial_no))

        diffrence = abs(serial_no_digit - digit)
        if diffrence > 0:
            no = "0"
            for i in range(diffrence - 1):
                no = no + "0"
        else:
            no = ""

        if prefix != False:
            lot_no = prefix + no + str(serial_no)
        else:
            lot_no = str(serial_no)
        company.sudo().update({'serial_no': serial_no})
        if self.production_id.producing_quantity == 0:
            self.finished_lot_id = self.production_id.lot_producing_id.id
        else:
            lot_serial_no = self.env['stock.lot'].create(
                {'name': lot_no, 'product_id': self.product_id.id, 'company_id': self.env.company.id})
            self.finished_lot_id = lot_serial_no
        """ Save the current wizard and go back to the MO. """
        # self.ensure_one()
        production = self.env['mrp.production']
        production_id = self.env.context.get('default_production_id') or self.env.context.get('active_id')

        if production_id:
            production = self.env['mrp.production'].browse(production_id)
            production.write(
                {'producing_quantity': (production.producing_quantity + self.qty_producing), 'is_producing_qty': True})
            production.write({'qty_producing': production.producing_quantity})
        self._record_production()
        if production_id:
            production = self.env['mrp.production'].browse(production_id)
            if production.qty_producing == production.product_qty:
                production.write({'state': 'to_close'})

        return {
            'type': 'ir.actions.act_window_close'

        }

    def _get_todo(self, production):
        """ This method will return remaining todo quantity of production. """
        main_product_moves = production.move_finished_ids.filtered(
            lambda x: x.product_id.id == production.product_id.id)
        todo_quantity = production.product_qty - sum(main_product_moves.mapped('quantity_done'))
        todo_quantity = todo_quantity if (todo_quantity > 0) else 0
        return todo_quantity


    def _record_cont_production(self):
        # Check all the product_produce line have a move id (the user can add product
        # to consume directly in the wizard)
        for line in self._workorder_line_ids():
            if not line.move_id:
                # Find move_id that would match
                if line.raw_product_produce_id:
                    moves = line.raw_product_produce_id.move_raw_ids
                else:
                    moves = line.finished_product_produce_id.move_finished_ids
                move_id = moves.filtered(
                    lambda m: m.product_id == line.product_id and m.state not in ('done', 'cancel'))
                if not move_id:
                    # create a move to assign it to the line
                    production = line._get_production()
                    if line.raw_product_produce_id:
                        values = {
                            'name': production.name,
                            'reference': production.name,
                            'product_id': line.product_id.id,
                            'product_uom': line.product_uom_id.id,
                            'location_id': production.location_src_id.id,
                            'location_dest_id': self.product_id.property_stock_production.id,
                            'raw_material_production_id': production.id,
                            'group_id': production.procurement_group_id.id,
                            'origin': production.name,
                            'state': 'confirmed',
                            'company_id': production.company_id.id,
                        }
                    else:
                        values = production._get_finished_move_value(line.product_id.id, 0, line.product_uom_id.id)
                    move_id = self.env['stock.move'].create(values)
                line.move_id = move_id.id

        # because of an ORM limitation (fields on transient models are not
        # recomputed by updates in non-transient models), the related fields on
        # this model are not recomputed by the creations above
        self.invalidate_cache(['move_raw_ids', 'move_finished_ids'])

        # Save product produce lines data into stock moves/move lines
        for wizard in self:
            quantity = wizard.qty_producing
            if float_compare(quantity, 0, precision_digits=self.product_uom_id.rounding) <= 0:
                raise UserError(
                    _("The production order for '%s' has no quantity specified.") % self.product_id.display_name)
    
        self.production_id.filtered(lambda mo: mo.state == 'confirmed').write({
            'date_start': datetime.now(),
        })

    def _record_production(self):
        # Check all the product_produce line have a move id (the user can add product
        # to consume directly in the wizard)
        for line in self._workorder_line_ids():
            if not line.move_id:
                # Find move_id that would match
                if line.raw_product_produce_id:
                    moves = line.raw_product_produce_id.move_raw_ids
                else:
                    moves = line.finished_product_produce_id.move_finished_ids
                move_id = moves.filtered(
                    lambda m: m.product_id == line.product_id and m.state not in ('done', 'cancel'))
                if not move_id:
                    # create a move to assign it to the line
                    production = line._get_production()
                    if line.raw_product_produce_id:
                        values = {
                            'name': production.name,
                            'reference': production.name,
                            'product_id': line.product_id.id,
                            'product_uom': line.product_uom_id.id,
                            'location_id': production.location_src_id.id,
                            'location_dest_id': self.product_id.property_stock_production.id,
                            'raw_material_production_id': production.id,
                            'group_id': production.procurement_group_id.id,
                            'origin': production.name,
                            'state': 'confirmed',
                            'company_id': production.company_id.id,
                        }
                    else:
                        values = production._get_finished_move_value(line.product_id.id, 0, line.product_uom_id.id)
                    move_id = self.env['stock.move'].create(values)
                line.move_id = move_id.id

        # because of an ORM limitation (fields on transient models are not
        # recomputed by updates in non-transient models), the related fields on
        # this model are not recomputed by the creations above
        self.invalidate_cache(['move_raw_ids', 'move_finished_ids'])

        # Save product produce lines data into stock moves/move lines
        for wizard in self:
            quantity = wizard.qty_producing
            if float_compare(quantity, 0, precision_digits=self.product_uom_id.rounding) <= 0:
                raise UserError(
                    _("The production order for '%s' has no quantity specified.") % self.product_id.display_name)
        self._update_finished_move()
        self._update_moves()
        self.production_id.filtered(lambda mo: mo.state == 'confirmed').write({
            'date_start': datetime.now(),
        })

class MrpProductProduceLine(models.TransientModel):
    _name = 'mrp.product.produce.line'
    _inherit = ["mrp.abstract.workorder.line"]
    _description = "Record production line"

    raw_product_produce_id = fields.Many2one('mrp.product.produce', 'Component in Produce wizard')
    finished_product_produce_id = fields.Many2one('mrp.product.produce', 'Finished Product in Produce wizard')

    @api.model
    def _get_raw_workorder_inverse_name(self):
        return 'raw_product_produce_id'

    @api.model
    def _get_finished_workoder_inverse_name(self):
        return 'finished_product_produce_id'

    def _get_final_lots(self):
        product_produce_id = self.raw_product_produce_id or self.finished_product_produce_id
        return product_produce_id.finished_lot_id | product_produce_id.finished_workorder_line_ids.mapped('lot_id')

    def _get_production(self):
        product_produce_id = self.raw_product_produce_id or self.finished_product_produce_id
        return product_produce_id.production_id

    @api.onchange('lot_id')
    def _onchange_lot_id(self):
        """ When the user is encoding a produce line for a tracked product, we apply some logic to
        help him. This onchange will automatically switch `qty_done` to 1.0.
        """
        if self.product_id.tracking == 'serial':
            if self.lot_id:
                self.qty_done = 1
            else:
                self.qty_done = 0
