from odoo import models, fields, api

class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    picking_operation = fields.Many2one('stock.picking.type', related='company_id.vc_picking_operation', string="Picking Operation", readonly=False)
    