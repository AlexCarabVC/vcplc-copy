# -*- coding: utf-8 -*-
from odoo import api, models


class ReportSubkitLabelBagCount(models.AbstractModel):
    _name = "report.velocity_composite.subkit_bag_count"
    _description = "Subkit Label - Bag Count (X of Y Only)"

    @api.model
    def _get_label_outputs(self, product):
        return int(getattr(product, "vc_label_outputs", 1) or 1)

    @api.model
    def _get_report_values(self, docids, data=None):
        productions = self.env["mrp.production"].browse(docids)
        labels = []

        for mo in productions:
            total = self._get_label_outputs(mo.product_id)
            for idx in range(1, total + 1):
                labels.append({
                    "x": idx,
                    "y": total,
                })

        return {
            "doc_ids": productions.ids,
            "doc_model": "mrp.production",
            "docs": productions,
            "labels": labels,
        }
