from odoo import models, fields
import base64
from io import BytesIO


class ProductTemplate(models.Model):
    _inherit = "product.template"

    line_number = fields.Char(string="Line Number")


class StockPickingGENDeliveryDocs(models.AbstractModel):
    _inherit = "stock.picking"

    def action_generate_general_doc_pdf(self):
        import logging
        from odoo.modules.module import get_module_resource

        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.pdfgen import canvas
        from reportlab.lib import colors
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfbase import pdfmetrics
        from reportlab.graphics.barcode import code128
        from reportlab.platypus import (
            SimpleDocTemplate,
            Table,
            TableStyle,
            Paragraph,
            Spacer,
            KeepTogether,
        )
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.enums import TA_LEFT, TA_CENTER
        from xml.sax.saxutils import escape as x

        self.ensure_one()

        _logger = logging.getLogger(__name__)
        _logger.info(">>>>>> action_generate_general_doc_pdf CALLED for record(s): %s", self.ids)

        TITLE = "CERTIFICATE OF CONFORMITY / DELIVERY NOTE"

        COMPANY_ADDR = [
            "Velocity Composites plc",
            "AMS Technology Park",
            "Billington Road",
            "Burnley  BB11 5UB",
            "01282 577577",
        ]

        FOOTER_TEXT = (
            "REGISTERED OFFICE: AMS Technology Park, Billington Road, Burnley BB11 5UB   "
            "REGISTERED IN ENGLAND No. 6389233"
        )

        ML = MR = 36
        TOP = 12
        PAD = 8
        GUTTER = 10

        COL_PCT_5 = [45, 10, 15, 15, 10]

        TITLE_PT = 32
        ADDR_PT = 10
        LOGO_SQ = 72

        BAR_H = 32
        BAR_W_DEFAULT = 0.78
        ROW_GAP = 12
        AIRBUS_GAP = 10

        LEFT_ADDR_SP = 12
        RIGHT_LINE_SPACING = 15
        NAME_OFFSET = 64

        ROW1_TO_ROW2_GAP = -10
        BORDER_THICKNESS = 0.5

        BODY_TOP_MARGIN = 200

        TABLE_BODY_PT = 8
        SIG_LINE_THICK = 0.6
        END_ROW_RATIOS = (0.82, 0.03, 0.15)

        def _style(name, **kwargs):
            return ParagraphStyle(name, **kwargs)

        BODY_P = _style(
            "BODY_P",
            fontName="Helvetica",
            fontSize=TABLE_BODY_PT,
            leading=TABLE_BODY_PT + 1,
        )

        BODY_L = _style(
            "BODY_L",
            parent=BODY_P,
            alignment=TA_LEFT,
        )

        BODY_LB = _style(
            "BODY_LB",
            parent=BODY_L,
            fontName="Helvetica-Bold",
        )

        def _p(txt, st=BODY_P):
            return Paragraph(x(str(txt or "")).replace("\n", "<br/>"), st)

        def _cell(txt, style):
            return Paragraph(x(str(txt or "")).replace("\n", "<br/>"), style)

        def _fmt_date(dt):
            if not dt:
                return ""
            return fields.Datetime.context_timestamp(self, dt).strftime("%d/%m/%Y")

        def _fmt_float(value):
            return f"{float(value or 0.0):.2f}"

        def _safe_float(value):
            try:
                return float(value or 0.0)
            except Exception:
                return 0.0

        def _get_template_line_number(*products):
            """
            Get line_number by explicitly querying product.template.

            Priority is the order passed in. For this document we pass the
            delivered/kit product first, because the Line No. belongs to the
            customer-facing product line. Component/BOM products are fallbacks.
            """
            ProductTemplate = self.env["product.template"].sudo()

            for product in products:
                if not product:
                    continue

                product = product.sudo()

                # 1) Exact template behind this variant.
                tmpl = product.product_tmpl_id.sudo()
                if tmpl and tmpl.line_number:
                    return tmpl.line_number

                # 2) Explicit product.template search by id.
                if tmpl:
                    found = ProductTemplate.search([
                        ("id", "=", tmpl.id),
                        ("line_number", "!=", False),
                    ], limit=1)
                    if found:
                        return found.line_number

                # 3) Explicit product.template search by Internal Reference.
                # In Odoo 16 default_code is searchable on product.template.
                if product.default_code:
                    found = ProductTemplate.search([
                        ("default_code", "=", product.default_code),
                        ("line_number", "!=", False),
                    ], limit=1)
                    if found:
                        return found.line_number

                # 4) Last fallback by template/product display name.
                if tmpl and tmpl.name:
                    found = ProductTemplate.search([
                        ("name", "=", tmpl.name),
                        ("line_number", "!=", False),
                    ], limit=1)
                    if found:
                        return found.line_number

            return ""

        def _fm(name, size):
            font_face = pdfmetrics.getFont(name).face
            ascent = font_face.ascent * size / 1000.0
            descent = font_face.descent * size / 1000.0
            return ascent, descent

        def _fit_size(cnv, text, font, max_pt, span_w, min_pt=8):
            size = max_pt
            while cnv.stringWidth(text, font, size) > span_w and size > min_pt:
                size -= 1
            return size

        def _col_widths(ratios, usable_w, gutter):
            total = sum(ratios) or 1.0
            base = usable_w - (len(ratios) - 1) * gutter
            return [base * (ratio / total) for ratio in ratios]

        def _col_lefts(col_widths, x0, gutter):
            xs = [x0]
            for i in range(1, len(col_widths)):
                xs.append(xs[-1] + col_widths[i - 1] + gutter)
            return xs

        def _logo(cnv, path, x_left, col_w, y_mid, sq):
            try:
                img = ImageReader(path)
            except Exception:
                return

            iw, ih = img.getSize()
            avail = min(sq, max(12, col_w - 2 * PAD))
            scale = min(avail / iw, avail / ih)

            w = iw * scale
            h = ih * scale

            cnv.drawImage(
                path,
                x_left + (col_w - w) / 2.0,
                y_mid - h / 2.0,
                w,
                h,
                preserveAspectRatio=True,
                mask="auto",
            )

        def _barcode_row(cnv, label, value, col2_x, col3_left, col3_w, row_top):
            value = str(value or "")

            probe = code128.Code128(
                value,
                barHeight=BAR_H,
                barWidth=1.0,
                humanReadable=False,
            )

            bw = min(
                BAR_W_DEFAULT,
                max(0.18, col3_w / getattr(probe, "width", 220.0)),
            )

            bc = code128.Code128(
                value,
                barHeight=BAR_H,
                barWidth=bw,
                humanReadable=False,
            )

            x0 = col3_left + (col3_w - bc.width) / 2.0
            bc.drawOn(cnv, x0, row_top - BAR_H)

            cnv.setFont("Helvetica", 10)
            cnv.drawCentredString(
                x0 + bc.width / 2.0,
                row_top - BAR_H - 9,
                value,
            )

            cnv.setFont("Helvetica-Bold", 11)
            cnv.drawString(
                col2_x,
                row_top - BAR_H / 2.0 - 2.5,
                label,
            )

        def draw_header(cnv, doc):
            d = draw_header._data

            logo_path = d.get("logo_path") or get_module_resource(
                "velocity_composite",
                "static/description",
                "icon.png",
            )

            W, H = doc.pagesize
            usable = W - ML - MR

            cw = _col_widths(COL_PCT_5, usable, GUTTER)
            cx = _col_lefts(cw, ML, GUTTER)

            span_w = cw[0] + GUTTER + cw[1] + GUTTER + cw[2] - 2 * PAD
            title_size = _fit_size(cnv, TITLE, "Helvetica-Bold", TITLE_PT, span_w, 18)

            asc_t, des_t = _fm("Helvetica-Bold", title_size)
            title_h = asc_t - des_t

            addr_size = _fit_size(
                cnv,
                max(COMPANY_ADDR, key=len),
                "Helvetica",
                ADDR_PT,
                cw[4] - 2 * PAD,
                8,
            )

            asc_a, des_a = _fm("Helvetica", addr_size)
            addr_h = asc_a - des_a + (len(COMPANY_ADDR) - 1) * 13

            row1_h = max(LOGO_SQ, title_h, addr_h) + 4
            row1_top = H - TOP
            row1_mid = row1_top - row1_h / 2.0
            row1_bottom = row1_top - row1_h

            cnv.setFont("Helvetica-Bold", title_size)
            cnv.drawString(ML, row1_mid - (asc_t + des_t) / 2.0, TITLE)

            cnv.setFont("Helvetica", addr_size)
            right_edge = cx[4] + cw[4] - PAD
            y = row1_mid + addr_h / 2.0 - asc_a

            for line in COMPANY_ADDR:
                cnv.drawRightString(right_edge, y, line)
                y -= 13

            _logo(cnv, logo_path, cx[3], cw[3], row1_mid + 2, LOGO_SQ)

            top2 = row1_bottom - ROW1_TO_ROW2_GAP

            row2_1_top = top2 - PAD + 2
            row2_2_top = row2_1_top - (BAR_H + 9 + ROW_GAP)
            airbus_y = row2_2_top - BAR_H - 9 - AIRBUS_GAP

            right_center = (row2_1_top + airbus_y) / 2.0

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

            for line in lines[1:]:
                yy -= LEFT_ADDR_SP
                cnv.drawString(ML + PAD, yy, line)

            _barcode_row(cnv, "Order No.", d.get("order_no", ""), cx[1], cx[2], cw[2], row2_1_top)
            _barcode_row(cnv, "C of C", d.get("coc_no", ""), cx[1], cx[2], cw[2], row2_2_top)

            cnv.setFont("Helvetica-Bold", 10)
            cnv.drawString(cx[1], airbus_y, "Airbus Approval no.")

            cnv.setFont("Helvetica", 10)
            cnv.drawCentredString(
                cx[2] + cw[2] / 2.0,
                airbus_y,
                d.get("airbus_approval", ""),
            )

            border_x = ML
            border_w = cx[2] + cw[2] + PAD - border_x
            border_top = max(row2_1_top, deliver_y) + PAD
            border_bottom = min(airbus_y, left_bottom_y) - PAD

            cnv.saveState()
            cnv.setLineWidth(BORDER_THICKNESS)
            cnv.rect(border_x, border_bottom, border_w, border_top - border_bottom, 1, 0)
            cnv.restoreState()

        class NumberedCanvas(canvas.Canvas):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self._states = []

            def showPage(self):
                self._states.append(dict(self.__dict__))
                self._startPage()

            def save(self):
                page_count = len(self._states)

                for state in self._states:
                    self.__dict__.update(state)
                    self._footer(page_count)
                    super().showPage()

                super().save()

            def _footer(self, page_count):
                W, _ = self._pagesize
                y = 18

                self.setFont("Helvetica", 8.5)
                self.drawCentredString(W / 2.0, y, FOOTER_TEXT)
                self.drawRightString(W - MR, y, f"Page {self._pageNumber} of {page_count}")

        def make_body_table(doc_w, rows=None, header_bg=colors.lightgrey):
            headers = [
                "Line No.",
                "Batch",
                "Kit Ref.",
                "Kit Desc.",
                "Part No.",
                "Mat. Ref.",
                "Mat. Sup. Batch",
                "Mat. Sup. C of C",
                "Tack Life",
                "Work Life",
                "-18 Expiry Date",
            ]

            header_style = ParagraphStyle(
                "MiddleTableHeader",
                fontName="Helvetica-Bold",
                fontSize=8,
                leading=9,
                alignment=TA_CENTER,
            )

            body_style = ParagraphStyle(
                "MiddleTableBody",
                fontName="Helvetica",
                fontSize=8,
                leading=9,
                alignment=TA_CENTER,
            )

            data = [[Paragraph(header, header_style) for header in headers]]

            for row in rows or []:
                data.append([
                    _cell(row.get("line_number", ""), body_style),
                    _cell(row.get("batch", ""), body_style),
                    _cell(row.get("kit_ref", ""), body_style),
                    _cell(row.get("kit_desc", ""), body_style),
                    _cell(row.get("part_no", ""), body_style),
                    _cell(row.get("mat_ref", ""), body_style),
                    _cell(row.get("mat_sup_batch", ""), body_style),
                    _cell(row.get("mat_sup_cofc", ""), body_style),
                    _cell(row.get("tack_life", ""), body_style),
                    _cell(row.get("work_life", ""), body_style),
                    _cell(row.get("frz_expiry", ""), body_style),
                ])

            col_widths = [
                doc_w * 0.06,
                doc_w * 0.08,
                doc_w * 0.09,
                doc_w * 0.15,
                doc_w * 0.12,
                doc_w * 0.09,
                doc_w * 0.11,
                doc_w * 0.10,
                doc_w * 0.06,
                doc_w * 0.06,
                doc_w * 0.08,
            ]

            table = Table(data, colWidths=col_widths, spaceBefore=0, spaceAfter=0)

            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), header_bg),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ("LINEABOVE", (0, 0), (-1, 0), 0.5, colors.black),
                ("LINEBELOW", (0, 0), (-1, -1), 0.5, colors.black),
            ]))

            return table

        def make_signoff_row(doc_w, ratios=END_ROW_RATIOS):
            w1, w2, w3 = ratios
            col_w = [doc_w * w1, doc_w * w2, doc_w * w3]

            cert = (
                "We certify that the whole consignment listed above has been inspected, tested and unless "
                "otherwise stated, conforms to the appropriate agreed specifications of the contract order "
                "and any associated supply level agreement.\n\n"
                "Velocity Composites is a AS 9100 Revision D & BS EN ISO 9001:2015 registered company, "
                "certificate number 25820,"
            )

            para = _p(cert, BODY_P)

            sig = Table(
                [[
                    Paragraph("Signed (Velocity)", BODY_L),
                    "",
                    Paragraph("Print:", BODY_L),
                    "",
                ]],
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

            left = Table(
                [[para], [sig]],
                style=TableStyle([
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]),
            )

            inspected_by = Paragraph(
                "Inspected<br/>By",
                ParagraphStyle(
                    "InspectedBy",
                    alignment=TA_CENTER,
                    fontName="Helvetica",
                    fontSize=9,
                    leading=11,
                ),
            )

            stamp = Table(
                [[""]],
                colWidths=[40],
                rowHeights=[40],
                style=TableStyle([
                    ("BOX", (0, 0), (0, 0), 0.5, colors.black),
                ]),
            )

            right = Table(
                [[inspected_by], [stamp]],
                style=TableStyle([
                    ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ]),
            )

            top_box = Table(
                [[left, "", right]],
                colWidths=col_w,
                style=TableStyle([
                    ("BOX", (0, 0), (0, 0), 0.5, colors.black),
                    ("BOX", (2, 0), (2, 0), 0.5, colors.black),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                ]),
            )

            receipt_title = Paragraph("<b>Customer Receipt</b>", BODY_LB)

            receipt_table = Table(
                [[
                    Paragraph("Received by Sign:", BODY_L),
                    "",
                    Paragraph("Print:", BODY_L),
                    "",
                    Paragraph("Date:", BODY_L),
                    "",
                ]],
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

            customer_box = Table(
                [[receipt_title], [receipt_table]],
                style=TableStyle([
                    ("BOX", (0, 0), (-1, -1), 0.5, colors.black),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]),
            )

            return Table(
                [[top_box], [Spacer(1, 6)], [customer_box]],
                style=TableStyle([
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]),
            )

        picking = self

        order_c_of_c = (picking.name or "")[-5:]
        order_no = picking.sale_id.client_order_ref or ""
        order_dep_date = _fmt_date(picking.vc_departure_time)
        order_temp_log_id = picking.temp_log_id or ""

        partner = picking.partner_id

        deliver_to_addr = [
            partner.street or "",
            partner.street2 or "",
            f"{partner.city or ''}, {partner.state_id.name or ''}".strip(", "),
            partner.zip or "",
            partner.country_id.name or "",
        ]
        deliver_to_addr = [line for line in deliver_to_addr if line]

        table_rows_raw = []

        def _append_component_row(
            line_number="",
            batch="",
            kit_ref="",
            kit_desc="",
            part_no="",
            mat_ref="",
            mat_sup_batch="",
            mat_sup_cofc="",
            tack_life_value=None,
            work_life_value=None,
            expiry_date=None,
        ):
            table_rows_raw.append({
                "line_number": line_number or "",
                "batch": batch or "",
                "kit_ref": kit_ref or "",
                "kit_desc": kit_desc or "",
                "part_no": part_no or "",
                "mat_ref": mat_ref or "",
                "mat_sup_batch": mat_sup_batch or "",
                "mat_sup_cofc": mat_sup_cofc or "",
                "tack_life_value": tack_life_value,
                "work_life_value": work_life_value,
                "expiry_date": expiry_date,
            })

        for move_line in picking.move_line_ids:
            kit_lot = move_line.lot_id
            product = move_line.product_id

            if not product:
                continue

            bom = self.env["mrp.bom"].search([
                "|",
                ("product_id", "=", product.id),
                ("product_tmpl_id", "=", product.product_tmpl_id.id),
            ], limit=1)

            bom_lines = bom.bom_line_ids if bom else self.env["mrp.bom.line"]
            kit_components = kit_lot.vc_components if kit_lot else self.env["stock.lot"]

            if kit_components:
                for component in kit_components:
                    component_lot = component.component_lot_id

                    if not component_lot:
                        continue

                    component_product = component_lot.product_id

                    matching_bom_lines = bom_lines.filtered(
                        lambda bl: bl.product_id == component_product
                    )

                    if not matching_bom_lines:
                        matching_bom_lines = bom_lines

                    default_work_life = component_product.default_work_life or 0.0
                    actual_life = component_lot.vc_actual_life_hrs or 0.0
                    current_ambient = component_lot.vc_current_remaining_life_hrs or 0.0
                    work_life = default_work_life - (actual_life - current_ambient)

                    tack_life = _safe_float(component_lot.vc_remaining_life_hrs)
                    expiry_date = component_lot.expiration_date

                    if matching_bom_lines:
                        for bom_line in matching_bom_lines:
                            _append_component_row(
                                line_number=_get_template_line_number(product, bom_line.product_id, component_product),
                                batch=kit_lot.name or "",
                                kit_ref=product.default_code or "",
                                kit_desc=product.name or "",
                                part_no=product.description_sale or "",
                                mat_ref=bom_line.product_id.default_code or "",
                                mat_sup_batch=component_lot.name or "",
                                mat_sup_cofc=component_lot.x_cert_of_conformity_ref or "",
                                tack_life_value=tack_life,
                                work_life_value=work_life,
                                expiry_date=expiry_date,
                            )
                    else:
                        _append_component_row(
                            line_number=_get_template_line_number(product, component_product),
                            batch=kit_lot.name or "",
                            kit_ref=product.default_code or "",
                            kit_desc=product.name or "",
                            part_no=product.description_sale or "",
                            mat_ref=component_product.default_code or "",
                            mat_sup_batch=component_lot.name or "",
                            mat_sup_cofc=component_lot.x_cert_of_conformity_ref or "",
                            tack_life_value=tack_life,
                            work_life_value=work_life,
                            expiry_date=expiry_date,
                        )

            else:
                if bom_lines:
                    for bom_line in bom_lines:
                        _append_component_row(
                            line_number=_get_template_line_number(product, bom_line.product_id),
                            batch=kit_lot.name or "",
                            kit_ref=product.default_code or "",
                            kit_desc=product.name or "",
                            part_no=product.description_sale or "",
                            mat_ref=bom_line.product_id.default_code or "",
                        )
                else:
                    _append_component_row(
                        line_number=_get_template_line_number(product),
                        batch=kit_lot.name or "",
                        kit_ref=product.default_code or "",
                        kit_desc=product.name or "",
                        part_no=product.description_sale or "",
                    )

        grouped_rows = {}

        for row in table_rows_raw:
            group_key = (
                row["line_number"],
                row["batch"],
                row["kit_ref"],
                row["kit_desc"],
                row["part_no"],
                row["mat_ref"],
            )
            grouped_rows.setdefault(group_key, []).append(row)

        table_rows = []

        for group_key, group_lines in grouped_rows.items():
            tack_values = [
                row["tack_life_value"]
                for row in group_lines
                if row["tack_life_value"] is not None
            ]
            work_values = [
                row["work_life_value"]
                for row in group_lines
                if row["work_life_value"] is not None
            ]
            expiry_values = [
                row["expiry_date"]
                for row in group_lines
                if row["expiry_date"]
            ]

            min_tack_life = min(tack_values) if tack_values else None
            min_work_life = min(work_values) if work_values else None
            earliest_expiry = min(expiry_values) if expiry_values else None

            for index, row in enumerate(group_lines):
                is_first_row = index == 0

                table_rows.append({
                    "line_number": row["line_number"] if is_first_row else "",
                    "batch": row["batch"] if is_first_row else "",
                    "kit_ref": row["kit_ref"] if is_first_row else "",
                    "kit_desc": row["kit_desc"] if is_first_row else "",
                    "part_no": row["part_no"] if is_first_row else "",
                    "mat_ref": row["mat_ref"] if is_first_row else "",
                    "mat_sup_batch": row["mat_sup_batch"],
                    "mat_sup_cofc": row["mat_sup_cofc"],
                    "tack_life": _fmt_float(min_tack_life) if is_first_row and min_tack_life is not None else "",
                    "work_life": _fmt_float(min_work_life) if is_first_row and min_work_life is not None else "",
                    "frz_expiry": _fmt_date(earliest_expiry) if is_first_row and earliest_expiry else "",
                })

        data = {
            "deliver_to_name": partner.name or "",
            "deliver_to_addr": deliver_to_addr,
            "order_no": order_no,
            "coc_no": order_c_of_c,
            "airbus_approval": "308636",
            "right_values": {
                "Date": order_dep_date,
                "Temp Log ID": order_temp_log_id,
                "Tack Life (hrs)": "",
                "Working Life (hrs)": "",
                "-18 Expiry": "",
            },
            "logo_path": get_module_resource(
                "velocity_composite",
                "static/description",
                "icon.png",
            ),
        }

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
            make_body_table(doc.width, table_rows),
            Spacer(1, 10),
            KeepTogether(make_signoff_row(doc.width)),
        ]

        doc.build(
            story,
            onFirstPage=draw_header,
            onLaterPages=draw_header,
            canvasmaker=NumberedCanvas,
        )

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
