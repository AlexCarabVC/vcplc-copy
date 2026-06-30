from io import BytesIO
import datetime

from odoo import http, fields
from odoo.exceptions import UserError
from odoo.http import request

from reportlab.graphics.barcode.code128 import Code128
from reportlab.lib.pagesizes import A4, letter
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas


class RollPassportController(http.Controller):

    @http.route(
        "/velocity_composite/roll_passport",
        type="http",
        auth="user",
    )
    def print_roll_passport(self, lot_ids=None, paper="a4", **kwargs):
        ids = []
        if lot_ids:
            ids = [int(x) for x in str(lot_ids).split(",") if x.strip().isdigit()]

        lots = request.env["stock.lot"].browse(ids).exists()
        if not lots:
            return request.not_found()

        # Validate that none of the selected lots are currently in a freezer
        freezer_lots = self._get_lots_in_freezer(lots)

        if freezer_lots:
            if len(freezer_lots) == 1:
                raise UserError(
                    f'Lot/Serial Number "{freezer_lots[0].name}" is currently located in a Freezer. '
                    "Passport Printing cannot be performed for items that are in a freezer."
                )
            else:
                lot_list = ", ".join(f'"{lot_name}"' for lot_name in freezer_lots.mapped("name"))
                raise UserError(
                    f"The following Lot/Serial Numbers are currently located in a Freezer: {lot_list}. "
                    "Passport Printing cannot be performed for items that are in a freezer."
                )

        pdf_buffer = BytesIO()
        paper = (paper or "a4").lower()
        page_size = A4 if paper == "a4" else letter

        pdf_canvas = canvas.Canvas(pdf_buffer, pagesize=page_size)
        page_width, page_height = page_size

        for index, lot in enumerate(lots):
            self._draw_roll_passport(
                pdf_canvas=pdf_canvas,
                lot=lot,
                page_width=page_width,
                page_height=page_height,
                paper=paper,
            )
            if index < len(lots) - 1:
                pdf_canvas.showPage()

        pdf_canvas.save()

        pdf_buffer.seek(0)
        pdf = pdf_buffer.getvalue()
        pdf_buffer.close()

        if len(lots) == 1:
            filename = f"Roll Passport - {lots[0].name}.pdf"
        else:
            filename = f"Roll Passports - {len(lots)} Lots.pdf"

        return request.make_response(
            pdf,
            headers=[
                ("Content-Type", "application/pdf"),
                ("Content-Length", str(len(pdf))),
                ("Content-Disposition", f'inline; filename="{filename}"'),
            ],
        )

    def _get_lots_in_freezer(self, lots):
        """Return a recordset of lots that currently have on-hand stock
        in a freezer-flagged internal location.

        Uses a direct stock.quant search (rather than lot.quant_ids,
        which can reflect stale/cached or split quant data) so the
        result always matches the lot's true current on-hand state.
        """
        quants = request.env["stock.quant"].search([
            ("lot_id", "in", lots.ids),
            ("location_id.vc_is_freezer", "=", True),
            ("location_id.usage", "=", "internal"),
            ("quantity", ">", 0),
        ])
        return quants.lot_id

    def _draw_roll_passport(self, pdf_canvas, lot, page_width, page_height, paper):
        margin_x = 10 * mm if paper == "letter" else 9 * mm
        margin_top = 8 * mm

        x0 = margin_x
        y_top = page_height - margin_top
        total_width = page_width - (2 * margin_x)

        border_w = 0.8

        def draw_box(x, y_top_pos, width, height, stroke=border_w):
            pdf_canvas.setLineWidth(stroke)
            pdf_canvas.rect(x, y_top_pos - height, width, height, stroke=1, fill=0)

        def draw_line(x1, y1, x2, y2, stroke=border_w):
            pdf_canvas.setLineWidth(stroke)
            pdf_canvas.line(x1, y1, x2, y2)

        def draw_text(x, y, value="", size=9, bold=False):
            pdf_canvas.setFont("Helvetica-Bold" if bold else "Helvetica", size)
            pdf_canvas.drawString(x, y, value or "")

        def draw_center(x, y, value="", size=9, bold=False):
            pdf_canvas.setFont("Helvetica-Bold" if bold else "Helvetica", size)
            pdf_canvas.drawCentredString(x, y, value or "")

        def fit_text(text, max_width, font_name="Helvetica", start_size=11, min_size=7):
            size = start_size
            while size >= min_size:
                if pdf_canvas.stringWidth(text or "", font_name, size) <= max_width:
                    return size
                size -= 0.5
            return min_size

        def get_company_date_formats():
            company = lot.company_id
            country_code = (company.country_id.code or "").upper()

            if country_code == "US":
                return "%m/%d/%Y", "%m/%d/%Y %H:%M"
            if country_code in ("GB", "UK"):
                return "%d/%m/%Y", "%d/%m/%Y %H:%M"

            return "%d/%m/%Y", "%d/%m/%Y %H:%M"

        def format_date(value):
            if not value:
                return ""
            date_format, _datetime_format = get_company_date_formats()
            if hasattr(value, "strftime"):
                return value.strftime(date_format)
            return str(value)

        def format_datetime(value):
            if not value:
                return ""
            _date_format, datetime_format = get_company_date_formats()
            if hasattr(value, "strftime"):
                return value.strftime(datetime_format)
            return str(value)

        move_lines = (
            lot.product_id.mapped("stock_move_ids.move_line_ids")
            .filtered(lambda x: x.lot_id == lot and x.vc_required_process_time)
            .sorted(key=lambda x: x.date, reverse=True)
        )

        freezer_out_move_lines = move_lines.filtered(lambda x: x.location_id.vc_is_freezer)
        last_freezer_out_move_line = freezer_out_move_lines[:1]

        ambient_expiry = ""
        last_out = ""
        thaw_time = ""
        available_to_use_from = ""

        thaw_hours = (
            lot.vc_thaw_time
            or lot.product_id.product_tmpl_id.vc_default_thaw_time
            or 0.0
        )

        if last_freezer_out_move_line:
            line = last_freezer_out_move_line[0]
            last_out_dt = fields.Datetime.context_timestamp(lot, line.date)
            last_out = format_datetime(last_out_dt)

            if lot.vc_remaining_life_hrs:
                ambient_dt = last_out_dt + datetime.timedelta(hours=lot.vc_remaining_life_hrs)
                ambient_expiry = format_datetime(ambient_dt)

            if thaw_hours:
                available_dt = last_out_dt + datetime.timedelta(hours=thaw_hours)
                available_to_use_from = format_datetime(available_dt)

        if thaw_hours:
            total_minutes = int(round(thaw_hours * 60))
            hours = total_minutes // 60
            minutes = total_minutes % 60
            thaw_time = f"{hours:02d}:{minutes:02d}"

        expiry_text = format_date(lot.expiration_date)

        material_text = lot.product_id.default_code or ""
        batch_text = lot.name or ""
        barcode_value = lot.name or ""
        concession_text = ""

        draw_text(x0, y_top - 2 * mm, "Roll Passport", size=16, bold=True)

        top_y = y_top - 16 * mm
        top_h = 32 * mm

        right_top_w = 36 * mm
        left_top_w = total_width - right_top_w

        draw_box(x0, top_y, total_width, top_h)
        draw_line(x0 + left_top_w, top_y, x0 + left_top_w, top_y - top_h)

        lot_font = fit_text(batch_text, left_top_w - 10 * mm, "Helvetica-Bold", 14, 10)
        draw_text(x0 + 4 * mm, top_y - 10 * mm, batch_text, size=lot_font, bold=True)

        barcode = Code128(
            barcode_value,
            barWidth=0.34 * mm,
            barHeight=11 * mm,
            humanReadable=False,
            quiet=0,
        )
        barcode.drawOn(pdf_canvas, x0 + 4 * mm, top_y - 24 * mm)
        draw_text(x0 + 4 * mm, top_y - 28 * mm, barcode_value, size=7, bold=False)

        right_cx = x0 + left_top_w + (right_top_w / 2)
        draw_center(right_cx, top_y - 9 * mm, "Material Issue", size=8.5, bold=True)
        draw_center(right_cx, top_y - 16 * mm, "Operator", size=8.5, bold=True)
        draw_center(right_cx, top_y - 23 * mm, "Stamp", size=8.5, bold=True)

        details_y = top_y - top_h - 4 * mm
        details_h = 56 * mm

        label_w = 33 * mm
        value_w = 84 * mm
        x1 = x0 + label_w
        x2 = x1 + value_w

        draw_box(x0, details_y, total_width, details_h)
        draw_line(x1, details_y, x1, details_y - details_h)
        draw_line(x2, details_y, x2, details_y - details_h)

        rows = 8
        row_h = details_h / rows
        for i in range(1, rows):
            yy = details_y - (i * row_h)
            draw_line(x0, yy, x2, yy)

        labels = [
            "Material",
            "Batch",
            "-18°C Expiry",
            "Ambient Expiry",
            "Last OUT",
            "Thaw Time (HH:MM)",
            "Available to Use From",
            "Concession",
        ]
        values = [
            material_text,
            batch_text,
            expiry_text,
            ambient_expiry,
            last_out,
            thaw_time,
            available_to_use_from,
            concession_text,
        ]

        for i, (label, value) in enumerate(zip(labels, values)):
            baseline_y = details_y - ((i + 0.67) * row_h)
            draw_text(x0 + 2.5 * mm, baseline_y, label, size=7.8, bold=True)
            value_size = fit_text(str(value), value_w - 5 * mm, "Helvetica", 8.2, 6.5)
            draw_text(x1 + 2.5 * mm, baseline_y, str(value), size=value_size, bold=False)

        rvx = x2 + 3 * mm

        verification_text = "MATERIAL ISSUE VERIFICATION"
        verification_y = details_y - 8.5 * mm
        verification_size = fit_text(
            verification_text,
            total_width - (x2 - x0) - 6 * mm,
            "Helvetica-Bold",
            8.3,
            6.8,
        )
        draw_text(rvx, verification_y, verification_text, size=verification_size, bold=True)

        underline_y = verification_y - 1.2 * mm
        text_width = pdf_canvas.stringWidth(
            verification_text,
            "Helvetica-Bold",
            verification_size,
        )
        draw_line(rvx, underline_y, rvx + text_width, underline_y, stroke=0.6)

        draw_text(rvx, details_y - 21 * mm, "PASSPORT AND BOX VS REF MATCH?", size=7.5, bold=True)
        draw_text(rvx, details_y - 31 * mm, "BATCH MATCHES SUPPLIER BOX?", size=7.5, bold=True)
        draw_text(rvx, details_y - 41 * mm, "EXPIRY DATES IN LIFE?", size=7.5, bold=True)

        verify_y = details_y - details_h - 5 * mm
        verify_h = 70 * mm if paper == "a4" else 66 * mm

        draw_box(x0, verify_y, total_width, verify_h)

        header_h = 12 * mm
        draw_line(x0, verify_y - header_h, x0 + total_width, verify_y - header_h)
        draw_text(
            x0 + 2.5 * mm,
            verify_y - 5 * mm,
            "OPERATOR PRE-CUTTING MATERIAL VERIFICATION",
            size=7.8,
            bold=True,
        )

        checks = [
            "STORES VERIFICATION COMPLETE?",
            "PASSPORT MATCHES SUPPLIER BOX LABEL?",
            "PASSPORT MATCHES MATERIAL IN BOX?",
            "-18°C LIFE IN DATE?",
            "AMBIENT LIFE IN DATE?",
            "NO CONDENSATION ON OUTER PACKAGING?",
        ]

        check_y = verify_y - header_h - 5 * mm
        for check in checks:
            draw_text(x0 + 2.5 * mm, check_y, check, size=9.2, bold=False)
            check_y -= 4.0 * mm

        label_w = 28 * mm
        cols = 6

        grid_x = x0 + label_w
        grid_w = total_width - label_w
        col_w = grid_w / cols

        row_h = col_w
        grid_h = row_h * 2
        grid_y_top = verify_y - 70 * mm

        row1_center = grid_y_top - (row_h / 2)
        row2_center = grid_y_top - row_h - (row_h / 2)

        draw_text(x0 + 2 * mm, row1_center + 3, "Operator 1", size=8, bold=True)
        draw_text(x0 + 2 * mm, row1_center - 4, "Verification", size=8, bold=True)

        draw_text(x0 + 2 * mm, row2_center + 3, "Operator 2", size=8, bold=True)
        draw_text(x0 + 2 * mm, row2_center - 4, "Verification", size=8, bold=True)

        draw_box(grid_x, grid_y_top, grid_w, grid_h)
        draw_line(grid_x, grid_y_top - row_h, grid_x + grid_w, grid_y_top - row_h)

        for i in range(1, cols):
            xx = grid_x + (i * col_w)
            draw_line(xx, grid_y_top, xx, grid_y_top - grid_h)

        pdf_canvas.setFillGray(0.5)
        for r in range(2):
            for c in range(cols):
                cx = grid_x + (c * col_w) + (col_w / 2)
                cy = grid_y_top - (r * row_h) - (row_h / 2)
                pdf_canvas.setFont("Helvetica", 7.2)
                pdf_canvas.drawCentredString(cx, cy + 2, "Date & OP")
                pdf_canvas.drawCentredString(cx, cy - 4, "Stamp")
        pdf_canvas.setFillGray(0)

        footer_y = grid_y_top - grid_h - 4 * mm
        draw_center(
            x0 + (total_width / 2),
            footer_y,
            "QUALITY DOCUMENT - MUST BE RETAINED",
            size=7.0,
            bold=True,
        )
