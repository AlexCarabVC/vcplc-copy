from odoo import api, fields, models, _

class Specifications(models.Model):
    _name = 'velocity_composite.specifications'
    _description = 'Specifications'
    
    name = fields.Char("Name", required=True)
    active = fields.Boolean(string='Active', default=True)
    max_temp = fields.Float("Max Temp Threshold", required=True)