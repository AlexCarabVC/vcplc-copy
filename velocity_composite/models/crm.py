from odoo import models, fields, api


class Leads(models.Model):
    _inherit = 'crm.lead'

    vc_platform = fields.Many2one('velocity_composite.platform','Platform')
    vc_industry = fields.Many2one('velocity_composite.industry','Industry')
    vc_prodcategory = fields.Many2one('velocity_composite.product_categories','VC Product Category')
    vc_shipset_value = fields.Monetary('Shipset Value', currency_field='company_currency',)