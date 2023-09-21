import logging
from odoo import models, fields, api, _
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)

class NestClosureLines(models.TransientModel):
    _name = 'velocity_composite.nest_closure_lines'
    
    product_id = fields.Many2one("product.product", "Product")
    location_id = fields.Many2one("stock.location","Source Location")
    lot_id = fields.Many2one("stock.lot","Lot/Serial Number")
    quantity = fields.Float("Quantity", default=0)
    per_unit_quantity = fields.Float("Per Order Quantity", compute="_compute_per_unit_quantity", store=True)
    nest_closure_id = fields.Many2one("velocity_composite.nest_closure", "Nest Closure")
    company_id = fields.Many2one("res.company","Company", related="nest_closure_id.nest_id.company_id", store=True)
    vc_total_lot_quantity = fields.Float("Total Lot Quantity", compute="_compute_available_quantity", store=True)
    
    @api.depends('lot_id','location_id')
    def _compute_available_quantity(self):
        for record in self:
            record.vc_total_lot_quantity = 0
            if record.lot_id and record.location_id:
                record.vc_total_lot_quantity = self.env['stock.quant']._get_available_quantity(product_id=record.product_id, location_id=record.location_id, lot_id=record.lot_id, strict=True,allow_negative=True)
    
    
    
    @api.depends('quantity')
    def _compute_per_unit_quantity(self):
        for record in self:
            record.per_unit_quantity = round(record.quantity / (len(record.nest_closure_id.production_ids) or 1), 2)

class NestClosureLines(models.TransientModel):
    _name = 'velocity_composite.nest_closure'
    
    nest_id = fields.Many2one("velocity_composite.mrp_nest", "Nest")
    production_ids = fields.Many2many("mrp.production",string="Production Orders")
    line_ids = fields.One2many("velocity_composite.nest_closure_lines", "nest_closure_id", "Closure Lines")
    
    @api.onchange('nest_id')
    def _onchange_nest_id(self):
        self.ensure_one()
        lines = [(0,0,{
            'product_id': component.product_id.id,
            }) for component in self.nest_id.component_ids]
        self.line_ids = lines
    
    def button_confirm(self):
        if self.nest_id.state != 'Confirmed':
            raise ValidationError("Nest is not in Confirmed stage! Please move the nest before starting with Manufacturing Orders")
        if any(filter(lambda x: x.vc_total_lot_quantity == 0, self.line_ids)):
            raise ValidationError("Cannot close Manufacturing Order, please first move the stock to correct location!")
        for mo in self.production_ids:
            if mo.state != 'done':
                _logger.info(f"Closing MO: {mo.name}. Assigning Serial Number to MO.")
                for raw_move in mo.move_raw_ids:
                    components = self.line_ids.filtered(lambda x: x.product_id.id == raw_move.product_id.id and x.quantity > 0)
                    if not components:
                        raise ValidationError(_(f"Product {raw_move.product_id.display_name} is not allocated!"))
                    _logger.info(f"Closing MO: {mo.name}. Component {raw_move.product_id.name} found!")
                    raw_move.move_line_ids.sudo().unlink()
                    _logger.info(f"Closing MO: {mo.name}. Stock Move Links Unlinked")
                    for component in components:
                        new_move = raw_move.sudo()._prepare_move_line_vals()
                        new_move['lot_id'] = component.lot_id.id
                        new_move['location_id'] = component.location_id.id
                        new_move['qty_done'] = component.per_unit_quantity
                        self.env['stock.move.line'].sudo().create(new_move)
                        _logger.info(f"Closing MO: {mo.name}. Created Move lines with value {new_move}")
                        nest_component = self.nest_id.component_ids.filtered(lambda x: x.product_id.id == component.product_id.id)
                        if nest_component:
                            nest_component.qty_consumed += component.per_unit_quantity
                
                    #raw_move.quantity_done = done_qty
                
                mo.vc_total_production_time = self.nest_id.total_production_time
                mo.qty_producing = mo.product_qty
                _logger.info(f"Closing MO: {mo.name}. Quantity {mo.qty_producing} set on MO.")
                if mo.product_tracking not in ["none",False] and not mo.lot_producing_id:    
                    mo.action_generate_serial()
                    _logger.info(f"Closing MO: {mo.name}. Serial Number: {mo.lot_producing_id.display_name} generated!")

                res = mo.with_context({'skip_immediate':True, 'skip_consumption': True, 'skip_backorder': True}).button_mark_done()
                _logger.info(f"Closing MO: {mo.name}. Marked as done.")
                if res is not True:
                    _logger.error(f"Closing MO: {mo.display_name}. Error: {res}")
                    return res
        if all(list(map(lambda x: x == 'done', self.nest_id.manufacturing_ids.mapped('state')))):
            self.nest_id.state = 'To Close'