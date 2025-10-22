from odoo import api, models

class ReportMKTSerialLabel(models.AbstractModel):
    _name = 'report.velocity_composite.mkt_serial_label_document'
    _description = 'MKT Serial Label (master + child serials + product refs)'

    @api.model
    def _get_report_values(self, docids, data=None):
        mo_model = self.env['mrp.production']
        docs = mo_model.browse(docids)

        def get_children(parent_mo):
            kids = mo_model.browse()
            if 'child_mo_ids' in parent_mo._fields and parent_mo.child_mo_ids:
                kids |= parent_mo.child_mo_ids
            for fname, field in mo_model._fields.items():
                if getattr(field, 'type', None) == 'many2one' and getattr(field, 'comodel_name', '') == 'mrp.production':
                    kids |= mo_model.search([(fname, '=', parent_mo.id)])
            if not kids and 'origin' in mo_model._fields:
                kids |= mo_model.search([('origin', '=', parent_mo.name)])
            return kids.sorted(key=lambda r: r.name)

        lines = []
        for mo in docs:
            children = get_children(mo)
            lines.append({
                'master_serial': mo.lot_producing_id.name if mo.lot_producing_id else '',
                'children': [{
                    'serial': (cmo.lot_producing_id.name if cmo.lot_producing_id else ''),
                    'prod_name': cmo.product_id.name or '',
                    'default_code': cmo.product_id.default_code or '',
                    'customer_part': getattr(cmo.product_id, 'vc_customer_part_no', '') or '',
                } for cmo in children],
            })
        return {'docs': docs, 'lines': lines}
