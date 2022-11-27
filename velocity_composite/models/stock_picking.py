from odoo import models, fields, api

class StockBatchPicking(models.Model):
    _inherit = 'stock.picking'
    
    vc_nest_id = fields.Many2one("velocity_composite.mrp_nest","Nest", copy=False)
    
    