from odoo import models, fields, api

class VcProductCategories(models.Model):
    _name = 'velocity_composite.product_categories'
    _description = 'Vc Product Categories'

    name = fields.Char(required=True, translate=True)
    active = fields.Boolean(string='Active', default=True)