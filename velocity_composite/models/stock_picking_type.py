from odoo import fields, models, api

class StockPickingType(models.Model):
    _inherit = 'stock.picking.type'
    
    vc_is_picking = fields.Boolean("Used for Picking?")