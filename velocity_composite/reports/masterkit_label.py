# -*- coding: utf-8 -*-
from odoo import api, models


class MasterkitLabelLogic:
    """
    Plain Python mixin (NOT an Odoo model).
    Safe: no _name, no registry registration, just shared methods.
    """

    # ------------------------------------------------------------
    # Helpers: layout sizing
    # ------------------------------------------------------------
    def _hdr_size_for_code(self, mk_code):
        return "14pt"
    
    def _tbl_size_for_rows(self, row_count):
        if row_count <= 10:
            return "9.0pt"
        if row_count <= 14:
            return "8.0pt"
        if row_count <= 18:
            return "7.2pt"
        return "6.6pt"

    # ------------------------------------------------------------
    # Helpers: font fitting
    # ------------------------------------------------------------
    def _fit_pt(self, text, base_pt, min_pt, hard_limit_chars):
        s = (text or "").strip()
        n = len(s)

        if n <= hard_limit_chars:
            return base_pt

        overflow = n - hard_limit_chars
        span = float(hard_limit_chars) if hard_limit_chars else 1.0

        pt = base_pt - (base_pt - min_pt) * min(1.0, overflow / span)

        return max(min_pt, round(pt, 2))

    # ------------------------------------------------------------
    # Helpers: ply access
    # ------------------------------------------------------------
    def _get_component_ply_lines(self, component_product):
        Ply = self.env["velocity_composite.ply"]

        if not component_product or not component_product.product_tmpl_id:
            return Ply.browse([])

        return component_product.product_tmpl_id.vc_ply_ids or Ply.browse([])

    # ------------------------------------------------------------
    # Helpers: Rolled / Flat parsing
    # ------------------------------------------------------------
    def _rf_code(self, ply_rec):
        return (getattr(ply_rec, "vc_rolled_flag", "") or "").strip()

    def _compute_roll_flat_metrics(self, ply_lines):
        max_roll = 0
        max_flat = 0

        for pl in ply_lines:
            code = self._rf_code(pl)

            if not code:
                continue

            if code.startswith("R"):
                n = code[1:]

                if n.isdigit():
                    max_roll = max(max_roll, int(n))

                continue

            if code.startswith("F"):
                n = code[1:]

                if n.isdigit():
                    max_flat = max(max_flat, int(n))

                continue

        return len(ply_lines), max_flat, max_roll

    # ------------------------------------------------------------
    # Main
    # ------------------------------------------------------------
    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env["mrp.production"].browse(docids).exists()

        doc_data = {}

        for doc in docs:

            # ----------------------------------------------------
            # HEADER DATA
            # ----------------------------------------------------
            mo_ref = doc.name or ""
            mk_code = doc.product_id.default_code or ""
            mk_customer_part = (
                doc.product_id.description_sale
                or doc.product_id.product_tmpl_id.description_sale
                or ""
            )
            mk_serial = doc.lot_producing_id.name or ""

            hdr_size = self._hdr_size_for_code(mk_code)

            # ----------------------------------------------------
            # TABLE
            # ----------------------------------------------------
            moves = doc.move_raw_ids
            tbl_size = self._tbl_size_for_rows(len(moves))

            try:
                tbl_base_pt = float(tbl_size.replace("pt", ""))
            except Exception:
                tbl_base_pt = 7.0

            lines = []

            for mv in moves:

                prod = mv.product_id
                tmpl = prod.product_tmpl_id if prod else False

                subkit = prod.default_code or ""

                component_serial = ", ".join(
                    mv.lot_ids.mapped("name")
                ) if mv.lot_ids else ""

                material = (
                    tmpl.description.strip()
                    if tmpl and tmpl.description
                    else ""
                )

                ply_lines = self._get_component_ply_lines(prod)

                num_piezas, bolsas_plano, bolsas_rollo = (
                    self._compute_roll_flat_metrics(ply_lines)
                )

                lines.append({
                    "subkit": subkit,
                    "component_serial": component_serial,
                    "material": material,

                    "num_piezas": num_piezas,
                    "bolsas_plano": bolsas_plano,
                    "bolsas_rollo": bolsas_rollo,

                    "subkit_pt": tbl_base_pt,
                    "serial_pt": tbl_base_pt,
                    "material_pt": tbl_base_pt,
                })

            doc_data[doc.id] = {
                "mo_ref": mo_ref,
                "mk_code": mk_code,
                "mk_customer_part": mk_customer_part,
                "mk_serial": mk_serial,

                "hdr_size": hdr_size,
                "tbl_size": tbl_size,

                "lines": lines,
            }

        return {
            "doc_ids": docs.ids,
            "doc_model": "mrp.production",
            "docs": docs,
            "doc_data": doc_data,
        }


# ============================================================
# SP REPORT
# ============================================================
class ReportMasterkitLabelSP(models.AbstractModel, MasterkitLabelLogic):
    _name = "report.velocity_composite.masterkit_label_sp"
    _description = "Masterkit Label Report (SP)"


# ============================================================
# EN REPORT
# ============================================================
class ReportMasterkitLabelEN(models.AbstractModel, MasterkitLabelLogic):
    _name = "report.velocity_composite.masterkit_label_en"
    _description = "Masterkit Label Report (EN)"
