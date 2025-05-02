from odoo import fields, models, api
class ResPartner(models.Model):
    _inherit = 'res.partner'

    velocity_supplier_code = fields.Char(
        string="Velocity Supplier Code",
        help="Unique supplier code issued by the customer to Velocity"
    )

    @api.model
    def _commercial_fields(self):
        return super()._commercial_fields() + ['velocity_supplier_code']