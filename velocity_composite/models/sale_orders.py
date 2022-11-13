from odoo import fields, models, api

class SaleOrder(models.Model):
    _inherit = 'sale.order'
    
    blanket_sale_id = fields.Many2one("velocity_composite.blanket_sale", "Blanket Sale")
    
    