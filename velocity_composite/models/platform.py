from odoo import models, fields, api

class Platform(models.Model):
    _name = 'velocity_composite.platform'
    _description = 'Platform'

    name = fields.Char(required=True, translate=True)