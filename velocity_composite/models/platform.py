from odoo import models, fields, api

class Platform(models.Model):
    _name = 'velocity_composite.platform'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _description = 'Platform'

    name = fields.Char(required=True, translate=True)
    active = fields.Boolean(string='Active', default=True)