from odoo import fields, models, api

class BlanketSaleOrder(models.Model):
    _inherit = 'velocity_composite.blanket_sale'

    vc_description = fields.Char("VC Description")