# -*- coding: utf-8 -*-
from odoo import api, models


class ReportFinishedGoodsDeliveryLabel(models.AbstractModel):
    _name = "report.velocity_composite.fg_deliv_lbl"
    _description = "Finished Goods Delivery Label (Single Product Only)"

    @api.model
    def _get_label_outputs(self, product):
        return int(getattr(product, "vc_label_outputs", 1) or 1)

    @api.model
    def _make_label_payload(self, production):
        lot = production.lot_producing_id
        product = production.product_id
        lot_name = lot.name if lot else ""

        return {
            "type": "label",
            "lot_name": lot_name,
            "default_code": product.default_code or "",
            "description_sale": product.description_sale or "",
            "product_name": product.name or "",
            # barcode: lot if present else product barcode else default_code
            "barcode_value": lot_name or product.barcode or product.default_code or "",
        }

    @api.model
    def _get_report_values(self, docids, data=None):
        productions = self.env["mrp.production"].browse(docids)
        labels = []

        for mo in productions:
            qty = self._get_label_outputs(mo.product_id)
            payload = self._make_label_payload(mo)
            for _ in range(max(qty, 0)):
                labels.append(payload)

        return {
            "doc_ids": productions.ids,
            "doc_model": "mrp.production",
            "docs": productions,
            "labels": labels,
        }
