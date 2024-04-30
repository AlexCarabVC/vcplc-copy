from odoo import api, models, _
from odoo.exceptions import UserError


class KitPassportReport(models.AbstractModel):
    _name = 'report.velocity_composite.report_kit_passport'
    _description = 'Kit Passport Report'

    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env['stock.lot'].browse(docids)
        for doc in docs:
            product_delivery_hours = doc.product_id.vc_delivery_hours
            if not self.user_has_groups('velocity_composite.group_kit_passport_user') and doc.vc_remaining_life_hrs < product_delivery_hours:
                raise UserError(_('Life of product is less than the required delivery hours!'))
        return {
            'doc_ids': docs.ids,
            'doc_model': 'stock.lot',
            'docs': docs
        }
