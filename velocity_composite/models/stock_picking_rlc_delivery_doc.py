from odoo import models, fields
import base64
import re
from io import BytesIO

from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen import canvas
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, KeepTogether
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.enums import TA_LEFT, TA_CENTER, TA_RIGHT
from reportlab.lib.utils import ImageReader


class StockPickingSAFDeliveryDocs(models.AbstractModel):
    _inherit = "stock.picking"

    def action_generate_rlc_delivery_pdf(self):
        """CofC/Delivery Note PDF.
        Main table:
          - 7 columns (Batch, Kit Ref., Material Ref., Material C. of C., Material Batch, -18 Expiry, Material Batch Summary)
          - One row per *product lot component* (duplicates rows if lot has multiple components)
          - Material Batch Summary left blank for now
        """
        import logging
        from odoo.modules.module import get_module_resource
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.pdfmetrics import stringWidth
        from xml.sax.saxutils import escape as x

        self.ensure_one()
        _logger = logging.getLogger(__name__)
        _logger.info(">>>>>> action_generate_rlc_delivery_pdf CALLED for record(s): %s", self.ids)

        # ── Static (unchanged)
        TITLE = "CERTIFICATE OF CONFORMITY / DELIVERY NOTE"
        COMPANY_ADDR = [
            "Velocity Composites plc",
            "AMS Technology Park",
            "Billington Road",
            "Burnley  BB11 5UB",
            "01282 577577",
        ]

        # ── Layout knobs (unchanged visual)
        ML = MR = 36
        TOP = 12
        PAD = 8
        GUTTER = 10
        COL_PCT_5 = [45, 10, 15, 15, 10]
        TITLE_PT = 32
        ADDR_PT = 10
        LOGO_SQ = 72
        BAR_H = 32
        ROW_GAP = 12
        AIRBUS_GAP = 10
        LEFT_ADDR_SP = 12
        NAME_OFFSET = 64
        ROW1_TO_ROW2_GAP = -10
        BORDER_THICKNESS = 0.5
        BODY_TOP_MARGIN = 200
        FOOTER_TEXT = (
            "REGISTERED OFFICE: AMS Technology Park, Billington Road, Burnley BB11 5UB   "
            "REGISTERED IN ENGLAND No. 6389233"
        )

        TABLE_HEADER_PT = 8
        TABLE_BODY_PT = 8

        # ── Styles
        def _style(name, **kw):
            return ParagraphStyle(name, **kw)

        BODY_P = _style("BODY_P", fontName="Helvetica", fontSize=TABLE_BODY_PT, leading=TABLE_BODY_PT + 1)
        BODY_C = _style("BODY_C", parent=BODY_P, alignment=TA_CENTER)
        BODY_L = _style("BODY_L", parent=BODY_P, alignment=TA_LEFT)
        BODY_R = _style("BODY_R", parent=BODY_P, alignment=TA_RIGHT)
        BODY_LB = _style("BODY_LB", parent=BODY_L, fontName="Helvetica-Bold")

        def _p(txt, st=BODY_C):
            return Paragraph(x(str(txt or "")).replace("\n", "<br/>"), st)

        # ── Helpers used by header/footer
        def _fm(name, size):
            f = pdfmetrics.getFont(name).face
            return f.ascent * size / 1000.0, f.descent * size / 1000.0

        def _fit_size(cnv, text, font, max_pt, span_w, min_pt=8):
            s = max_pt
            while cnv.stringWidth(text, font, s) > span_w and s > min_pt:
                s -= 1
            return s

        def _col_widths(ratios, usable_w, gut):
            p = [r / (sum(ratios) or 1.0) for r in ratios]
            base = usable_w - (len(ratios) - 1) * gut
            return [base * pp for pp in p]

        def _col_lefts(cw, x0, gut):
            xs = [x0]
            for i in range(1, len(cw)):
                xs.append(xs[-1] + cw[i - 1] + gut)
            return xs

        def _logo(cnv, path, x_left, col_w, y_mid, sq):
            try:
                img = ImageReader(path)
            except Exception:
                return
            iw, ih = img.getSize()
            avail = min(sq, max(12, col_w - 2 * PAD))
            s = min(avail / iw, avail / ih)
            w, h = iw * s, ih * s
            cnv.drawImage(
                path,
                x_left + (col_w - w) / 2.0,
                y_mid - h / 2.0,
                w,
                h,
                preserveAspectRatio=True,
                mask="auto",
            )

        # ── Header / Footer (unchanged)
        def draw_header(cnv, doc):
            d = draw_header._data
            logo = d.get("logo_path") or get_module_resource("velocity_composite", "static/description", "icon.png")

            W, H = doc.pagesize
            usable = W - ML - MR
            cw = _col_widths(COL_PCT_5, usable, GUTTER)
            cx = _col_lefts(cw, ML, GUTTER)

            from reportlab.graphics.barcode import createBarcodeDrawing
            
            def _draw_barcode_block(row_top_y, label, value):
                # left label
                cnv.setFont("Helvetica-Bold", 10)
                cnv.drawString(cx[1], row_top_y - BAR_H / 2.0, label)
            
                x_center = cx[2] + cw[2] / 2.0
                y_bottom = row_top_y - BAR_H
            
                # draw barcode (above text)
                barcode_h = 18
                barcode_bottom = y_bottom + 12  # vertical position inside the BAR_H band
            
                if value:
                    d = createBarcodeDrawing("Code128", value=str(value), barHeight=barcode_h, humanReadable=False)
            
                    max_w = max(1.0, cw[2] * 0.90)
                    if d.width > max_w:
                        scale = max_w / d.width
                        d.scale(scale, 1.0)
                        d.width *= scale
            
                    d.drawOn(cnv, x_center - (d.width / 2.0), barcode_bottom)
            
                # draw human readable text at bottom of band
                cnv.setFont("Helvetica", 10)
                cnv.drawCentredString(x_center, y_bottom + 2, str(value or ""))

            
            span_w = (cw[0] + GUTTER + cw[1] + GUTTER + cw[2]) - 2 * PAD
            tsize = _fit_size(cnv, TITLE, "Helvetica-Bold", TITLE_PT, span_w, 18)
            asc_t, des_t = _fm("Helvetica-Bold", tsize)
            title_h = asc_t - des_t

            asz = _fit_size(cnv, max(COMPANY_ADDR, key=len), "Helvetica", ADDR_PT, cw[4] - 2 * PAD, 8)
            asc_a, des_a = _fm("Helvetica", asz)
            addr_h = (asc_a - des_a) + (len(COMPANY_ADDR) - 1) * 13

            row1_h = max(LOGO_SQ, title_h, addr_h) + 4
            row1_top = H - TOP
            row1_mid = row1_top - row1_h / 2.0
            row1_bottom = row1_top - row1_h

            cnv.setFont("Helvetica-Bold", tsize)
            cnv.drawString(ML, row1_mid - (asc_t + des_t) / 2.0, TITLE)

            cnv.setFont("Helvetica", asz)
            right_edge = cx[4] + cw[4] - PAD
            y = row1_mid + addr_h / 2.0 - asc_a
            for line in COMPANY_ADDR:
                cnv.drawRightString(right_edge, y, line)
                y -= 13

            _logo(cnv, logo, cx[3], cw[3], row1_mid + 2, LOGO_SQ)

            top2 = row1_bottom - ROW1_TO_ROW2_GAP
            row2_1_top = top2 - PAD + 2
            row2_2_top = row2_1_top - (BAR_H + 9 + ROW_GAP)
            date_y = row2_2_top - BAR_H - 9 - AIRBUS_GAP

            right_center = (row2_1_top + date_y) / 2.0
            lines = [d.get("deliver_to_name", "").strip()] + list(d.get("deliver_to_addr", []))
            addr_h2 = 9 + LEFT_ADDR_SP * max(0, len(lines) - 1)
            deliver_y = right_center + addr_h2 / 2.0
            left_bottom_y = deliver_y - addr_h2

            cnv.setFont("Helvetica-Bold", 11)
            cnv.drawString(ML + PAD, deliver_y, "Deliver to:")
            cnv.setFont("Helvetica", 11)
            cnv.drawString(ML + PAD + NAME_OFFSET, deliver_y, lines[0] if lines else "")
            cnv.setFont("Helvetica", 10)
            yy = deliver_y - 9
            for s in lines[1:]:
                yy -= LEFT_ADDR_SP
                cnv.drawString(ML + PAD, yy, s)

            # Order No. FIRST (row2_1_top)
            _draw_barcode_block(
                row2_1_top,
                "Order No.",
                d.get("order_no", "") or ""
            )
            
            # C. of C. SECOND (row2_2_top)
            _draw_barcode_block(
                row2_2_top,
                "C. of C.",
                d.get("coc_no", "") or ""
            )

            cnv.setFont("Helvetica-Bold", 10)
            cnv.drawString(cx[1], date_y, "Date")
            cnv.setFont("Helvetica", 10)
            cnv.drawCentredString(cx[2] + cw[2] / 2.0, date_y, d.get("right_values", {}).get("Date", ""))

            border_x = ML
            border_w = (cx[2] + cw[2] + PAD) - border_x
            border_top = max(row2_1_top, deliver_y) + PAD
            border_bottom = min(date_y, left_bottom_y) - PAD
            cnv.saveState()
            cnv.setLineWidth(BORDER_THICKNESS)
            cnv.rect(border_x, border_bottom, border_w, border_top - border_bottom, 1, 0)
            cnv.restoreState()

        class NumberedCanvas(canvas.Canvas):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                self._states = []

            def showPage(self):
                self._states.append(dict(self.__dict__))
                self._startPage()

            def save(self):
                n = len(self._states)
                for s in self._states:
                    self.__dict__.update(s)
                    self._footer(n)
                    super().showPage()
                super().save()

            def _footer(self, n):
                W, _ = self._pagesize
                y = 18
                self.setFont("Helvetica", 8.5)
                self.drawCentredString(W / 2.0, y, FOOTER_TEXT)
                self.drawRightString(W - MR, y, f"Page {self._pageNumber} of {n}")

        # ── Formatting helpers
        def _fmt_date(dt):
            if not dt:
                return ""
            return fields.Datetime.context_timestamp(self, dt).strftime("%d/%m/%Y")

        # ── Main table builder (7 cols)
        def make_body_table_products(doc_w, rows, header_bg=colors.lightgrey):
            headers = [
                "Batch",
                "Kit Ref.",
                "Material Ref.",
                "Material C. of C.",
                "Material Batch",
                "-18 Expiry",
                "Material Batch Summary",
            ]

            header_style = ParagraphStyle(
                "HeaderWrap",
                fontName="Helvetica-Bold",
                fontSize=TABLE_HEADER_PT,
                alignment=TA_CENTER,
                leading=9,
            )
            base_style = ParagraphStyle("Base", fontName="Helvetica", fontSize=TABLE_BODY_PT, leading=9, alignment=TA_CENTER)
            left_style = ParagraphStyle("Left", parent=base_style, alignment=TA_LEFT)
            center_style = ParagraphStyle("Center", parent=base_style, alignment=TA_CENTER)

            def fit_text(value, width, min_size=6, max_size=TABLE_BODY_PT, style=None):
                txt = str(value or "")
                # strip common Odoo HTML wrappers like <p>, <p class="...">, </p>
                txt = re.sub(r"</?p\b[^>]*>", "", txt, flags=re.IGNORECASE).strip()

                s = max_size
                while stringWidth(txt, "Helvetica", s) > width and s > min_size:
                    s -= 0.5
                if style is None:
                    style = center_style
                return Paragraph(x(txt).replace("\n", "<br/>"), ParagraphStyle("AutoFit", parent=style, fontSize=s))

            data = [[Paragraph(h, header_style) for h in headers]]

            # Equal widths for now (tune later if needed)
            col_widths = [doc_w * (1 / len(headers)) for _ in headers]

            # body rows
            for r in rows:
                data.append([
                    fit_text(r.get("batch"), col_widths[0], style=center_style),
                    fit_text(r.get("kit_ref"), col_widths[1], style=center_style),
                    fit_text(r.get("material_ref"), col_widths[2], style=left_style),
                    fit_text(r.get("material_coc"), col_widths[3], style=center_style),
                    fit_text(r.get("material_batch"), col_widths[4], style=center_style),
                    fit_text(r.get("minus18_expiry"), col_widths[5], style=center_style),
                    fit_text(r.get("material_batch_summary"), col_widths[6], style=center_style),
                ])

            t = Table(data, colWidths=col_widths, spaceBefore=0, spaceAfter=0)
            t.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), header_bg),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ("LINEABOVE", (0, 0), (-1, 0), 0.5, colors.black),
                ("LINEBELOW", (0, 0), (-1, -1), 0.5, colors.black),
            ]))
            return t

        # ── Signoff (your existing function kept)
        def make_signoff_row(doc_w, ratios=(0.82, 0.03, 0.15)):
            w1, w2, w3 = ratios
            col_w = [doc_w * w1, doc_w * w2, doc_w * w3]

            cert = (
                "We certify that the whole consignment listed above has been inspected, tested and unless "
                "otherwise stated, conforms to the appropriate agreed specifications of the contract order "
                "and any associated supply level agreement. "
                "(ASQR-1, PW-QA6088, PWA300, F-MASTER, PWA477) Intended for P&W end use.\n\n"
                "Velocity Composites is a AS 9100 Revision D & BS EN ISO 9001:2015 registered company, "
                "certificate number 25820."
            )
            para = _p(cert, BODY_P)

            SIG_LINE_THICK = 0.6

            sig = Table(
                [[Paragraph("Signed (Velocity)", BODY_L), "", Paragraph("Print:", BODY_L), ""]],
                colWidths=[80, 220, 40, 220],
                style=TableStyle([
                    ("ALIGN", (0, 0), (-1, -1), "LEFT"),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LINEBELOW", (1, 0), (1, 0), SIG_LINE_THICK, colors.black),
                    ("LINEBELOW", (3, 0), (3, 0), SIG_LINE_THICK, colors.black),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ]),
            )

            left = Table([[para], [sig]], style=TableStyle([
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]))

            ib = Paragraph("Inspected<br/>By", ParagraphStyle("ib", alignment=TA_CENTER, fontName="Helvetica", fontSize=9, leading=11))
            stamp = Table([[""]], colWidths=[40], rowHeights=[40], style=TableStyle([("BOX", (0, 0), (0, 0), 0.5, colors.black)]))
            right = Table([[ib], [stamp]], style=TableStyle([
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]))

            top_box = Table([[left, "", right]], colWidths=col_w, style=TableStyle([
                ("BOX", (0, 0), (0, 0), 0.5, colors.black),
                ("BOX", (2, 0), (2, 0), 0.5, colors.black),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]))

            receipt_title = Paragraph("<b>Customer Receipt</b>", BODY_LB)
            receipt_table = Table(
                [[Paragraph("Received by Sign:", BODY_L), "", Paragraph("Print:", BODY_L), "", Paragraph("Date:", BODY_L), ""]],
                colWidths=[75, 150, 35, 150, 30, 100],
                style=TableStyle([
                    ("ALIGN", (0, 0), (-1, -1), "LEFT"),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LINEBELOW", (1, 0), (1, 0), SIG_LINE_THICK, colors.black),
                    ("LINEBELOW", (3, 0), (3, 0), SIG_LINE_THICK, colors.black),
                    ("LINEBELOW", (5, 0), (5, 0), SIG_LINE_THICK, colors.black),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ]),
            )

            customer_box = Table([[receipt_title], [receipt_table]], style=TableStyle([
                ("BOX", (0, 0), (-1, -1), 0.5, colors.black),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]))

            return Table([[top_box], [Spacer(1, 6)], [customer_box]], style=TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))

        # ── Build DATA rows from move lines (your mapping)
        picking = self

        order_c_of_c = (picking.name or "")[-5:]
        order_no = (picking.sale_id.client_order_ref or "")
        order_dep_date = _fmt_date(picking.vc_departure_time)
        order_temp_log_id = picking.temp_log_id

        # Prefer the Sales Order delivery address (partner_shipping_id).
        # Fallback to picking.partner_id if no sale/order shipping address is available.
        deliver_partner = picking.sale_id.partner_shipping_id if picking.sale_id and picking.sale_id.partner_shipping_id else picking.partner_id
        
        deliver_to_addr = [
            deliver_partner.street or "",
            deliver_partner.street2 or "",
            ", ".join([p for p in [deliver_partner.city, deliver_partner.state_id.name if deliver_partner.state_id else None] if p]) or "",
            deliver_partner.zip or "",
            deliver_partner.country_id.name if deliver_partner.country_id else "",
        ]
        deliver_to_addr = [line for line in deliver_to_addr if line]

        table_rows = []

        # Use move_line_ids (Detailed Operations)
        for ml in picking.move_line_ids:
            lot = ml.lot_id
            product = ml.product_id
            if not lot or not product:
                continue

            # Batch = Lot/Serial Number
            batch = lot.name or ""

            # Kit Ref = product display name
            default_code = product.default_code or ""
            name = product.display_name or product.name or ""
            kit_ref = f"{default_code}\n{name}" if default_code else name

            # Material Ref = Product "Internal Notes" (product.template.description)
            material_ref = (product.product_tmpl_id.description or "")

            # Material C. of C. = product lot x_cert_of_conformity_ref
            material_coc = (lot.x_cert_of_conformity_ref or "").strip()

            # Components: duplicate row per component
            comps = lot.vc_components
            if comps:
                for comp in comps:
                    comp_lot = comp.component_lot_id
                    comp_exp_dt = getattr(comp, "expiration_date", None) or (comp_lot.expiration_date if comp_lot else None)
                    material_batch = comp_lot.name if comp_lot else ""
                    material_batch_summary = material_batch[-4:] if material_batch else ""
                    
                    table_rows.append({
                        "batch": batch,
                        "kit_ref": kit_ref,
                        "material_ref": material_ref,
                        "material_coc": material_coc,
                        "material_batch": material_batch,
                        "minus18_expiry": _fmt_date(comp_exp_dt),
                        "material_batch_summary": material_batch_summary,
                    })

            else:
                # no components -> still output one row with empty Material Batch
                table_rows.append({
                    "batch": batch,
                    "kit_ref": kit_ref,
                    "material_ref": material_ref,
                    "material_coc": material_coc,
                    "material_batch": "",
                    "minus18_expiry": "",
                    "material_batch_summary": "",
                })

        data = {
            "deliver_to_name": deliver_partner.name or "",
            "deliver_to_addr": deliver_to_addr,
            "order_no": order_no,
            "coc_no": order_c_of_c,
            "right_values": {
                "Date": order_dep_date,
                "Temp Log ID": order_temp_log_id,
            },
            "table": {"rows": table_rows},
            "logo_path": get_module_resource("velocity_composite", "static/description", "icon.png"),
        }

        # ── Render to memory + attach
        buffer = BytesIO()
        draw_header._data = data

        doc = SimpleDocTemplate(
            buffer,
            pagesize=landscape(A4),
            leftMargin=ML,
            rightMargin=MR,
            topMargin=BODY_TOP_MARGIN,
            bottomMargin=36,
        )

        story = [
            make_body_table_products(doc.width, data["table"]["rows"]),
            Spacer(1, 10),
            KeepTogether(make_signoff_row(doc.width)),
        ]

        doc.build(story, onFirstPage=draw_header, onLaterPages=draw_header, canvasmaker=NumberedCanvas)

        pdf_content = buffer.getvalue()
        buffer.close()

        attachment = self.env["ir.attachment"].create({
            "name": f"CofC - {self.display_name}.pdf",
            "type": "binary",
            "datas": base64.b64encode(pdf_content),
            "mimetype": "application/pdf",
            "res_model": self._name,
            "res_id": self.id,
        })

        return {
            "type": "ir.actions.act_url",
            "url": f"/web/content/{attachment.id}?download=true",
            "target": "self",
        }
