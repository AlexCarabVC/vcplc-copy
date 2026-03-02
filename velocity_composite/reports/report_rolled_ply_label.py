# -*- coding: utf-8 -*-
import re
import textwrap
from odoo import api, models


class ReportRolledPlyLabel(models.AbstractModel):
    _name = "report.velocity_composite.rolled_ply_label_template"
    _description = "Rolled Ply Label (grouped by R cores)"

    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env["mrp.production"].browse(docids)

        # Heuristics: tune these once, then you're done.
        # For a 57x32mm label with ply font 9pt, this is a reasonable starting point.
        PLY_CHARS_PER_LINE = 42     # approx characters per wrapped line at 9pt
        PLY_MAX_LINES = 2           # max wrapped lines allowed for the ply list

        def wrap_line_count(s: str, width: int) -> int:
            s = (s or "").strip()
            if not s:
                return 0
            lines = textwrap.wrap(
                s,
                width=width,
                break_long_words=False,
                break_on_hyphens=False,
            )
            return max(1, len(lines))

        def split_ply_ids_to_fit(ply_ids, chars_per_line, max_lines):
            """
            Returns a list of chunks (each chunk is a list of ply ids).
            Only splits when adding the next ply would exceed max_lines when wrapped.
            """
            chunks = []
            cur = []

            for pid in ply_ids:
                trial = cur + [pid]
                trial_s = ", ".join(trial)
                if wrap_line_count(trial_s, chars_per_line) <= max_lines:
                    cur = trial
                    continue

                # current chunk is full; start a new one
                if cur:
                    chunks.append(cur)
                    cur = [pid]
                else:
                    # single pid doesn't fit heuristic (very rare) -> still emit it
                    chunks.append([pid])
                    cur = []

            if cur:
                chunks.append(cur)

            return chunks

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

            # If no R-cores exist, do not print any label for this product
            if not groups:
                continue

            # NOTE: this keeps your existing meaning: "Core X of Y" where Y is max R number
            # (If you actually want "count of cores", change to: core_total = len(r_numbers))
            core_total = max(r_numbers) if r_numbers else 0

            def flag_sort_key(f):
                mm = re.match(r"^R(\d+)$", f or "")
                return int(mm.group(1)) if mm else 10**9

            for flag in sorted(groups.keys(), key=flag_sort_key):
                core_index = flag_sort_key(flag)

                # de-dupe but preserve order
                seen = set()
                ordered = []
                for x in groups[flag]:
                    if x not in seen:
                        seen.add(x)
                        ordered.append(x)

                if ordered:
                    # Split only if the wrapped ply string would exceed the label's budget
                    chunks = split_ply_ids_to_fit(
                        ordered,
                        chars_per_line=PLY_CHARS_PER_LINE,
                        max_lines=PLY_MAX_LINES,
                    )

                    for chunk in chunks:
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

        return {
            "doc_ids": docids,
            "doc_model": "mrp.production",
            "docs": docs,
            "labels": labels,
        }
