from odoo import fields, models, api

class MRPOrderSelection(models.TransientModel):
    _name = 'velocity_composite.mrp_order_selection'
    _description = 'Order Selection'
    
    nest_id = fields.Many2one("velocity_composite.mrp_nest","Nest")
    product_id = fields.Many2one("product.product","Product", related="nest_id.product_id")
    mrp_ids = fields.Many2many("mrp.production",string="Production Orders")
    company_id = fields.Many2one("res.company","Company", related="nest_id.company_id")
    
    def button_confirm(self):
        for record in self:
            record.mrp_ids.write({'vc_nest_id': record.nest_id.id})