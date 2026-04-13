from odoo import models, fields, api
from odoo.exceptions import UserError
import base64
from io import BytesIO

from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen import canvas
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, KeepTogether
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.enums import TA_LEFT, TA_CENTER
from reportlab.graphics.barcode import code128
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth


class StockPickingSAFDeliveryDocs(models.AbstractModel):
    _inherit = 'stock.picking'

    def action_generate_saf_delivery_pdf(self):
        """Build the CofC/Delivery Note PDF, supporting multiple masterkits (each with its own data8/rows2/rows5),
        attach it to the record, and return a download URL. Visual layout unchanged."""
        import logging
        import math
        from datetime import datetime, timedelta
        from odoo.modules.module import get_module_resource
        from io import BytesIO
        import base64, os, re
        # ── ReportLab
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.pdfgen import canvas
        from reportlab.lib.utils import ImageReader
        from reportlab.graphics.barcode import code128, createBarcodeDrawing
        from reportlab.pdfbase import pdfmetrics
        from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, KeepTogether
        from reportlab.lib import colors
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
        from xml.sax.saxutils import escape as x
    
        self.ensure_one()

        # Require departure time
        if not self.vc_departure_time:
            raise UserError("Departure Time is not set. Please enter a Departure Time before printing the SAF Delivery Document.")

    
        _logger = logging.getLogger(__name__)
        _logger.info(">>>>>> action_delivery_pdf CALLED for record(s): %s", self.ids)
    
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
        ML = MR = 36; TOP = 12; PAD = 8; GUTTER = 10
        COL_PCT_5 = [45,10,15,15,10]
        TITLE_PT = 32; ADDR_PT = 10; LOGO_SQ = 72
        BAR_H = 32; BAR_W_DEFAULT = 0.78
        ROW_GAP = 12; AIRBUS_GAP = 10
        LEFT_ADDR_SP = 12; RIGHT_LINE_SPACING = 15; NAME_OFFSET = 64
        ROW1_TO_ROW2_GAP = -10; BORDER_THICKNESS = 0.5
        BODY_TOP_MARGIN = 200
        FOOTER_TEXT = ("REGISTERED OFFICE: AMS Technology Park, Billington Road, Burnley BB11 5UB   "
                       "REGISTERED IN ENGLAND No. 6389233")
    
        # Main table ratios (keep as in your version)
        HEADER_WIDTHS = [1, 1.5, 2, 2, 0.5, 0.25, 0.25, 0.5]
        ROW2_WIDTHS   = [1, 7]               # 2-col rows
        ROW5_WIDTHS   = [1,1,1,1,4]          # "5-col" logical segments; cols 2 & 4 fixed labels
        TABLE_HEADER_PT = 9
        TABLE_BODY_PT   = 8
        TABLE_CELL_PAD  = 4
        BARCODE_MIN_W   = 60
    
        END_ROW_RATIOS = (0.82, 0.03, 0.15)
        SIG_COLS = (48, 220, 78, 220)
        SIG_LINE_THICK = 0.6
    
        # ── Styles
        def _style(name, **kw): return ParagraphStyle(name, **kw)
        BODY_P  = _style('BODY_P',  fontName='Helvetica', fontSize=TABLE_BODY_PT, leading=TABLE_BODY_PT+1)
        BODY_C  = _style('BODY_C',  parent=BODY_P, alignment=TA_CENTER)
        BODY_L  = _style('BODY_L',  parent=BODY_P, alignment=TA_LEFT)
        BODY_R  = _style('BODY_R',  parent=BODY_P, alignment=TA_RIGHT)
        BODY_CB = _style('BODY_CB', parent=BODY_C, fontName='Helvetica-Bold')
        BODY_LB = _style('BODY_LB', parent=BODY_L, fontName='Helvetica-Bold')
        BODY_RB = _style('BODY_RB', parent=BODY_R, fontName='Helvetica-Bold')
        SMALL_C = _style('SMALL_C', fontName='Helvetica', fontSize=TABLE_BODY_PT,
                         leading=TABLE_BODY_PT+1, alignment=TA_CENTER)
    
        def _p(txt, st=BODY_C):  # wrap + preserve newlines
            return Paragraph(x(str(txt or "")).replace("\n", "<br/>"), st)
    
        # ── Helpers
        def _fm(name, size):
            f = pdfmetrics.getFont(name).face
            return f.ascent*size/1000.0, f.descent*size/1000.0
    
        def _fit_size(cnv, text, font, max_pt, span_w, min_pt=8):
            s = max_pt
            while cnv.stringWidth(text, font, s) > span_w and s > min_pt: s -= 1
            return s
    
        def _col_widths(ratios, usable_w, gut):
            p = [r/(sum(ratios) or 1.0) for r in ratios]; base = usable_w - (len(ratios)-1)*gut
            return [base*pp for pp in p]
    
        def _col_lefts(cw, x0, gut):
            xs=[x0]
            for i in range(1,len(cw)): xs.append(xs[-1]+cw[i-1]+gut)
            return xs
    
        def _logo(cnv, path, x_left, col_w, y_mid, sq):
            try:
                img = ImageReader(path)
            except Exception:
                return
            iw, ih = img.getSize()
            avail = min(sq, max(12, col_w-2*PAD)); s = min(avail/iw, avail/ih)
            w,h = iw*s, ih*s
            cnv.drawImage(path, x_left+(col_w-w)/2.0, y_mid-h/2.0, w, h, preserveAspectRatio=True, mask='auto')
    
        def _barcode_row(cnv, label, value, col2_x, col3_left, col3_w, row_top):
            probe = code128.Code128(value, barHeight=BAR_H, barWidth=1.0, humanReadable=False)
            bw = min(BAR_W_DEFAULT, max(0.18, col3_w / getattr(probe, "width", 220.0)))
            bc = code128.Code128(value, barHeight=BAR_H, barWidth=bw, humanReadable=False)
            x0 = col3_left + (col3_w - bc.width)/2.0
            bc.drawOn(cnv, x0, row_top - BAR_H)
            cnv.setFont("Helvetica", 10); hr_y = row_top - BAR_H - 9
            cnv.drawCentredString(x0 + bc.width/2.0, hr_y, value)
            cnv.setFont("Helvetica-Bold", 11); cnv.drawString(col2_x, row_top - BAR_H/2.0 - 2.5, label)
            return hr_y - ROW_GAP
    
    
        def _min_token_width(s, size):
            s = "" if s is None else str(s)
            toks = re.split(r'\s+', s.replace("\n"," ").strip()) or [""]
            return max(pdfmetrics.stringWidth(t, 'Helvetica', size) for t in toks)
    
        def barcode_cell(value: str, col_w: float):
            from reportlab.graphics.barcode import createBarcodeDrawing
            from reportlab.platypus import Table, TableStyle, Paragraph
            from reportlab.lib import colors
            from reportlab.lib.styles import ParagraphStyle
            from reportlab.lib.enums import TA_CENTER
        
            if not value:
                return ""
        
            # Create base barcode at consistent height
            d = createBarcodeDrawing(
                'Code128',
                value=value,
                barHeight=BAR_H,
                humanReadable=False
            )
        
            # Scale proportionally if too wide, but preserve height
            max_w = max(1.0, col_w * 0.95)
            if d.width > max_w:
                scale = max_w / d.width
                d.scale(scale, 1.0)  # only scale horizontally
                d.width *= scale
        
            d.hAlign = 'CENTER'
        
            human_text = Paragraph(value, ParagraphStyle(
                'barcode_txt',
                fontName='Helvetica',
                fontSize=8,
                alignment=TA_CENTER
            ))
        
            t = Table(
                [[d], [human_text]],
                style=TableStyle([
                    ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                    ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                    ('LEFTPADDING', (0, 0), (-1, -1), 0),
                    ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                    ('TOPPADDING', (0, 0), (-1, -1), 0),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
                ])
            )
            return t

        
        # ── Header / Footer
        def draw_header(cnv, doc):
            d = draw_header._data
            logo = d.get('logo_path') or get_module_resource('velocity_composite', 'static/description', 'icon.png')
        
            W, H = doc.pagesize
            usable = W - ML - MR
            cw = _col_widths(COL_PCT_5, usable, GUTTER)
            cx = _col_lefts(cw, ML, GUTTER)
        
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
        
            # second header band
            top2 = row1_bottom - ROW1_TO_ROW2_GAP
            row2_1_top = top2 - PAD + 2
            row2_2_top = row2_1_top - (BAR_H + 9 + ROW_GAP)
            airbus_y = row2_2_top - BAR_H - 9 - AIRBUS_GAP
        
            right_center = (row2_1_top + airbus_y) / 2.0
            lines = [d.get('deliver_to_name', "").strip()] + list(d.get('deliver_to_addr', []))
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
        
            # --- left barcode rows (renamed)
            _barcode_row(cnv, "Note", d.get('coc_no', ""), cx[1], cx[2], cw[2], row2_1_top)
            _barcode_row(cnv, "Order No.", d.get('order_no', ""), cx[1], cx[2], cw[2], row2_2_top)
        
            # --- Airbus Approval changed to Date, remove right-hand block
            cnv.setFont("Helvetica-Bold", 10)
            cnv.drawString(cx[1], airbus_y, "Date")
            cnv.setFont("Helvetica", 10)
            cnv.drawCentredString(cx[2] + cw[2] / 2.0, airbus_y, d.get('right_values', {}).get("Date", ""))
        
            # box
            border_x = ML
            border_w = (cx[2] + cw[2] + PAD) - border_x
            border_top = max(row2_1_top, deliver_y) + PAD
            border_bottom = min(airbus_y, left_bottom_y) - PAD
            cnv.saveState()
            cnv.setLineWidth(BORDER_THICKNESS)
            cnv.rect(border_x, border_bottom, border_w, border_top - border_bottom, 1, 0)
            cnv.restoreState()
    
        class NumberedCanvas(canvas.Canvas):
            def __init__(self,*a,**k): super().__init__(*a,**k); self._states=[]
            def showPage(self): self._states.append(dict(self.__dict__)); self._startPage()
            def save(self):
                n=len(self._states)
                for s in self._states: self.__dict__.update(s); self._footer(n); super().showPage()
                super().save()
            def _footer(self, n):
                W,_=self._pagesize; y=18
                self.setFont("Helvetica",8.5)
                self.drawCentredString(W/2.0,y,FOOTER_TEXT)
                self.drawRightString(W-MR,y,f"Page {self._pageNumber} of {n}")
    
        # --- helpers used by make_body_table_kits ------------------------------------
        
        def _gap_heights(n, gap=8):
            """Return rowHeights for a table that interleaves a fixed-height blank row
            between n content rows: [None, gap, None, gap, ..., None]."""
            if n <= 1:
                return None
            out = []
            for i in range(2*n - 1):
                out.append(gap if i % 2 else None)
            return out
        
        
            
        # ── Main table for 6 columns
        def make_body_table_kits(doc_w, kits, header_bg=colors.lightgrey):
            # Define headers
            headers = [
                "Batch",
                "Kit ref.",
                "Part no.",
                "Material ref.",
                "Material Supplier Batch",
                "Ambient Expiry Date"
            ]
            data = [headers]
            col_widths = [doc_w * (1/6) for _ in headers]
        
            # Paragraph styles
            base_style = ParagraphStyle(
                'Base',
                fontName='Helvetica',
                fontSize=8,
                leading=9,
                alignment=TA_CENTER,
                wordWrap='CJK',
            )
            left_style = ParagraphStyle('Left', parent=base_style, alignment=TA_LEFT)
            center_style = ParagraphStyle('Center', parent=base_style, alignment=TA_CENTER)
            
            # --- helper to fit text ---
            def fit_text(value, width, min_size=6, max_size=8, style=None):
                """Auto-adjust font size to fit in column width."""
                import re
                text = str(value or "").replace("<p>", "").replace("</p>", "")
                size = max_size
                while stringWidth(text, "Helvetica", size) > width and size > min_size:
                    size -= 0.5
                # --- Force component expiry rows (date + hours) to match Min Kit Life font size (8 pt)
                if "Min Kit Life" not in text and re.search(r"\d{2}/\d{2}/\d{4}", text):
                    size = max_size
                if style is None:
                    style = left_style
                return Paragraph(text, ParagraphStyle('AutoFit', parent=style, fontSize=size))



        
            # Add rows
            for row in kits:
                row_cells = []
                for i, key in enumerate(["batch", "kit_ref", "part_no", "material_ref", "supplier_batch", "ambient_expiry"]):
                    val = row.get(key, "")
                    # If the value is a Platypus Flowable (like a barcode Table), don't wrap it in Paragraph
                    if hasattr(val, "wrapOn") and hasattr(val, "drawOn"):
                        row_cells.append(val)
                    else:
                        # Center specific columns
                        if key in ("part_no", "material_ref", "supplier_batch", "ambient_expiry"):
                            style = center_style
                        else:
                            style = left_style
                        row_cells.append(fit_text(val, col_widths[i], style=style))
                data.append(row_cells)



        
            # Build table
            t = Table(data, colWidths=col_widths)
            t.setStyle(TableStyle([
                ('LINEABOVE', (0, 0), (-1, 0), 0.5, colors.black),
                ('LINEBELOW', (0, 0), (-1, -1), 0.5, colors.black),
                ('BACKGROUND', (0, 0), (-1, 0), header_bg),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('FONTSIZE', (0, 0), (-1, 0), 9),
                ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('LEFTPADDING', (0, 0), (-1, -1), 4),
                ('RIGHTPADDING', (0, 0), (-1, -1), 4),
                ('TOPPADDING', (0, 0), (-1, -1), 3),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
            ]))
            return t

    
        def make_signoff_row(doc_w, ratios=END_ROW_RATIOS):
            w1, w2, w3 = ratios
            col_w = [doc_w * w1, doc_w * w2, doc_w * w3]
        
            # --- Certificate paragraph ---
            cert = (
                "We certify that the whole consignment listed above has been inspected, tested and unless "
                "otherwise stated, conforms to the appropriate agreed specifications of the contract order "
                "and any associated supply level agreement.\n\n"
                "Velocity Composites is a AS 9100 Revision D & BS EN ISO 9001:2015 registered company, "
                "certificate number 25820,"
            )
            para = _p(cert, BODY_P)
        
            # --- Velocity signoff (top box) ---
            sig = Table(
                [[
                    Paragraph("Signed (Velocity)", BODY_L),
                    "",  # signature line
                    Paragraph("Print:", BODY_L),
                    "",  # print line
                ]],
                colWidths=[80, 220, 40, 220],
                style=TableStyle([
                    ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
                    ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            
                    # Draw lines only for input fields
                    ('LINEBELOW', (1, 0), (1, 0), SIG_LINE_THICK, colors.black),
                    ('LINEBELOW', (3, 0), (3, 0), SIG_LINE_THICK, colors.black),
            
                    # Paddings so lines don’t start under labels
                    ('LEFTPADDING', (0, 0), (-1, -1), 4),
                    ('RIGHTPADDING', (0, 0), (-1, -1), 4),
                    ('TOPPADDING', (0, 0), (-1, -1), 6),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
                ])
            )
        
            left = Table([[para], [sig]], style=TableStyle([
                ('LEFTPADDING', (0, 0), (-1, -1), 6),
                ('RIGHTPADDING', (0, 0), (-1, -1), 6),
                ('TOPPADDING', (0, 0), (-1, -1), 6),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
                ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ]))
        
            ib = Paragraph("Inspected<br/>By", ParagraphStyle(
                'ib', alignment=TA_CENTER, fontName='Helvetica', fontSize=9, leading=11))
            stamp = Table([[""]], colWidths=[40], rowHeights=[40],
                          style=TableStyle([('BOX', (0, 0), (0, 0), 0.5, colors.black)]))
            right = Table([[ib], [stamp]], style=TableStyle([
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('LEFTPADDING', (0, 0), (-1, -1), 6),
                ('RIGHTPADDING', (0, 0), (-1, -1), 6),
                ('TOPPADDING', (0, 0), (-1, -1), 6),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
            ]))
        
            # --- Top Signoff Table (Velocity Section) ---
            top_box = Table(
                [[left, "", right]],
                colWidths=col_w,
                style=TableStyle([
                    ('BOX', (0, 0), (0, 0), 0.5, colors.black),
                    ('BOX', (2, 0), (2, 0), 0.5, colors.black),
                    ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                    ('LEFTPADDING', (0, 0), (-1, -1), 0),
                    ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                    ('TOPPADDING', (0, 0), (-1, -1), 0),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
                ])
            )
        
            # --- NEW: Customer Receipt box ---
            receipt_title = Paragraph("<b>Customer Receipt</b>", BODY_LB)
            receipt_table = Table(
                [[
                    Paragraph("Received by Sign:", BODY_L),
                    "",  # signature line
                    Paragraph("Print:", BODY_L),
                    "",  # print line
                    Paragraph("Date:", BODY_L),
                    "",  # date line
                ]],
                colWidths=[75, 150, 35, 150, 30, 100],
                style=TableStyle([
                    # Label alignment
                    ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
                    ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            
                    # Lines only under the empty fields
                    ('LINEBELOW', (1, 0), (1, 0), SIG_LINE_THICK, colors.black),
                    ('LINEBELOW', (3, 0), (3, 0), SIG_LINE_THICK, colors.black),
                    ('LINEBELOW', (5, 0), (5, 0), SIG_LINE_THICK, colors.black),
            
                    # Spacing so the lines don’t sit under labels
                    ('LEFTPADDING', (0, 0), (-1, -1), 4),
                    ('RIGHTPADDING', (0, 0), (-1, -1), 4),
                    ('TOPPADDING', (0, 0), (-1, -1), 4),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
                ])
            )

        
            customer_box = Table(
                [[receipt_title], [receipt_table]],
                style=TableStyle([
                    ('BOX', (0, 0), (-1, -1), 0.5, colors.black),
                    ('LEFTPADDING', (0, 0), (-1, -1), 6),
                    ('RIGHTPADDING', (0, 0), (-1, -1), 6),
                    ('TOPPADDING', (0, 0), (-1, -1), 4),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
                ])
            )
        
            # --- Stack both boxes ---
            return Table(
                [[top_box], [Spacer(1, 6)], [customer_box]],
                style=TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP')])
            )

    
        # ── DATA (supports multiple masterkits via table['kits'])
        def _fmt_date(dt):
            if not dt:
                return ""
            # render with local tz
            return fields.Datetime.context_timestamp(self, dt).strftime('%d/%m/%Y')










        for picking in self:  # LOOP OVER ORDER
            _logger.warning("")
        
            # ----- Order / Header values
            order_c_of_c = (picking.name or "")[-5:]                                  # Document CofC
            order_no = (picking.sale_id.client_order_ref or "")                       # Customer Order Number
            order_dep_date = _fmt_date(picking.vc_departure_time)                     # OUT Departure Time (localised)
            order_temp_log_id = picking.temp_log_id                                   # Temp Log ID
            _logger.warning(f"AC TEST: {order_c_of_c=}")
            _logger.warning(f"AC TEST: {order_no=}")
            _logger.warning(f"AC TEST: {order_dep_date=}")
            _logger.warning(f"AC TEST: {order_temp_log_id=}")
        
            kits_payload = []               # data for table['kits']
            all_subkit_frz_dates = []       # for the global "-18 Expiry" (min)
            all_tack_life_hours = []        # for the global "Tack Life (hrs)" (min)
            all_working_life_hours = []     # collect subkit working life values
            products_data = []
            kit_life_violations = []        # min life violation
        
            from reportlab.platypus import Table, TableStyle, Paragraph
            from reportlab.lib.styles import ParagraphStyle
            from reportlab.lib.enums import TA_CENTER
            from reportlab.lib import colors
        
            # ===========================================================
            # LOOP THROUGH MOVE LINES
            # ===========================================================
            for move_line in picking.move_line_ids:
                lot_serial = move_line.lot_id.name or ""
                product = move_line.product_id
                tmpl = product.product_tmpl_id
                line_number = tmpl.line_number or ""
                category_name = product.categ_id.complete_name or product.categ_id.name or ""
        
                # ===========================================================
                # MASTER KIT LOGIC
                # ===========================================================
                if category_name.strip().upper() == "STRUCTURAL / MASTER KIT":
                    mkt_lot = move_line.lot_id
                    mkt_product = move_line.product_id
            
                    min_kit_life_hours = float(getattr(mkt_product, "vc_delivery_hours", 0.0))
                    min_kit_life_days = int(round(min_kit_life_hours / 24))
            
                    # --- Find MO for this Masterkit
                    production = move_line.move_id.production_id or self.env["mrp.production"].search([
                        ("lot_producing_id", "=", mkt_lot.id)
                    ], limit=1)
            
                    # --- Compute total Bags/Rolls from subkits
                    total_bags = 0
                    total_rolls = 0
                    subkit_lots = []
                    if production:
                        subkit_lots = production.move_raw_ids.mapped("move_line_ids.lot_id")
                        subkit_lots = self.env["stock.lot"].browse(set(subkit_lots.ids))
                        for subkit in subkit_lots:
                            mo_sub = self.env["mrp.production"].search([("lot_producing_id", "=", subkit.id)], limit=1)
                            subkit_prod = mo_sub.product_id if mo_sub and mo_sub.product_id else subkit.product_id
                            total_bags += subkit_prod.kit_bags or 0
                            total_rolls += subkit_prod.kit_rolls or 0
            
                    # --- Masterkit barcodes
                    # Batch barcode for THIS masterkit (was missing / re-used)
                    barcode_batch = barcode_cell(mkt_lot.name or "", col_w=100)
                
                    # Kit-ref barcode (widened but kept centred)
                    barcode_kitref_main = barcode_cell(mkt_product.description_sale or "", col_w=100)
                    try:
                        S = 1.35  # widen factor
                        d = barcode_kitref_main._cellvalues[0][0]
                        orig_width = d.width
                        d.scale(S, 1.0)
                        d.translate(-(orig_width * (S - 1.0)) / 2.0, 0)  # recenter
                    except Exception:
                        pass
        
                    small_center_style = ParagraphStyle(
                        'SmallCenter',
                        fontName='Helvetica',
                        fontSize=7,
                        leading=8,
                        alignment=TA_CENTER
                    )
                    bags_rolls_para = Paragraph(
                        f"<font size=7>Bags: {total_bags}&nbsp;&nbsp;&nbsp;Rolls: {total_rolls}</font>",
                        small_center_style
                    )
            
                    barcode_kitref = Table(
                        [[barcode_kitref_main], [bags_rolls_para]],
                        style=TableStyle([
                            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                            ('LEFTPADDING', (0, 0), (-1, -1), 0),
                            ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                            ('TOPPADDING', (0, 0), (-1, -1), 0),
                            ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
                        ])
                    )

                    # --- Condition of Supply (Material Ref)
                    cos_para = Table([
                        [Paragraph("<b>Condition of Supply</b>", ParagraphStyle(
                            "BoldLabel", fontName="Helvetica-Bold", fontSize=8, alignment=TA_CENTER))],
                        [Paragraph(mkt_product.description_pickingout or "", ParagraphStyle(
                            "Normal", fontName="Helvetica", fontSize=8, alignment=TA_CENTER))]
                    ], style=TableStyle([
                        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                    ]))

                    # --- Line Number (barcode only + LINE x)
                    from reportlab.graphics.barcode import createBarcodeDrawing
                    line_number_val = mkt_product.product_tmpl_id.line_number or ""
                    line_barcode_drawing = createBarcodeDrawing(
                        'Code128', value=str(line_number_val), barHeight=20, humanReadable=False
                    )
                    line_label = Paragraph(
                        f"<b>LINE</b>&nbsp;{line_number_val}",
                        ParagraphStyle("LineNum", fontName="Helvetica", fontSize=8, alignment=TA_CENTER)
                    )
                    line_block = Table([[line_barcode_drawing], [line_label]], style=TableStyle([
                        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                    ]))
            
                    # --- Masterkit header row
                    kits_payload.append({
                        "batch": barcode_batch,
                        "kit_ref": barcode_kitref,
                        "part_no": mkt_product.vc_customer_part_no or "",
                        "material_ref": cos_para,
                        "supplier_batch": line_block,
                        "ambient_expiry": f"Min Kit Life&nbsp;&nbsp;&nbsp;{int(round(min_kit_life_hours / 24))}",
                    })
            
                    # --- Subkits and components
                    if subkit_lots:
                        for subkit in subkit_lots:
                            subkit_prod = subkit.product_id
                            subkit_batch = subkit.name or ""
                            subkit_sales_desc = subkit_prod.description_sale or ""
                            subkit_customer_part = subkit_prod.vc_customer_part_no or ""
                    
                            mo = self.env["mrp.production"].search([("lot_producing_id", "=", subkit.id)], limit=1)
                            if mo and mo.product_id:
                                subkit_prod = mo.product_id
                    
                            bags = subkit_prod.kit_bags or 0
                            rolls = subkit_prod.kit_rolls or 0
                    
                            _logger.warning(
                                f"[DEBUG] Subkit Lot: {subkit.name}, Product: {subkit_prod.display_name} ({subkit_prod.id}), "
                                f"Bags={bags}, Rolls={rolls}"
                            )
                    
                            from reportlab.platypus import Paragraph, Table, TableStyle
                            from reportlab.lib.styles import ParagraphStyle
                            from reportlab.lib.enums import TA_CENTER
                    
                            small_center_style = ParagraphStyle(
                                'SmallCenter',
                                fontName='Helvetica',
                                fontSize=7,
                                leading=8,
                                alignment=TA_CENTER
                            )
                    
                            # Description (non-bold)
                            sales_desc_para = Paragraph(
                                f"<font size=8>{subkit_sales_desc}</font>",
                                ParagraphStyle(
                                    'SalesDesc',
                                    fontName='Helvetica',
                                    fontSize=8,
                                    leading=9,
                                    alignment=TA_CENTER
                                )
                            )
                    
                            bags_rolls_para = Paragraph(
                                f"<font size=7>Bags: {bags}&nbsp;&nbsp;&nbsp;Rolls: {rolls}</font>",
                                small_center_style
                            )
                    
                            # Combine text + Bags/Rolls (NO barcode for subkits of masterkit)
                            kit_ref_cell = Table(
                                [[sales_desc_para], [bags_rolls_para]],
                                style=TableStyle([
                                    ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                                    ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                                    ('LEFTPADDING', (0, 0), (-1, -1), 0),
                                    ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                                    ('TOPPADDING', (0, 0), (-1, -1), 1),
                                    ('BOTTOMPADDING', (0, 0), (-1, -1), 1),
                                ])
                            )
                    
                            # Centered batch text, no barcode
                            batch_para = Paragraph(
                                f"<font size=8>{subkit_batch}</font>",
                                ParagraphStyle(
                                    'BatchText',
                                    fontName='Helvetica',
                                    fontSize=8,
                                    alignment=TA_CENTER
                                )
                            )
                    
                            # --- Add Subkit main row (centered, no material ref)
                            kits_payload.append({
                                "batch": batch_para,
                                "kit_ref": kit_ref_cell,
                                "part_no": subkit_customer_part,
                                "material_ref": "",
                                "supplier_batch": "",
                                "ambient_expiry": f"Min Kit Life&nbsp;&nbsp;&nbsp;{int(round(min_kit_life_hours / 24))}",
                            })
                    
                            # --- Subkit material/component rows
                            if subkit.vc_components:
                                base_dt = picking.vc_departure_time if picking.vc_check_bill_hold else picking.date_done
                                for comp in subkit.vc_components:
                                    mat_product = comp.component_lot_id.product_id
                                    mat_ref = mat_product.default_code or ""
                                    supplier_batch = comp.component_lot_id.name or ""
                    
                                    # Use Remaining Life (Hrs) instead of Actual Life (Hrs)
                                    remaining_life_hrs = float(getattr(subkit, "vc_current_remaining_life_hrs", 0.0))
                                    remaining_life_days = int(round(remaining_life_hrs / 24))
                                    
                                    if remaining_life_days < min_kit_life_days:
                                        kit_life_violations.append(
                                            f"Master Kit '{mkt_product.display_name}' / Subkit '{subkit.name}' "
                                            f"has material batch '{comp.component_lot_id.name}' with "
                                            f"remaining life {remaining_life_days} days, below Min Kit Life "
                                            f"{min_kit_life_days} days."
                                        )

                                    expiry_date = ""
                                    if base_dt and remaining_life_hrs:
                                        from datetime import timedelta
                                        expiry_dt = base_dt + timedelta(hours=remaining_life_hrs)
                                        expiry_date = fields.Datetime.context_timestamp(self, expiry_dt).strftime("%d/%m/%Y")
                                    
                                    ambient_expiry_str = f"{expiry_date}{'&nbsp;'*8}{int(round(remaining_life_hrs / 24))}"
                    
                                    kits_payload.append({
                                        "batch": "",
                                        "kit_ref": "",
                                        "part_no": "",
                                        "material_ref": mat_ref,
                                        "supplier_batch": supplier_batch,
                                        "ambient_expiry": ambient_expiry_str,
                                    })

                # ===========================================================
                # SUBKIT LOGIC
                # ===========================================================
                elif category_name.strip().upper() == "STRUCTURAL / KIT":
                    mkt_ref = product.description_sale or ""
                
                    # Bags and Rolls
                    kit_bags = getattr(product.product_tmpl_id, "kit_bags", 0)
                    kit_rolls = getattr(product.product_tmpl_id, "kit_rolls", 0)
                    if kit_bags or kit_rolls:
                        mkt_ref = f"{mkt_ref}<br/><font size=7>Bags: {kit_bags}&nbsp;&nbsp;&nbsp;Rolls: {kit_rolls}</font>"
                
                    # Part number
                    customer_part_no = product.vc_customer_part_no or ""
                    if "_" in customer_part_no:
                        parts = [p.strip() for p in customer_part_no.split("_") if p.strip()]
                        customer_part_no = "<br/>".join(parts)
                
                    min_kit_life_hours = float(getattr(product, "vc_delivery_hours", 0.0))
                    min_kit_life_days = int(round(min_kit_life_hours / 24))

                    base_dt = picking.vc_departure_time if picking.vc_check_bill_hold else picking.date_done
                    components = move_line.lot_id.vc_components
                
                    from reportlab.platypus import Table, TableStyle
                    from reportlab.lib import colors
                
                    barcode_batch = barcode_cell(lot_serial, col_w=100)

                    # Kit ref barcode (standalone subkit)
                    barcode_kitref = barcode_cell(product.description_sale or "", col_w=100)
                    try:
                        S = 1.35
                        d = barcode_kitref._cellvalues[0][0]
                        orig_width = d.width
                        d.scale(S, 1.0)
                        d.translate(-(orig_width * (S - 1.0)) / 2.0, 0)
                    except Exception:
                        pass

                    # Bags/Rolls line
                    small_center_style = ParagraphStyle(
                        'SmallCenter',
                        fontName='Helvetica',
                        fontSize=7,
                        leading=8,
                        alignment=TA_CENTER
                    )
                    bags_rolls_para = Paragraph(
                        f"<font size=7>Bags: {kit_bags}&nbsp;&nbsp;&nbsp;Rolls: {kit_rolls}</font>",
                        small_center_style
                    )

                    # Combine barcode + Bags/Rolls (no repeated text)
                    kit_ref_cell = Table(
                        [[barcode_kitref], [bags_rolls_para]],
                        style=TableStyle([
                            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                            ('LEFTPADDING', (0, 0), (-1, -1), 0),
                            ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                            ('TOPPADDING', (0, 0), (-1, -1), 0),
                            ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
                        ])
                    )

                
                    # Condition of Supply + Line No
                    cos_para = Table([
                        [Paragraph("<b>Condition of Supply</b>", ParagraphStyle(
                            "BoldLabel", fontName="Helvetica-Bold", fontSize=8, alignment=TA_CENTER))],
                        [Paragraph(product.description_pickingout or "", ParagraphStyle(
                            "Normal", fontName="Helvetica", fontSize=8, alignment=TA_CENTER))]
                    ], style=TableStyle([
                        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                    ]))

                    from reportlab.graphics.barcode import createBarcodeDrawing
                    line_number_val = product.product_tmpl_id.line_number or ""
                    line_barcode_drawing = createBarcodeDrawing(
                        'Code128', value=str(line_number_val), barHeight=20, humanReadable=False
                    )
                    line_label = Paragraph(
                        f"<b>LINE</b>&nbsp;{line_number_val}",
                        ParagraphStyle("LineNum", fontName="Helvetica", fontSize=8, alignment=TA_CENTER)
                    )
                    line_block = Table([[line_barcode_drawing], [line_label]], style=TableStyle([
                        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                    ]))
                
                    # Add the subkit main row
                    kits_payload.append({
                        "batch": barcode_batch,
                        "kit_ref": kit_ref_cell,
                        "part_no": customer_part_no,
                        "material_ref": cos_para,
                        "supplier_batch": line_block,
                        "ambient_expiry": f"Min Kit Life&nbsp;&nbsp;&nbsp;{int(round(min_kit_life_hours / 24))}",
                    })
                
                    # Component rows (only here we show material ref)
                    if components:
                        
                        subkit_remaining_life_hrs = float(getattr(move_line.lot_id, "vc_current_remaining_life_hrs", 0.0))
                        
                        for comp in components:
                            supplier_batch = comp.component_lot_id.name or ""
                            mat_product = comp.component_lot_id.product_id
                            mat_ref = mat_product.default_code or ""

                            remaining_life_days = int(round(subkit_remaining_life_hrs / 24))
                            if remaining_life_days < min_kit_life_days:
                                kit_life_violations.append(
                                    f"Kit '{product.display_name}' (Batch {lot_serial}) has material batch "
                                    f"'{comp.component_lot_id.name}' with remaining life {remaining_life_days} days, "
                                    f"below Min Kit Life {min_kit_life_days} days."
                                )                           

                            expiry_date = ""
                            if base_dt and subkit_remaining_life_hrs:
                                from datetime import timedelta
                                expiry_dt = base_dt + timedelta(hours=subkit_remaining_life_hrs)
                                expiry_date = fields.Datetime.context_timestamp(self, expiry_dt).strftime("%d/%m/%Y")
                            
                            ambient_expiry_str = f"{expiry_date}{'&nbsp;'*8}{int(round(subkit_remaining_life_hrs / 24))}"
                            r = f"{expiry_date}{'&nbsp;'*8}{int(subkit_remaining_life_hrs)}"

                
                            kits_payload.append({
                                "batch": "",
                                "kit_ref": "",
                                "part_no": "",
                                "material_ref": mat_ref,
                                "supplier_batch": supplier_batch,
                                "ambient_expiry": ambient_expiry_str,
                            })










                    
                    _logger.warning("")
            
                    # ----- masterkit (MKT) values
                    mkt_batch    = (move_line.lot_id.name or "")                                # MKT Batch
                    mkt_cust_ref = (move_line.product_id.vc_customer_part_no or "")             # MKT Customer Part Number (VCL Kit Ref)
                    mkt_desc     = (move_line.product_id.name or "")                            # MKT Description
                    mkt_ref      = (product.vc_cutting_programme or "")                         # MKT Reference (sales description)
                    mkt_cos      = (move_line.product_id.description_pickingout or "")          # MKT COS
                    mkt_line_no  = (move_line.product_id.product_tmpl_id.line_number or "")     # Line Number (from template)
    
                    tmpl = move_line.product_id.product_tmpl_id
                    mkt_bags          = tmpl.kit_bags or 0                        # Number of flat bags
                    mkt_rolls         = tmpl.kit_rolls or 0                       # Number of cores/rolls
            
                    _logger.warning(f"AC TEST: {mkt_batch=}")
                    _logger.warning(f"AC TEST: {mkt_cust_ref=}")
                    _logger.warning(f"AC TEST: {mkt_desc=}")
                    _logger.warning(f"AC TEST: {mkt_ref=}")
                    _logger.warning(f"AC TEST: {mkt_cos=}")
                    _logger.warning(f"AC TEST: {mkt_line_no=}")
    
                    _logger.warning(f"AC TEST: {mkt_bags=}")
                    _logger.warning(f"AC TEST: {mkt_rolls=}")
            
                    # ----- find MO and all subkits consumed
                    production = move_line.move_id.production_id or self.env['mrp.production'].search([
                        ('lot_producing_id', '=', move_line.lot_id.id)
                    ], limit=1)
            
                    rows2 = []    # per-subkit 2-col rows
                    rows5 = []    # per-subkit 5-col logical rows
            
                    if production:
                        subkit_lots = production.move_raw_ids.mapped('move_line_ids.lot_id')
                        subkit_lots = self.env['stock.lot'].browse(set(subkit_lots.ids))  # dedupe
            
                        for subkit in subkit_lots:  # LOOP OVER SUBKIT
                            _logger.warning("")
            
                            kit_ref    = (subkit.product_id.default_code or "")             # SUBKIT Reference
                            kit_desc   = (subkit.product_id.name or "")                     # SUBKIT Description                        
                            kit_batch  = (subkit.name or "")                                # SUBKIT Serial
                            kit_amb_exp = subkit.vc_current_remaining_life_hrs or 0.0       # SUBKIT Ambient Expiry (hours remaining)
                            kit_frz_exp_dt = subkit.expiration_date                         # SUBKIT -18 Expiration Date (datetime)
                            kit_frz_exp = _fmt_date(kit_frz_exp_dt)
    
    
                            # <<< NEW: compute this subkit's Working Life (hrs)
                            # --- Compute this subkit's Working Life (hrs) using Remaining Life (Hrs)
                            sk_default_work_life = float(subkit.product_id.product_tmpl_id.default_work_life or 0.0)
                            sk_start_life        = float(getattr(subkit, 'vc_default_start_life_hrs', 0.0) or 0.0)
                            sk_remaining_life    = float(getattr(subkit, 'vc_current_remaining_life_hrs', 0.0) or 0.0)
                            
                            # Working Life = total start life - remaining life consumed
                            sk_working_life = sk_default_work_life - (sk_start_life - sk_remaining_life)
                            all_working_life_hours.append(sk_working_life)

            
                            _logger.warning(f"AC TEST: {kit_ref=}")
                            _logger.warning(f"AC TEST: {kit_desc=}")
                            _logger.warning(f"AC TEST: {kit_batch=}")
                            _logger.warning(f"AC TEST: {kit_amb_exp=}")
                            _logger.warning(f"AC TEST: {kit_frz_exp=}")
            
                            # collect for header-right mins
                            if kit_frz_exp_dt:
                                all_subkit_frz_dates.append(kit_frz_exp_dt)
                            try:
                                all_tack_life_hours.append(float(kit_amb_exp))
                            except Exception:
                                pass
            
                            # ---- 2-col row (kit batch + "kit_ref\nkit_desc")
                            rows2.append([
                                str(kit_batch),
                                f"{kit_ref}\n{kit_desc}".strip()
                            ])
            
                            # ---- materials (rows5)
                            left_vals = []   # "Material ref.\n-18 Expiry"
                            right_vals = []  # "Material C of C\nMaterial Batch"
            
                            for component in subkit.vc_components:  # LOOP OVER MATERIAL
                                _logger.warning("")
                                lot = component.component_lot_id
                                mat_ref   = (lot.product_id.default_code or "")           # Material Reference
                                mat_batch = (lot.name or "")                              # Material Batch
                                mat_c_of_c = (lot.x_cert_of_conformity_ref or "")         # Material CoC
            
                                # CHANGED: each component shows its own expiry from the component line, fallback to lot
                                mat_exp_dt = component.expiration_date or lot.expiration_date
                                mat_exp    = _fmt_date(mat_exp_dt)                         # Material Expiry (-18)
            
                                _logger.warning(f"AC TEST: {mat_ref=}")
                                _logger.warning(f"AC TEST: {mat_batch=}")
                                _logger.warning(f"AC TEST: {mat_c_of_c=}")
                                _logger.warning(f"AC TEST: {mat_exp=}")
            
                                left_vals.append(f"{mat_ref}\n{mat_exp}".strip())
                                right_vals.append(f"{mat_c_of_c}\n{mat_batch}".strip())
            
                            # For each subkit we add a single logical 5-col row; cols 2 & 4 are labels (filled by the table builder)
                            # If multiple materials, pass lists so they stack vertically; if one, pass the single strings.
                            if len(left_vals) > 1 or len(right_vals) > 1:
                                rows5.append(["", "", left_vals, "", right_vals])
                            else:
                                rows5.append([
                                    "", "",
                                    (left_vals[0] if left_vals else ""),
                                    "",
                                    (right_vals[0] if right_vals else "")
                                ])

                    # ----- one masterkit entry in the 8-col header row area
                    kits_payload.append({
                        'data8': [
                            ('BAR', str(mkt_batch or "")),                          # Batch
                            ('BAR', str(mkt_cust_ref or "")),                       # VCL Kit Ref (per your example)
                            f"{mkt_ref}\n{mkt_desc}".strip(),                       # Kit Ref + Description
                            str(mkt_cos or ""),                                     # Condition of Supply
                            ('BAR', "1"),                                           # QTY (hardcoded 1)
                            mkt_rolls,                                              # Rolls (pending at MKT level)
                            mkt_bags,                                               # Bags  (pending at MKT level)
                            ('BAR', str(mkt_line_no or "")),                        # Line no.
                        ],
                        'rows2': rows2,
                        'rows5': rows5,
                    })
        
            # ----- header-right computed mins across ALL subkits in this picking
            min_frz = ""
            if all_subkit_frz_dates:
                min_frz = _fmt_date(min(all_subkit_frz_dates))
            min_tack = ""
            if all_tack_life_hours:
                # Your comment said "min of kit_frz_exp list" for Tack Life (hrs),
                # but kit_amb_exp (vc_remaining_life_hrs) is already hours – we’ll take its min.
                min_tack = str(int(min(all_tack_life_hours))) if all_tack_life_hours else ""
                
            # <<< NEW: compute min Working Life (hrs) across subkits
            min_working_life = ""
            if all_working_life_hours:
                min_working_life = str(int(min(all_working_life_hours)))

            # Attach extracted product data
            data_products = products_data
        
            # --- Dynamically get delivery address from partner
            partner = picking.partner_id
            
            # Build address lines (skipping blanks)
            deliver_to_addr = [
                partner.street or "",
                partner.street2 or "",
                f"{partner.city or ''}, {partner.state_id.name or ''}".strip(", "),
                partner.zip or "",
                partner.country_id.name or ""
            ]
            # Filter out empty values
            deliver_to_addr = [line for line in deliver_to_addr if line]
            
            data = {
                'deliver_to_name': partner.name or "",
                'deliver_to_addr': deliver_to_addr,
                'order_no': order_no,
                'coc_no': order_c_of_c,
                'right_values': {
                    "Date": order_dep_date,
                    "Temp Log ID": order_temp_log_id,
                    "Tack Life (hrs)": min_tack,
                    "Working Life (hrs)": min_working_life,
                    "-18 Expiry": min_frz,
                },
                'products': data_products,
                'table': {
                    'headers8': ["Batch", "Kit Ref.", "VCL Kit Ref.", "Condition of Supply", "QTY", "Rolls", "Bags", "Line no."],
                    'kits': kits_payload,
                    'rows2_align': ['CENTER', 'LEFT'],
                    'rows5_align': ['CENTER'] * len(ROW5_WIDTHS),
                },
                'logo_path': get_module_resource('velocity_composite', 'static/description', 'icon.png'),
            }


        #if kit_life_violations:
        #    raise UserError(
        #        "Cannot generate SAF Delivery PDF due to Min Kit Life violations:\n\n"
        #        + "\n".join(f"- {msg}" for msg in kit_life_violations)
        #    )
        if kit_life_violations and not self.user_has_groups('velocity_composite.group_kit_passport_user'):
            raise UserError(
                "Min Kit Life validation failed.\n\n"
                "Only Kit Passport Managers are allowed to print with expired materials:\n\n"
                + "\n".join(f"- {msg}" for msg in kit_life_violations)
            )

        
        # ── Render to memory + attach
        buffer = BytesIO()
        draw_header._data = data
    
        doc = SimpleDocTemplate(buffer, pagesize=landscape(A4),
                                leftMargin=ML, rightMargin=MR,
                                topMargin=BODY_TOP_MARGIN, bottomMargin=36)
    
        t = data.get('table', {})
        headers8   = t.get('headers8', [])
        kits       = t.get('kits')
        if not kits:
            kits = [{
                'data8': t.get('data8', []),
                'rows2': t.get('rows2', []),
                'rows5': t.get('rows5', []),
            }]
        rows2_align= t.get('rows2_align', ['CENTER']*len(ROW2_WIDTHS))
        rows5_align= t.get('rows5_align', ['CENTER']*len(ROW5_WIDTHS))
    
        story = [
            make_body_table_kits(doc.width, kits),
            Spacer(1,10),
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
