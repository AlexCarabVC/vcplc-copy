from odoo import api, models, _
from odoo.exceptions import UserError


class MasterKitSummaryFreezerReport(models.AbstractModel):
    _name = 'report.velocity_composite.report_master_kit_summary_freezer'
    _description = 'Master Kit Summary Freezer Report'

    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env['mrp.production'].browse(docids)
        for doc in docs:
            if doc.state != 'done':
                raise UserError(_('Manufacturing order is not done yet !'))
            if not self.user_has_groups('velocity_composite.group_kit_passport_user'):
                lots = doc.mapped('move_raw_ids.lot_ids')
                for lot in lots:
                    if lot.vc_remaining_life_hrs < 120:
                        raise UserError(_('Life of product is less than 120 hours!'))
        return {
            'doc_ids': docs.ids,
            'doc_model': 'mrp.production',
            'docs': docs
        }
