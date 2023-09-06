from odoo import models, fields, api


class NestClosureLines(models.TransientModel):
    _name = 'velocity_composite.nest_closure_lines'
    
    product_id = fields.Many2one("product.product", "Product")
    location_id = fields.Many2one("stock.location","Source Location")
    lot_id = fields.Many2one("stock.lot","Lot/Serial Number")
    quantity = fields.Float("Quantity", defaul=0)
    per_unit_quantity = fields.Float("Per Order Quantity", compute="_compute_per_unit_quantity", store=True)
    nest_closure_id = fields.Many2one("velocity_composite.nest_closure","Nest Closure")
    
    @api.depends('quantity')
    def _compute_per_unit_quantity(self):
        for record in self:
            record.per_unit_quantity = record.quantity / (len(record.nest_closure_id.production_ids) or 1)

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
            })for component in self.nest_id.component_ids]
        self.line_ids = lines
    
    def button_confirm(self):
        pass
    
    
    
    