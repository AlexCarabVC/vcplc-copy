# -*- coding: utf-8 -*-
import re
from odoo import api, models


class ReportRolledPlyLabel(models.AbstractModel):
    _name = "report.velocity_composite.rolled_ply_label_template"
    _description = "Rolled Ply Label (grouped by R cores)"

    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env["mrp.production"].browse(docids)

        # Tune this. 6 is conservative for your 57x32 label with wrapped ply line.
        PLY_ITEMS_PER_LABEL = 6

        labels = []
        for doc in docs:
            product = doc.product_id
            tmpl = product.product_tmpl_id

            cutting_programme = (getattr(product, "vc_cutting_programme", "") or "").strip()
            sales_desc = (getattr(tmpl, "description_sale", "") or "").strip()
            internal_notes = (getattr(tmpl, "description", "") or "").strip()

            plies = getattr(product, "vc_ply_ids", self.env["velocity_composite.ply"])

            groups = {}
            r_numbers = set()

            for ply in plies:
                flag = (getattr(ply, "vc_rolled_flag", "") or "").strip()
                if not flag.startswith("R"):
                    continue

                m = re.match(r"^R(\d+)$", flag)
                if not m:
                    continue

                r_num = int(m.group(1))
                r_numbers.add(r_num)

                ply_product = getattr(ply, "name", None) or getattr(ply, "product_id", None)
                default_code = (getattr(ply_product, "default_code", "") or "").strip()

                extracted = default_code.split("_")[-1] if default_code else ""
                if extracted:
                    groups.setdefault(flag, []).append(extracted)

            core_total = max(r_numbers) if r_numbers else 0

            def flag_sort_key(f):
                mm = re.match(r"^R(\d+)$", f or "")
                return int(mm.group(1)) if mm else 10**9

            # Build labels per core, chunked so header repeats and plies never run off page
            for flag in sorted(groups.keys(), key=flag_sort_key):
                core_index = flag_sort_key(flag)

                # de-dupe but preserve order
                seen = set()
                ordered = []
                for x in groups[flag]:
                    if x not in seen:
                        seen.add(x)
                        ordered.append(x)

                # chunk into multiple labels for the same core
                if ordered:
                    for i in range(0, len(ordered), PLY_ITEMS_PER_LABEL):
                        chunk = ordered[i:i + PLY_ITEMS_PER_LABEL]
                        labels.append({
                            "doc": doc,
                            "cutting_programme": cutting_programme,
                            "sales_desc": sales_desc,
                            "internal_notes": internal_notes,
                            "ply_ids_csv": ", ".join(chunk),
                            "core_index": core_index,
                            "core_total": core_total,
                        })
                else:
                    labels.append({
                        "doc": doc,
                        "cutting_programme": cutting_programme,
                        "sales_desc": sales_desc,
                        "internal_notes": internal_notes,
                        "ply_ids_csv": "",
                        "core_index": core_index,
                        "core_total": core_total,
                    })

            # safety: if no R-cores exist, still print a single label
            if not groups:
                labels.append({
                    "doc": doc,
                    "cutting_programme": cutting_programme,
                    "sales_desc": sales_desc,
                    "internal_notes": internal_notes,
                    "ply_ids_csv": "",
                    "core_index": 0,
                    "core_total": 0,
                })

        return {
            "doc_ids": docids,
            "doc_model": "mrp.production",
            "docs": docs,
            "labels": labels,
        }
