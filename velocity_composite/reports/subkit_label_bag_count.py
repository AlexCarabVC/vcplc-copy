# -*- coding: utf-8 -*- 
import re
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
            product = mo.product_id
            plies = getattr(product, "vc_ply_ids", self.env["velocity_composite.ply"])
        
            has_r = False
            for ply in plies:
                flag = (getattr(ply, "vc_rolled_flag", "") or "").strip()
                if not flag.startswith("R"):
                    continue
                if re.match(r"^R(\d+)$", flag):
                    has_r = True
                    break
        
            # If no qualifying R plies exist, do not print any labels for this product
            if not has_r:
                continue

            total = self._get_label_outputs(product)

            # Only suppress the "1 of 1" scenario (do NOT change other behavior)
            if total <= 1:
                continue
            
            for idx in range(1, total + 1):
                labels.append({
                    "x": idx,
                    "y": total,
                    "lot_producing_id": mo.lot_producing_id.name or "",
                    "default_code": product.default_code or "",
                })

        return {
            "doc_ids": productions.ids,
            "doc_model": "mrp.production",
            "docs": productions,
            "labels": labels,
        }
