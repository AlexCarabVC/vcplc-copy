# -*- coding: utf-8 -*-
from odoo import api, models


class ReportMasterkitLabel(models.AbstractModel):
    _name = "report.velocity_composite.masterkit_label"
    _description = "Masterkit Label Report"

    # ------------------------------------------------------------------
    # Helpers: layout sizing
    # ------------------------------------------------------------------
    def _hdr_size_for_code(self, mk_code):
        l = len(mk_code or "")
        if l <= 16:
            return "22pt"
        if l <= 22:
            return "18pt"
        if l <= 30:
            return "15pt"
        return "13pt"

    def _tbl_size_for_rows(self, row_count):
        if row_count <= 10:
            return "12.0pt"
        if row_count <= 14:
            return "7.0pt"
        if row_count <= 18:
            return "6.4pt"
        return "5.9pt"

    # ------------------------------------------------------------------
    # Helpers: font fitting (deterministic, wkhtml-safe)
    # ------------------------------------------------------------------
    def _fit_pt(self, text, base_pt, min_pt, hard_limit_chars):
        """
        Deterministic shrink-to-fit for single-line cells.
        - Up to hard_limit_chars: base_pt
        - After that: shrink linearly down to min_pt
        """
        s = (text or "").strip()
        n = len(s)
        if n <= hard_limit_chars:
            return base_pt

        overflow = n - hard_limit_chars
        span = float(hard_limit_chars) if hard_limit_chars else 1.0
        pt = base_pt - (base_pt - min_pt) * min(1.0, overflow / span)
        return max(min_pt, round(pt, 2))

    # ------------------------------------------------------------------
    # Helpers: ply access (RELATIONAL, per component product template)
    # ------------------------------------------------------------------
    def _get_component_ply_lines(self, component_product):
        """
        Confirmed by your export panel:
          product.template.vc_ply_ids/name
          product.template.vc_ply_ids/vc_rolled_flag

        So the ply list lives on the COMPONENT'S product template:
          component_product.product_tmpl_id.vc_ply_ids
        """
        Ply = self.env["velocity_composite.ply"]

        if not component_product or not component_product.product_tmpl_id:
            return Ply.browse([])

        return component_product.product_tmpl_id.vc_ply_ids or Ply.browse([])

    # ------------------------------------------------------------------
    # Helpers: Rolled/Flat parsing (use vc_rolled_flag as source of truth)
    # ------------------------------------------------------------------
    def _rf_code(self, ply_rec):
        return (getattr(ply_rec, "vc_rolled_flag", "") or "").strip()

    def _compute_roll_flat_metrics(self, ply_lines):
        """
        Returns:
          num_piezas = total ply records
          max_flat   = max F#
          max_roll   = max R#
        TP ignored.
        """
        max_roll = 0
        max_flat = 0

        for pl in ply_lines:
            code = self._rf_code(pl)
            if not code:
                continue

            if code.startswith("R"):
                n = code[1:]
                if n.isdigit():
                    v = int(n)
                    if v > max_roll:
                        max_roll = v
                continue

            if code.startswith("F"):
                n = code[1:]
                if n.isdigit():
                    v = int(n)
                    if v > max_flat:
                        max_flat = v
                continue

            # TP ignored

        return len(ply_lines), max_flat, max_roll

    # ------------------------------------------------------------------
    # Main
    # ------------------------------------------------------------------
    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env["mrp.production"].browse(docids).exists()
        doc_data = {}

        for doc in docs:
            mk_code = doc.product_id.default_code or ""
            hdr_size = self._hdr_size_for_code(mk_code)

            moves = doc.move_raw_ids
            row_count = len(moves)
            tbl_size = self._tbl_size_for_rows(row_count)

            lines = []
            for mv in moves:
                prod = mv.product_id
                tmpl = prod.product_tmpl_id if prod else False

                subkit = (prod.vc_cutting_programme or "") if prod else ""

                # MATERIAL = Internal Notes (product template description)
                material = ""
                if tmpl and tmpl.description:
                    material = tmpl.description.strip()

                # PLY METRICS PER COMPONENT (this matches your UI path)
                ply_lines = self._get_component_ply_lines(prod)
                num_piezas, bolsas_plano, bolsas_rollo = self._compute_roll_flat_metrics(ply_lines)

                # Font fit values for SINGLE-LINE cells in the label
                # Use the table font size as the base so Sub-Kit/Material can grow when there's room.
                try:
                    tbl_base_pt = float((tbl_size or "7.0pt").replace("pt", ""))
                except Exception:
                    tbl_base_pt = 7.0
                
                subkit_pt = self._fit_pt(subkit, base_pt=tbl_base_pt, min_pt=4.8, hard_limit_chars=16)
                material_pt = self._fit_pt(material, base_pt=tbl_base_pt, min_pt=5.6, hard_limit_chars=20)

                lines.append({
                    "subkit": subkit,
                    "material": material,
                    "num_piezas": num_piezas,
                    "bolsas_plano": bolsas_plano,
                    "bolsas_rollo": bolsas_rollo,
                    "subkit_pt": subkit_pt,
                    "material_pt": material_pt,
                })

            doc_data[doc.id] = {
                "mk_code": mk_code,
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
