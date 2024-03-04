from odoo import models, fields, api

class Industry(models.Model):
    _name = 'velocity_composite.industry'
    _description = 'Industry'

    name = fields.Char(required=True, translate=True)
    active = fields.Boolean(string='Active', default=True)