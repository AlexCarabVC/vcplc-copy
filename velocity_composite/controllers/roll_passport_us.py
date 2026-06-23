import datetime
from io import BytesIO

from odoo import fields, http
from odoo.exceptions import UserError
from odoo.http import request

from reportlab.graphics.barcode.code128 import Code128
from reportlab.lib.pagesizes import A4, letter
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas


class RollPassportUSController(http.Controller):

    @http.route("/velocity_composite/roll_passport_us", type="http", auth="user")
    def print_roll_passport_us(self, lot_ids=None, paper="a4", **kwargs):
        ids = []
        if lot_ids:
            ids = [int(x) for x in str(lot_ids).split(",") if x.strip().isdigit()]

        lots = request.env["stock.lot"].browse(ids).exists()
        if not lots:
            return request.not_found()

        # Validate lot locations before generation
        self._validate_lots_not_in_freezer(lots)

        # Initialize PDF Buffer
        pdf_buffer = BytesIO()
        paper_size = A4 if (paper or "a4").lower() == "a4" else letter
        pdf_canvas = canvas.Canvas(pdf_buffer, pagesize=paper_size)
        page_width, page_height = paper_size

        # Render Passports
        for index, lot in enumerate(lots):
            self._draw_roll_passport_us(pdf_canvas, lot, page_width, page_height)
            if index < len(lots) - 1:
                pdf_canvas.showPage()

        pdf_canvas.save()
        pdf_buffer.seek(0)
        pdf = pdf_buffer.getvalue()
        pdf_buffer.close()

        # Handle responsive naming convention
        filename = (
            f"Roll Passport US - {lots[0].name}.pdf"
            if len(lots) == 1
            else f"Roll Passports US - {len(lots)} Lots.pdf"
        )

        return request.make_response(
            pdf,
            headers=[
                ("Content-Type", "application/pdf"),
                ("Content-Length", str(len(pdf))),
                ("Content-Disposition", f'inline; filename="{filename}"'),
            ],
        )

    def _validate_lots_not_in_freezer(self, lots):
        """Raises UserError if any lot is currently in a freezer location."""
        freezer_lots = []
        for lot in lots:
            in_freezer = lot.quant_ids.filtered(
                lambda q: q.quantity > 0 and q.location_id and q.location_id.vc_is_freezer
            )
            if in_freezer:
                freezer_lots.append(lot.name)

        if freezer_lots:
            if len(freezer_lots) == 1:
                raise UserError(
                    f'Lot/Serial Number "{freezer_lots[0]}" is currently located in a Freezer. '
                    "Passport Printing cannot be performed for items that are in a freezer."
                )
            lot_list = ", ".join(f'"{name}"' for name in freezer_lots)
            raise UserError(
                f"The following Lot/Serial Numbers are currently located in a Freezer: {lot_list}. "
                "Passport Printing cannot be performed for items that are in a freezer."
            )

    def _get_lot_time_data(self, lot):
        """Extracts and computes all time-based factors for the passport layout."""
        move_lines = (
            lot.product_id.mapped("stock_move_ids.move_line_ids")
            .filtered(lambda x: x.lot_id == lot and x.vc_required_process_time)
            .sorted(key=lambda x: x.date, reverse=True)
        )

        last_freezer_out = move_lines.filtered(lambda x: x.location_id.vc_is_freezer)[:1]

        data = {
            "ambient_expiry": "",
            "last_out": "",
            "available_to_use_from": ""
        }

        thaw_hours = (
                lot.vc_thaw_time or
                0.0
        )

        if last_freezer_out:
            last_out_dt = fields.Datetime.context_timestamp(lot, last_freezer_out[0].date)
            data["last_out"] = self._format_datetime(last_out_dt)

            if lot.vc_remaining_life_hrs:
                ambient_dt = last_out_dt + datetime.timedelta(hours=lot.vc_remaining_life_hrs)
                data["ambient_expiry"] = self._format_datetime(ambient_dt)

            if thaw_hours:
                available_dt = last_out_dt + datetime.timedelta(hours=thaw_hours)
                data["available_to_use_from"] = self._format_datetime(available_dt)

        return data

    def _draw_roll_passport_us(self, pdf_canvas, lot, page_width, page_height):
        # Layout metrics
        margin_x = 9 * mm
        margin_top = 8 * mm
        x0 = margin_x
        y_top = page_height - margin_top
        total_width = page_width - (2 * margin_x)
        border_w = 0.8

        # --- Canvas Helper Utilities ---
        def draw_box(x, y, w, h):
            pdf_canvas.setLineWidth(border_w)
            pdf_canvas.rect(x, y - h, w, h, stroke=1, fill=0)

        def draw_line(x1, y1, x2, y2):
            pdf_canvas.setLineWidth(border_w)
            pdf_canvas.line(x1, y1, x2, y2)

        def write_text(x, y, text="", size=9, bold=False, grey=False, center=False):
            pdf_canvas.setFillGray(0.55 if grey else 0)
            pdf_canvas.setFont("Helvetica-Bold" if bold else "Helvetica", size)
            if center:
                pdf_canvas.drawCentredString(x, y, str(text or ""))
            else:
                pdf_canvas.drawString(x, y, str(text or ""))
            pdf_canvas.setFillGray(0)

        def fit_text_size(text, max_w, font="Helvetica", start_size=9, min_size=5.5):
            size = start_size
            while size >= min_size:
                if pdf_canvas.stringWidth(str(text or ""), font, size) <= max_w:
                    return size
                size -= 0.5
            return min_size

        # Fetch Data Structures
        time_data = self._get_lot_time_data(lot)
        material_text = lot.product_id.default_code or ""
        batch_text = lot.name or ""
        expiry_text = self._format_date(lot.expiration_date)

        # ----------------------------------------------------
        # 1. HEADER SECTION
        # ----------------------------------------------------
        write_text(x0, y_top - 2 * mm, "Roll Passport", size=16, bold=True)

        top_y = y_top - 16 * mm
        top_h = 32 * mm
        right_top_w = 36 * mm
        left_top_w = total_width - right_top_w

        draw_box(x0, top_y, total_width, top_h)
        draw_line(x0 + left_top_w, top_y, x0 + left_top_w, top_y - top_h)

        # Lot Code text autoscaling
        lot_font = fit_text_size(batch_text, left_top_w - 10 * mm, "Helvetica-Bold", 14, 10)
        write_text(x0 + 4 * mm, top_y - 10 * mm, batch_text, size=lot_font, bold=True)

        # Barcode Generation
        barcode = Code128(batch_text, barWidth=0.34 * mm, barHeight=11 * mm, humanReadable=False, quiet=0)
        barcode.drawOn(pdf_canvas, x0 + 4 * mm, top_y - 24 * mm)
        write_text(x0 + 4 * mm, top_y - 28 * mm, batch_text, size=7)

        # Header Right Stamps
        right_cx = x0 + left_top_w + (right_top_w / 2)
        write_text(right_cx, top_y - 9 * mm, "Material Issue", size=8.5, bold=True, grey=True, center=True)
        write_text(right_cx, top_y - 16 * mm, "Operator", size=8.5, bold=True, grey=True, center=True)
        write_text(right_cx, top_y - 23 * mm, "Stamp", size=8.5, bold=True, grey=True, center=True)

        # ----------------------------------------------------
        # 2. DETAILS METADATA TABLE
        # ----------------------------------------------------
        details_y = top_y - top_h - 4 * mm
        details_h = 66 * mm
        label_w, value_w = 58 * mm, 62 * mm
        x1, x2 = x0 + label_w, x0 + label_w + value_w

        draw_box(x0, details_y, total_width, details_h)
        draw_line(x1, details_y, x1, details_y - details_h)
        draw_line(x2, details_y, x2, details_y - details_h)

        row_h = details_h / 8
        for i in range(1, 8):
            yy = details_y - (i * row_h)
            draw_line(x1 if i == 6 else x0, yy, x2, yy)

        rows = [
            ("Material", material_text),
            ("Batch", batch_text),
            ("-18°C Expiry (M/D/Y H:M:S)", expiry_text),
            ("Ambient Expiry", time_data["ambient_expiry"]),
            ("Last OUT", time_data["last_out"]),
            ("Thaw Time (Estimated)", "<75 lbs:   6-12 Hrs"),
            ("", ">75 lbs:   48+ Hrs"),
            ("Available to Use From", time_data["available_to_use_from"]),
        ]

        for i, (label, value) in enumerate(rows):
            is_thaw_row = (label == "Thaw Time (Estimated)") or (i == 6)
            label_offset = 1.05 if label == "Thaw Time (Estimated)" else 0.65
            value_offset = 0.65 if is_thaw_row else label_offset

            label_y = details_y - ((i + label_offset) * row_h)
            value_y = details_y - ((i + value_offset) * row_h)

            if label:
                write_text(x0 + 2.5 * mm, label_y, label, size=6.8, bold=True)

            val_size = fit_text_size(value, value_w - 5 * mm, "Helvetica", 8.2, 6.5)
            write_text(x1 + 2.5 * mm, value_y, value, size=val_size)

        # ----------------------------------------------------
        # 3. MATERIAL ISSUE VERIFICATION (RIGHT SIDE PANEL)
        # ----------------------------------------------------
        rvx = x2 + 3 * mm
        right_edge = x0 + total_width
        split_y = details_y - 36 * mm
        draw_line(x2, split_y, right_edge, split_y)

        v_text = "MATERIAL ISSUE VERIFICATION"
        write_text(rvx, details_y - 8 * mm, v_text, size=7.6, bold=True)
        u_width = pdf_canvas.stringWidth(v_text, "Helvetica-Bold", 7.6)
        draw_line(rvx, details_y - 9.5 * mm, rvx + u_width, details_y - 9.5 * mm)

        write_text(rvx, details_y - 20 * mm, "PASSPORT AND BOX VS REF MATCH?", size=6.7, bold=True)
        write_text(rvx, details_y - 28 * mm, "BATCH MATCHES SUPPLIER BOX?", size=6.7, bold=True)
        write_text(rvx, details_y - 34 * mm, "EXPIRY DATES IN LIFE?", size=6.7, bold=True)

        instruction_lines = [
            "During material's defrost cycle, the material must be kept",
            "within a temperature controlled/monitored area (CCA/EMA).",
            "Defrosting cycle is complete when there are no signs of",
            "condensation left on the packaging:",
            "- NO frost forming on the outer kit packaging.",
            "- NO condensation mist forming on the kit packaging.",
            "Any water droplets left from the defrosting cycle must be",
            "wiped with a clean, dry towel and the material packaging",
            "must be inspected for reformation of condensation.",
            "Approximately 10 minutes interval must be allowed before",
            "reinspection of condensation.",
            "Material packaging (bag) must not be opened until defrosting",
            "cycle is complete.",
        ]

        pdf_canvas.setFont("Helvetica", 5.0)
        instruction_y = split_y - 4 * mm
        for line in instruction_lines:
            pdf_canvas.drawString(rvx, instruction_y, line)
            instruction_y -= 5.15

        # ----------------------------------------------------
        # 4. TRACKING LOGS (IN / OUT TABLE)
        # ----------------------------------------------------
        move_y = details_y - details_h - 5 * mm
        move_h = 84 * mm

        col1, col2, col3 = 30 * mm, 70 * mm, 62 * mm
        col4 = total_width - col1 - col2 - col3

        mx1, mx2, mx3 = x0 + col1, x0 + col1 + col2, x0 + col1 + col2 + col3

        draw_box(x0, move_y, total_width, move_h)
        draw_line(mx1, move_y, mx1, move_y - move_h)
        draw_line(mx2, move_y, mx2, move_y - move_h)
        draw_line(mx3, move_y, mx3, move_y - move_h)

        header_h = 9 * mm
        row_h2 = (move_h - header_h) / 10
        draw_line(x0, move_y - header_h, x0 + total_width, move_y - header_h)

        for i in range(1, 10):
            yy = move_y - header_h - (i * row_h2)
            draw_line(x0, yy, x0 + total_width, yy)

        write_text(x0 + col1 / 2, move_y - 6 * mm, "In / Out", size=8, bold=True, center=True)
        write_text(mx1 + col2 / 2, move_y - 6 * mm, "Date + Time", size=8, bold=True, center=True)
        write_text(mx2 + col3 / 2, move_y - 6 * mm, "Location", size=8, bold=True, center=True)
        write_text(mx3 + col4 / 2, move_y - 6 * mm, "Deductions (HH:MM:SS)", size=6.8, bold=True, center=True)

        movement_labels = ["Out", "In", "Out", "In", "Out", "In", "Out", "In", "Out", "In"]
        for i, movement in enumerate(movement_labels):
            cy = move_y - header_h - (i * row_h2) - (row_h2 / 2) - 1.5
            write_text(x0 + col1 / 2, cy, movement, size=8.5, center=True)

        if time_data["last_out"]:
            cy = move_y - header_h - (row_h2 / 2) - 1.5
            write_text(mx1 + col2 / 2, cy, time_data["last_out"], size=7.8, center=True)
            write_text(mx2 + col3 / 2, cy, "Ambient Location", size=8.2, center=True)

    # --- DateTime Representation Formatting Utilities ---
    def _format_date(self, value):
        if not value:
            return ""
        return value.strftime("%m/%d/%Y") if hasattr(value, "strftime") else str(value)

    def _format_datetime(self, value):
        if not value:
            return ""
        return value.strftime("%m/%d/%Y %H:%M:%S") if hasattr(value, "strftime") else str(value)
from io import BytesIO
import datetime

from odoo import http, fields
from odoo.exceptions import UserError
from odoo.http import request

from reportlab.graphics.barcode.code128 import Code128
from reportlab.lib.pagesizes import A4, letter
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas


class RollPassportUSController(http.Controller):

    @http.route("/velocity_composite/roll_passport_us", type="http", auth="user")
    def print_roll_passport_us(self, lot_ids=None, paper="a4", **kwargs):
        ids = []
        if lot_ids:
            ids = [int(x) for x in str(lot_ids).split(",") if x.strip().isdigit()]

        lots = request.env["stock.lot"].browse(ids).exists()
        if not lots:
            return request.not_found()

        freezer_lots = []
        for lot in lots:
            freezer_quants = lot.quant_ids.filtered(
                lambda q: q.quantity > 0 and q.location_id and q.location_id.vc_is_freezer
            )
            if freezer_quants:
                freezer_lots.append(lot.name)

        if freezer_lots:
            if len(freezer_lots) == 1:
                raise UserError(
                    f'Lot/Serial Number "{freezer_lots[0]}" is currently located in a Freezer. '
                    "Passport Printing cannot be performed for items that are in a freezer."
                )

            lot_list = ", ".join(f'"{lot_name}"' for lot_name in freezer_lots)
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
            self._draw_roll_passport_us(pdf_canvas, lot, page_width, page_height, paper)
            if index < len(lots) - 1:
                pdf_canvas.showPage()

        pdf_canvas.save()

        pdf_buffer.seek(0)
        pdf = pdf_buffer.getvalue()
        pdf_buffer.close()

        filename = (
            f"Roll Passport US - {lots[0].name}.pdf"
            if len(lots) == 1
            else f"Roll Passports US - {len(lots)} Lots.pdf"
        )

        return request.make_response(
            pdf,
            headers=[
                ("Content-Type", "application/pdf"),
                ("Content-Length", str(len(pdf))),
                ("Content-Disposition", f'inline; filename="{filename}"'),
            ],
        )

    def _draw_roll_passport_us(self, pdf_canvas, lot, page_width, page_height, paper):
        margin_x = 9 * mm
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

        def draw_text(x, y, value="", size=9, bold=False, grey=False):
            pdf_canvas.setFillGray(0.55 if grey else 0)
            pdf_canvas.setFont("Helvetica-Bold" if bold else "Helvetica", size)
            pdf_canvas.drawString(x, y, value or "")
            pdf_canvas.setFillGray(0)

        def draw_center(x, y, value="", size=9, bold=False, grey=False):
            pdf_canvas.setFillGray(0.55 if grey else 0)
            pdf_canvas.setFont("Helvetica-Bold" if bold else "Helvetica", size)
            pdf_canvas.drawCentredString(x, y, value or "")
            pdf_canvas.setFillGray(0)

        def fit_text(value, max_width, font_name="Helvetica", start_size=9, min_size=5.5):
            size = start_size
            while size >= min_size:
                if pdf_canvas.stringWidth(value or "", font_name, size) <= max_width:
                    return size
                size -= 0.5
            return min_size

        def format_date(value):
            if not value:
                return ""
            return value.strftime("%m/%d/%Y") if hasattr(value, "strftime") else str(value)

        def format_datetime(value):
            if not value:
                return ""
            return value.strftime("%m/%d/%Y %H:%M:%S") if hasattr(value, "strftime") else str(value)

        move_lines = (
            lot.product_id.mapped("stock_move_ids.move_line_ids")
            .filtered(lambda x: x.lot_id == lot and x.vc_required_process_time)
            .sorted(key=lambda x: x.date, reverse=True)
        )

        freezer_out_move_lines = move_lines.filtered(lambda x: x.location_id.vc_is_freezer)
        last_freezer_out_move_line = freezer_out_move_lines[:1]

        ambient_expiry = ""
        last_out = ""
        available_to_use_from = ""

        thaw_hours = (
            lot.vc_thaw_time
            or lot.product_id.product_tmpl_id.vc_default_thaw_time
            or 0.0
        )

        if last_freezer_out_move_line:
            move_line = last_freezer_out_move_line[0]
            last_out_dt = fields.Datetime.context_timestamp(lot, move_line.date)
            last_out = format_datetime(last_out_dt)

            if lot.vc_remaining_life_hrs:
                ambient_dt = last_out_dt + datetime.timedelta(hours=lot.vc_remaining_life_hrs)
                ambient_expiry = format_datetime(ambient_dt)

            if thaw_hours:
                available_dt = last_out_dt + datetime.timedelta(hours=thaw_hours)
                available_to_use_from = format_datetime(available_dt)

        material_text = lot.product_id.default_code or ""
        batch_text = lot.name or ""
        barcode_value = lot.name or ""
        expiry_text = format_date(lot.expiration_date)

        # Header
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
        draw_text(x0 + 4 * mm, top_y - 28 * mm, barcode_value, size=7)

        right_cx = x0 + left_top_w + (right_top_w / 2)
        draw_center(right_cx, top_y - 9 * mm, "Material Issue", size=8.5, bold=True, grey=True)
        draw_center(right_cx, top_y - 16 * mm, "Operator", size=8.5, bold=True, grey=True)
        draw_center(right_cx, top_y - 23 * mm, "Stamp", size=8.5, bold=True, grey=True)

        # Details table
        details_y = top_y - top_h - 4 * mm
        details_h = 66 * mm

        label_w = 58 * mm
        value_w = 62 * mm
        x1 = x0 + label_w
        x2 = x1 + value_w

        draw_box(x0, details_y, total_width, details_h)
        draw_line(x1, details_y, x1, details_y - details_h)
        draw_line(x2, details_y, x2, details_y - details_h)

        row_h = details_h / 8

        for i in range(1, 8):
            yy = details_y - (i * row_h)
            if i == 6:
                draw_line(x1, yy, x2, yy)
            else:
                draw_line(x0, yy, x2, yy)

        rows = [
            ("Material", material_text),
            ("Batch", batch_text),
            ("-18°C Expiry (M/D/Y H:M:S)", expiry_text),
            ("Ambient Expiry", ambient_expiry),
            ("Last OUT", last_out),
            ("Thaw Time (Estimated)", "<75 lbs:   6-12 Hrs"),
            ("", ">75 lbs:   48+ Hrs"),
            ("Available to Use From", available_to_use_from),
        ]

        for i, (label, value) in enumerate(rows):
            if label == "Thaw Time (Estimated)":
                label_y = details_y - ((i + 1.05) * row_h)
                value_y = details_y - ((i + 0.65) * row_h)
            elif i == 6:
                label_y = details_y - ((i + 0.65) * row_h)
                value_y = details_y - ((i + 0.65) * row_h)
            else:
                label_y = details_y - ((i + 0.65) * row_h)
                value_y = label_y
        
            if label:
                draw_text(x0 + 2.5 * mm, label_y, label, size=6.8, bold=True)
        
            value_size = fit_text(str(value), value_w - 5 * mm, "Helvetica", 8.2, 6.5)
            draw_text(x1 + 2.5 * mm, value_y, str(value), size=value_size)

        # Material issue verification
        rvx = x2 + 3 * mm
        right_edge = x0 + total_width

        split_y = details_y - 36 * mm
        draw_line(x2, split_y, right_edge, split_y)

        verification_text = "MATERIAL ISSUE VERIFICATION"
        draw_text(rvx, details_y - 8 * mm, verification_text, size=7.6, bold=True)

        underline_width = pdf_canvas.stringWidth(verification_text, "Helvetica-Bold", 7.6)
        draw_line(rvx, details_y - 9.5 * mm, rvx + underline_width, details_y - 9.5 * mm, stroke=0.6)

        draw_text(rvx, details_y - 20 * mm, "PASSPORT AND BOX VS REF MATCH?", size=6.7, bold=True)
        draw_text(rvx, details_y - 28 * mm, "BATCH MATCHES SUPPLIER BOX?", size=6.7, bold=True)
        draw_text(rvx, details_y - 34 * mm, "EXPIRY DATES IN LIFE?", size=6.7, bold=True)

        instruction_lines = [
            "During material's defrost cycle, the material must be kept",
            "within a temperature controlled/monitored area (CCA/EMA).",
            "Defrosting cycle is complete when there are no signs of",
            "condensation left on the packaging:",
            "- NO frost forming on the outer kit packaging.",
            "- NO condensation mist forming on the kit packaging.",
            "Any water droplets left from the defrosting cycle must be",
            "wiped with a clean, dry towel and the material packaging",
            "must be inspected for reformation of condensation.",
            "Approximately 10 minutes interval must be allowed before",
            "reinspection of condensation.",
            "Material packaging (bag) must not be opened until defrosting",
            "cycle is complete.",
        ]

        pdf_canvas.setFont("Helvetica", 5.0)
        instruction_y = split_y - 4 * mm
        for instruction_line in instruction_lines:
            pdf_canvas.drawString(rvx, instruction_y, instruction_line)
            instruction_y -= 5.15

        # In / Out table
        move_y = details_y - details_h - 5 * mm
        move_h = 84 * mm

        col1 = 30 * mm
        col2 = 70 * mm
        col3 = 62 * mm
        col4 = total_width - col1 - col2 - col3

        mx1 = x0 + col1
        mx2 = mx1 + col2
        mx3 = mx2 + col3

        draw_box(x0, move_y, total_width, move_h)

        draw_line(mx1, move_y, mx1, move_y - move_h)
        draw_line(mx2, move_y, mx2, move_y - move_h)
        draw_line(mx3, move_y, mx3, move_y - move_h)

        header_h = 9 * mm
        row_h2 = (move_h - header_h) / 10

        draw_line(x0, move_y - header_h, x0 + total_width, move_y - header_h)

        for i in range(1, 10):
            yy = move_y - header_h - (i * row_h2)
            draw_line(x0, yy, x0 + total_width, yy)

        draw_center(x0 + col1 / 2, move_y - 6 * mm, "In / Out", size=8, bold=True)
        draw_center(mx1 + col2 / 2, move_y - 6 * mm, "Date + Time", size=8, bold=True)
        draw_center(mx2 + col3 / 2, move_y - 6 * mm, "Location", size=8, bold=True)
        draw_center(mx3 + col4 / 2, move_y - 6 * mm, "Deductions (HH:MM:SS)", size=6.8, bold=True)

        movement_labels = ["Out", "In", "Out", "In", "Out", "In", "Out", "In", "Out", "In"]

        for i, movement in enumerate(movement_labels):
            cy = move_y - header_h - (i * row_h2) - (row_h2 / 2) - 1.5
            draw_center(x0 + col1 / 2, cy, movement, size=8.5)

        if last_out:
            cy = move_y - header_h - (row_h2 / 2) - 1.5
            draw_center(mx1 + col2 / 2, cy, last_out, size=7.8)
            draw_center(mx2 + col3 / 2, cy, "Ambient Location", size=8.2)
