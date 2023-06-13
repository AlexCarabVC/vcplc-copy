import logging
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
from itertools import groupby

_logger = logging.getLogger(__name__)

class MRPAllocation(models.Model):
    _name = 'velocity_composite.nest_serial_allocation'
    _description = 'MRP Serial Allocation'
    
    nest_id = fields.Many2one("velocity_composite.mrp_nest", "Nest", ondelete="cascade")
    production_id = fields.Many2one("mrp.production","Manufacturing Order", ondelete="cascade")
    product_id = fields.Many2one("product.product", "Product")
    stock_move_id = fields.Many2one("stock.move", "Move")
    lot_ids = fields.Many2many("stock.lot", string="Lot(s)")
    
class NestComponents(models.Model):
    _name = 'velocity_composite.mrp_nest_lines'
    _description = 'Nest Components'
    _check_company_auto = True
    
    product_id = fields.Many2one('product.product','Product', compute="_compute_product_id", store=True)
    stock_move = fields.Many2many("stock.move", string="Move")
    qty_to_consume = fields.Float("Quantity To Consume", compute="_compute_qty_to_consume", store=True)
    qty_consumed = fields.Float("Quantity Consumed")
    product_uom = fields.Many2one("uom.uom","Product UoM", related="product_id.uom_id")
    qty_ratio = fields.Float("Quantity Ratio", compute="_compute_qty_ratio", store=True)
    nest_id = fields.Many2one("velocity_composite.mrp_nest", "Nest", ondelete="cascade")
    company_id = fields.Many2one('res.company', related="nest_id.company_id", store=True)
    
    @api.depends('stock_move')
    def _compute_product_id(self):
        for record in self:
            record.product_id = False
            if record.stock_move:
                record.product_id = record.stock_move[-1].product_id
    
    @api.depends('stock_move')
    def _compute_qty_to_consume(self):
        for record in self:
            record.qty_to_consume = 0
            if record.stock_move:
                record.qty_to_consume = sum(record.stock_move.mapped('product_uom_qty'))
                
    
    @api.depends('qty_to_consume', 'qty_consumed')
    def _compute_qty_ratio(self):
        for record in self:
            record.qty_ratio = (record.qty_consumed or record.qty_to_consume)/ (record.qty_to_consume or 1) 
    
    def _prepare_stock_moves(self, source_location_id, dest_location_id, stock_move=False):
        _logger.info("Preparing Stock moves.")
        vals = {
            'name': self.product_id.display_name,
            'product_id': self.product_id.id,
            'product_uom_qty': self.qty_to_consume,
            'product_uom': self.product_id.uom_id.id,
            #'picking_id': new_picking.id,
            'state': 'draft',
            'date': fields.Datetime.now(),
            'location_id': source_location_id,
            'location_dest_id': dest_location_id,
            #'picking_type_id': new_picking.picking_type_id.id,
            #'warehouse_id': self.picking_id.picking_type_id.warehouse_id.id,
            #'origin_returned_move_id': nest_line.move_id.id,
            'move_dest_ids': [(6,0,self.stock_move.ids)],
            'propagate_cancel': False
        }
        if stock_move:
            vals['move_dest_ids'] = [(6,0, self.stock_move.mapped('move_orig_ids').ids)]
            vals['procure_method'] = 'make_to_order'
        if stock_move and stock_move.quantity_done <= self.qty_consumed:
            return False
        if stock_move and stock_move.quantity_done > self.qty_consumed:
            vals['product_uom_qty'] = stock_move.quantity_done - (self.qty_consumed or self.qty_to_consume)
        _logger.info(f"Stock Moves Prepared: {vals}")
        return vals

class MRPNest(models.Model):
    _name = 'velocity_composite.mrp_nest'
    _description = 'Nest'
    _check_company_auto = True
    
    name = fields.Char("Name", required=True, readonly=True, default=_("New"))
    product_id = fields.Many2one("product.product","Product", required=True)
    manufacturing_ids = fields.One2many("mrp.production","vc_nest_id","Manfacturing Orders")
    component_ids = fields.One2many("velocity_composite.mrp_nest_lines","nest_id","Components")
    state = fields.Selection([('Draft', 'Draft'), ('Confirmed','Confirmed'),('Close','Close')], default="Draft")
    manufacturing_order_count = fields.Integer("Manfacturing Order Count", compute="_compute_manufacturing_count")
    transfer_count = fields.Integer("Tranfer Count", compute="_compute_transfer_count")
    total_production_time = fields.Float("Over-Write Total Production time(Hrs)")
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    mrp_allocations = fields.One2many("velocity_composite.nest_serial_allocation", "nest_id", "Allocations")
    warehouse_id = fields.Many2one("stock.warehouse", required=True, ondelete='restrict', check_company=True)
    operation_type_id = fields.Many2one("stock.picking.type", required=True, ondelete='restrict', check_company=True)
    
    @api.onchange('company_id')
    def _onchange_company_id(self):
        if self.company_id:
            warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.company_id.id)], limit=1)
            self.warehouse_id = warehouse
        else:
            self.warehouse_id = False
    
    @api.onchange('warehouse_id')
    def _onchange_warehouse_id(self):
        if self.warehouse_id:
            self.operation_type_id = self.env['stock.picking.type'].search([('warehouse_id','=',self.warehouse_id.id),('vc_is_picking','=',True)], limit = 1)
            
            
    def return_picking(self, picking):
        _logger.info(f"Processing Return for Picking: {picking.display_name}")
        picking_type_id = self.operation_type_id
        if not picking_type_id or not picking_type_id.default_location_src_id or not picking_type_id.default_location_dest_id:
            raise ValidationError("Please configure the Picking Operation. Before proceding with Nest.")
        
        if picking_type_id.default_location_src_id.id == picking.location_id.id:
            return_picking = picking.copy({
                'location_id': picking.location_dest_id.id,
                'location_dest_id': picking.location_id.id,
                'vc_nest_id': self.id,
                'move_ids': list(filter(lambda x: x,
                                 map(lambda x: (0,0,
                                    x[0]._prepare_stock_moves(x[1].location_dest_id.id, 
                                                             x[1].location_id.id, 
                                                             x[1]) 
                                    ),
                                    zip(self.component_ids, picking.move_ids)
                                    )))
            })
            _logger.info(f"Processed Return for Picking: {return_picking.display_name}")
            return return_picking
        return    
        
    def _prepare_picking_vals(self):
        _logger.info("Processing Picking Vals")
        picking_type_id = self.operation_type_id
        if not picking_type_id or not picking_type_id.default_location_src_id or not picking_type_id.default_location_dest_id:
            raise ValidationError("Please configure the Picking Operation. Before proceding with Nest.")
        vals = {
            'user_id': False,
            'picking_type_id': picking_type_id.id,
            'move_type': 'direct',
            'location_id': picking_type_id.default_location_src_id.id,
            'location_dest_id': picking_type_id.default_location_dest_id.id,
            'vc_nest_id': self.id,
            'company_id': self.company_id.id
        }
        _logger.info(f"Processed Picking Vals: {vals}")
        return vals

    def _compute_transfer_count(self):
        for record in self:
            record.transfer_count = self.env['stock.picking'].sudo().search_count([('vc_nest_id','=',record.id)])
    
    def _compute_manufacturing_count(self):
        for record in self:
            record.manufacturing_order_count = len(record.manufacturing_ids)
            
    def button_add_manufacturing_orders(self):
        return {
            'name': 'Order Selection',
            'type': 'ir.actions.act_window',
            'view_type': 'form',
            'view_mode': 'form',
            'res_model': 'velocity_composite.mrp_order_selection',
            'context': {'default_nest_id': self.id},
            'target': 'new'
        }
    
    def button_reset(self):
        _logger.info(f"Reseting Nest: {self.name}")
        picking = self.env['stock.picking'].sudo().search([('vc_nest_id','=',self.id)])
        picking.unlink()
        self.mrp_allocations.unlink()
        self.manufacturing_ids.write({'vc_nest_id': False})
        self.component_ids = False
        self.state = 'Draft'
        _logger.info(f"Reseting Nest Completed: {self.name}")
            
    def button_confirm(self):
        _logger.info(f"Confirming Nest: {self.name}")
        picking = self._prepare_picking_vals()
        moves_data = []
        key = (lambda x : x.product_id.id)
        for key, group in groupby(sorted(self.manufacturing_ids.mapped('move_raw_ids'), key=key), key=key):
            moves = self.env['stock.move'].concat(*list(group))
            moves.write({'procure_method':'make_to_order'})
            nest_line_id = self.env['velocity_composite.mrp_nest_lines'].sudo().create({
                'stock_move': [(6,0, moves.ids)],
                'nest_id': self.id
            })
            moves_data.append((0,0,nest_line_id._prepare_stock_moves(picking['location_id'], picking['location_dest_id'])))
        picking['move_ids'] = moves_data
        _logger.info(f"Creating Picking {picking} for Nest Transfer: {self.name}")
        #picking['move_ids_without_package'] = moves
        self.env['stock.picking'].sudo().create(picking)
        
        #Generate Allocation Records
        for record in self.manufacturing_ids.mapped('move_raw_ids'):
            if record.product_id.tracking != 'none':
                self.env['velocity_composite.nest_serial_allocation'].sudo().create({
                    'nest_id': self.id,
                    'production_id': record.raw_material_production_id.id,
                    'product_id': record.product_id.id,
                    'stock_move_id': record.id
                })
        _logger.info(f"Allocation Records Created Nest: {self.name}")
        self.state = 'Confirmed'
        
    def button_close(self):
        _logger.info(f"Closing Nest: {self.name}")
        if not all(map(lambda x: bool(x.lot_ids), self.mrp_allocations)):
            raise ValidationError("Please allocate Lots before closing the Manufacturing Orders!")
        # Assign Serial Number
        for mo in self.manufacturing_ids:
            _logger.info(f"Closing Nest: {self.name}. Assigning Serial Number to MO.")
            if mo.state != 'done':
                mo.vc_total_production_time = self.total_production_time
                mo.qty_producing = mo.product_qty
                _logger.info(f"Closing Nest: {self.name}. Quantity {mo.qty_producing} set on MO.")
                if mo.product_tracking not in ["none",False] and not mo.lot_producing_id:    
                    mo.action_generate_serial()
                    _logger.info(f"Closing Nest: {self.name}. Serial Number: {mo.lot_producing_id.display_name} generated!")
        
        _logger.info(f"Closing Nest: {self.name}. Closing MO Stock moves")
        for record in self.mapped('component_ids'):
            for move in record.stock_move.filtered(lambda x: x.state not in ['done','cancel']):
                _logger.info(f"Closing Nest: {self.name}. Processing Move: {move.display_name}")
                move._do_unreserve()
                _logger.info(f"Closing Nest: {self.name}. Unreserved Move: {move.display_name}")
                done_qty = move.product_qty * record.qty_ratio
                done_qty = record.product_uom._compute_quantity(done_qty, move.product_uom)
                _logger.info(f"Closing Nest: {self.name}. Done Quatity {done_qty} for Move: {move.display_name}")
                move.quantity_done = done_qty
                reserve_again = (not move.move_line_ids) or any(move.move_line_ids.filtered(lambda x: x.product_id.tracking != 'none' and not (x.lot_id or x.lot_name)))
                if reserve_again:
                    _logger.info(f"Closing Nest: {self.name}. Reservation Required for move {move.display_name}")
                    if move.move_line_ids:
                        move.move_line_ids.unlink()
                    move._action_assign(force_qty=done_qty)
                    move.quantity_done = done_qty
                    
        
        #Mark MO as Closed.
        _logger.info(f"Closing Nest: {self.name}. Closing MOs")
        for mo in self.manufacturing_ids:
            if mo.state != 'done':
                _logger.info(f"Closing Nest: {self.name}. Processing MO: {mo.display_name}")
                res = mo.button_mark_done()
                _logger.info(f"Closing Nest: {self.name}. MO: {mo.display_name} marked as done.")
                if res is not True:
                    _logger.error(f"Closing Nest: {self.name}. Processing MO: {mo.display_name}. Error: {res}")
                    return res
        picking = self.env['stock.picking'].sudo().search([('vc_nest_id','=',self.id), ('state','=','done')], order='id desc', limit=1)
        self.return_picking(picking)
        self.state = 'Close'
        
    def unlink(self):
        for record in self:
            if record.state == 'Confirmed':
                raise ValidationError("Cannot delete Confirmed Nest!")
        return super(MRPNest, self).unlink()
    
    @api.model
    def create(self, vals):
        vals['name'] = self.env['ir.sequence'].next_by_code('velocity_composite.mrp_nest')
        return super(MRPNest,self).create(vals)