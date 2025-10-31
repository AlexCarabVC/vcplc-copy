# models/report_ply_check.py
from odoo import models, api

class ReportPlyCheck(models.AbstractModel):
    # Match the report_name in your data (velocity_composite.report_ply_check)
    _name = 'report.velocity_composite.report_ply_check_document'
    _description = 'Ply Check PDF Report'

    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env['mrp.production'].browse(docids)
        return {
            'doc_ids': docs.ids,
            'doc_model': 'mrp.production',
            'docs': docs,
            # Expose the font-fitting helper to QWeb:
            'fit_font_to_cell': self._fit_font_to_cell,
        }

    def _fit_font_to_cell(
        self,
        text,
        cell_px: int,
        base_px: int = 12,     # your normal report font size
        min_px: int = 7,       # a sensible floor to remain legible
        padding_px: int = 8,   # account for left/right padding or borders
        max_lines: int = 1,    # keep to one line to prevent row growth
        char_width_factor: float = 0.56,  # avg glyph width per 1px font
    ) -> int:
        """
        Returns an integer font size (px) that keeps `text` inside `cell_px`
        within at most `max_lines` lines, avoiding horizontal expansion that
        pushes trailing columns off the page.
        """
        if not text:
            return base_px

        s = str(text)
        if cell_px <= 0 or len(s) == 0:
            return base_px

        # available total horizontal pixels across allowed lines
        effective_width = max(cell_px - padding_px, 1)
        total_px = effective_width * max(1, int(max_lines))

        # len(s) * (font_px * char_width_factor) <= total_px
        fitted = int(total_px / (len(s) * char_width_factor))

        if fitted > base_px:
            return base_px
        if fitted < min_px:
            return min_px
        return fitted
