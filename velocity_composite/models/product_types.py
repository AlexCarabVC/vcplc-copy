from odoo import api, fields, models

class ProductTypes(models.Model):
    _name = 'velocity_composite.product_types'
    _description = 'Refrigeration Types'
    
    name = fields.Char("Name", required=True)
    active = fields.Boolean(string='Active', default=True)
    default_life = fields.Float("Default Shelf Life(Mins)")
    product_tracking = fields.Boolean("Tracking Enabled", default=False)
    product_life = fields.Boolean("Show Product Life", default=True)
    specification_id = fields.Many2one('velocity_composite.specifications', "Specification", required=True)