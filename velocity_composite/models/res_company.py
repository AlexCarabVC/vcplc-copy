from odoo import fields, models, api

class Companies(models.Model):
    _inherit = 'res.company'
    
    vc_picking_operation = fields.Many2one('stock.picking.type', 'Picking Operation')
    
    