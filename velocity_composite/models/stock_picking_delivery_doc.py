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
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth


class StockPickingSAFDeliveryDocs(models.AbstractModel):
    _inherit = 'stock.picking'

    def action_generate_delivery_pdf(self):
        """Build the CofC/Delivery Note PDF, supporting multiple masterkits (each with its own data8/rows2/rows5),
        attach it to the record, and return a download URL. Visual layout unchanged."""
        import logging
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

        missing = []
        if not self.vc_departure_time:
            missing.append("Departure Time")
        if not self.temp_log_id:
            missing.append("Temp Log ID")
        
        if missing:
            raise UserError(
                "The following required fields are missing:\n• " + "\n• ".join(missing)
            )
        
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
    
        def _spans(widths, max_cols, ridx):
            tot = float(sum(widths)) or 1.0
            cuts = [0]; acc=0.0
            for w in widths[:-1]:
                acc += w; cuts.append(int(round(acc/tot*max_cols)))
            cuts.append(max_cols)
            for i in range(1,len(cuts)):
                if cuts[i] <= cuts[i-1]: cuts[i] = cuts[i-1]+1
            return [('SPAN',(cuts[i],ridx),(cuts[i+1]-1,ridx)) for i in range(len(widths))], cuts
    
        def _min_token_width(s, size):
            s = "" if s is None else str(s)
            toks = re.split(r'\s+', s.replace("\n"," ").strip()) or [""]
            return max(pdfmetrics.stringWidth(t, 'Helvetica', size) for t in toks)
    
        def barcode_cell(value: str, col_w: float):
            d = createBarcodeDrawing('Code128', value=value, barHeight=BAR_H, humanReadable=False)
            max_w = max(1.0, col_w * 0.95)
            if d.width > max_w:
                s = max_w / d.width
                d.scale(s, s); d.width *= s; d.height *= s
            d.hAlign = 'CENTER'
            return Table([[d],[Paragraph(x(value), SMALL_C)]],
                         style=TableStyle([('ALIGN',(0,0),(-1,-1),'CENTER'),
                                           ('VALIGN',(0,0),(-1,-1),'MIDDLE'),
                                           ('LEFTPADDING',(0,0),(-1,-1),0),
                                           ('RIGHTPADDING',(0,0),(-1,-1),0),
                                           ('TOPPADDING',(0,0),(-1,-1),0),
                                           ('BOTTOMPADDING',(0,0),(-1,-1),0)]))
    
        # --- width calc across ALL masterkits (so every data8 fits)
        def _main8_col_widths_multi(doc_w, headers8, data8_rows):
            target = [doc_w * (r / float(sum(HEADER_WIDTHS) or 1.0)) for r in HEADER_WIDTHS]
            # measure header + every data8 row, take maxima
            mins = [ _min_token_width(headers8[j] if j < len(headers8) else "", TABLE_HEADER_PT) + 2*TABLE_CELL_PAD
                     for j in range(8) ]
            for data8 in data8_rows or [[]]:
                for j in range(8):
                    cell = data8[j] if j < len(data8) else ""
                    dw = (max(BARCODE_MIN_W, _min_token_width(cell[1], TABLE_BODY_PT))
                          if isinstance(cell, tuple) and cell and cell[0]=='BAR'
                          else _min_token_width(cell, TABLE_BODY_PT))
                    mins[j] = max(mins[j], dw + 2*TABLE_CELL_PAD)
            out = [max(t, m) for t, m in zip(target, mins)]
            s = doc_w / sum(out)
            return [w*s for w in out]
    
        # ── Header / Footer
        def draw_header(cnv, doc):
            d = draw_header._data
            logo = (d.get('logo_path') or get_module_resource('velocity_composite', 'static/description', 'icon.png'))
    
            W,H = doc.pagesize; usable = W-ML-MR
            cw = _col_widths(COL_PCT_5, usable, GUTTER); cx = _col_lefts(cw, ML, GUTTER)
    
            span_w = (cw[0]+GUTTER+cw[1]+GUTTER+cw[2]) - 2*PAD
            tsize = _fit_size(cnv, TITLE, "Helvetica-Bold", TITLE_PT, span_w, 18)
            asc_t, des_t = _fm("Helvetica-Bold", tsize); title_h = asc_t - des_t
            asz = _fit_size(cnv, max(COMPANY_ADDR, key=len), "Helvetica", ADDR_PT, cw[4]-2*PAD, 8)
            asc_a, des_a = _fm("Helvetica", asz); addr_h = (asc_a-des_a) + (len(COMPANY_ADDR)-1)*13
    
            row1_h = max(LOGO_SQ, title_h, addr_h) + 4
            row1_top = H - TOP; row1_mid = row1_top - row1_h/2.0; row1_bottom = row1_top - row1_h
    
            cnv.setFont("Helvetica-Bold", tsize); cnv.drawString(ML, row1_mid - (asc_t+des_t)/2.0, TITLE)
            cnv.setFont("Helvetica", asz); right_edge = cx[4]+cw[4]-PAD; y = row1_mid + addr_h/2.0 - asc_a
            for line in COMPANY_ADDR: cnv.drawRightString(right_edge, y, line); y -= 13
            _logo(cnv, logo, cx[3], cw[3], row1_mid+2, LOGO_SQ)
    
            # second header band
            top2 = row1_bottom - ROW1_TO_ROW2_GAP
            row2_1_top = top2 - PAD + 2
            row2_2_top = row2_1_top - (BAR_H + 9 + ROW_GAP)
            airbus_y   = row2_2_top - BAR_H - 9 - AIRBUS_GAP
    
            right_center = (row2_1_top + airbus_y)/2.0
            lines = [d.get('deliver_to_name',"").strip()] + list(d.get('deliver_to_addr', []))
            addr_h2 = 9 + LEFT_ADDR_SP*max(0,len(lines)-1)
            deliver_y = right_center + addr_h2/2.0; left_bottom_y = deliver_y - addr_h2
    
            cnv.setFont("Helvetica-Bold", 11); cnv.drawString(ML+PAD, deliver_y, "Deliver to:")
            cnv.setFont("Helvetica", 11);     cnv.drawString(ML+PAD+NAME_OFFSET, deliver_y, lines[0] if lines else "")
            cnv.setFont("Helvetica", 10); yy = deliver_y - 9
            for s in lines[1:]: yy -= LEFT_ADDR_SP; cnv.drawString(ML+PAD, yy, s)
    
            _barcode_row(cnv, "Order No.", d.get('order_no', ""), cx[1], cx[2], cw[2], row2_1_top)
            _barcode_row(cnv, "C of C",    d.get('coc_no',   ""), cx[1], cx[2], cw[2], row2_2_top)
    
            cnv.setFont("Helvetica-Bold", 10); cnv.drawString(cx[1], airbus_y, "Airbus Approval no.")
            cnv.setFont("Helvetica", 10);      cnv.drawCentredString(cx[2]+cw[2]/2.0, airbus_y, d.get('airbus_approval',""))
    
            # right ladder
            first_y = row2_1_top - BAR_H/2.0 - 2.5; col3_right = cx[3] + cw[3]
            labels = ["Date","Temp Log ID","Tack Life (hrs)","Working Life (hrs)","-18 Expiry"]
            vals = d.get('right_values', {})
            for i,lab in enumerate(labels):
                yi = first_y - i*RIGHT_LINE_SPACING
                cnv.setFont("Helvetica-Bold", 11); cnv.drawRightString(col3_right, yi, lab)
                cnv.setFont("Helvetica-Bold" if lab == labels[-1] else "Helvetica", 11)
                cnv.drawString(cx[4], yi, vals.get(lab,""))
    
            # box
            border_x = ML; border_w = (cx[2] + cw[2] + PAD) - border_x
            border_top = max(row2_1_top, deliver_y) + PAD
            border_bottom = min(airbus_y, left_bottom_y) - PAD
            cnv.saveState(); cnv.setLineWidth(BORDER_THICKNESS)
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
        def _pick_style(align, bold=False):
            a = (align or 'CENTER').upper()
            return {
                'LEFT':  (BODY_LB if bold else BODY_L),
                'RIGHT': (BODY_RB if bold else BODY_R),
            }.get(a, BODY_CB if bold else BODY_C)
        
        def _gap_heights(n, gap=8):
            """Return rowHeights for a table that interleaves a fixed-height blank row
            between n content rows: [None, gap, None, gap, ..., None]."""
            if n <= 1:
                return None
            out = []
            for i in range(2*n - 1):
                out.append(gap if i % 2 else None)
            return out
        
        # vertical repetition with a blank line between groups
        def _multi_labels(n, label_text, st, gap=8):
            # Build rows: label, (blank), label, (blank), ..., label
            n = max(1, n)
            rows = []
            for i in range(n):
                rows.append([_p(label_text, st)])
                if i < n - 1:
                    rows.append([_p("", st)])  # blank row
            return Table(
                rows,
                rowHeights=_gap_heights(n, gap),
                style=TableStyle([
                    ('ALIGN',(0,0),(-1,-1),'CENTER'),
                    ('VALIGN',(0,0),(-1,-1),'MIDDLE'),
                    ('LEFTPADDING',(0,0),(-1,-1),0),
                    ('RIGHTPADDING',(0,0),(-1,-1),0),
                    ('TOPPADDING',(0,0),(-1,-1),0),
                    ('BOTTOMPADDING',(0,0),(-1,-1),0),
                ])
            )
        
        def _multi_values(values, st, gap=8):
            # Build rows: value1, (blank), value2, (blank), ..., valueN
            vals = list(values) if isinstance(values, (list, tuple)) else [values]
            rows = []
            for i, v in enumerate(vals):
                rows.append([_p(v, st)])
                if i < len(vals) - 1:
                    rows.append([_p("", st)])  # blank row
            return Table(
                rows,
                rowHeights=_gap_heights(len(vals), gap),
                style=TableStyle([
                    ('ALIGN',(0,0),(-1,-1),'CENTER'),
                    ('VALIGN',(0,0),(-1,-1),'MIDDLE'),
                    ('LEFTPADDING',(0,0),(-1,-1),0),
                    ('RIGHTPADDING',(0,0),(-1,-1),0),
                    ('TOPPADDING',(0,0),(-1,-1),0),
                    ('BOTTOMPADDING',(0,0),(-1,-1),0),
                ])
            )
            
        # ── Main table with multiple masterkits
        def make_body_table_kits(doc_w, headers8, kits, rows2_align, rows5_align, header_bg=colors.lightgrey):
            max_cols = 8
            # collect all masterkit data8 rows for width calc
            all_data8 = [k.get('data8', []) for k in kits]
            cw8 = _main8_col_widths_multi(doc_w, headers8, all_data8)
    
            data = [(headers8 + [""]*8)[:8]]  # header row
            spans = []; r = 0  # r will track current row index (0-based in the table)
    
            r += 1  # after header
    
            for kit in kits:
                # masterkit data8 row (always same behaviour)
                row = []
                for j in range(8):
                    cell = (kit.get('data8', []) or [])
                    cell = cell[j] if j < len(cell) else ""
                    row.append(barcode_cell(cell[1], cw8[j]) if isinstance(cell, tuple) and cell and cell[0]=='BAR'
                               else _p(cell, BODY_C))
                data.append(row); r += 1
    
                # then this kit's sub-rows: rows2 & rows5 alternating
                k_rows2 = kit.get('rows2', []) or []
                k_rows5 = kit.get('rows5', []) or []
                n = max(len(k_rows2), len(k_rows5))
    
                for i in range(n):
                    if i < len(k_rows2):
                        row = [""]*max_cols; data.append(row)
                        s,cuts = _spans(ROW2_WIDTHS, max_cols, r); spans += s
                        starts = cuts[:-1]
                        for j, v in enumerate(k_rows2[i][:len(ROW2_WIDTHS)]):
                            row[starts[j]] = _p(v, _pick_style(rows2_align[j] if j < len(rows2_align) else 'CENTER'))
                        r += 1
                    if i < len(k_rows5):
                        row = [""]*max_cols; data.append(row)
                        s,cuts = _spans(ROW5_WIDTHS, max_cols, r); spans += s
                        starts = cuts[:-1]
    
                        # --- values for this 5-col logical row
                        vals = k_rows5[i]
                        # col 0 (freeform from data)
                        v0 = vals[0] if len(vals) > 0 else ""
                        row[starts[0]] = _p(v0, _pick_style(rows5_align[0] if 0 < len(rows5_align) else 'CENTER'))
    
                        # col 1 (LABEL) + col 2 (VALUE)  → support multi-values in col 2 (vertical)
                        label_12 = "Material ref.\n-18 Expiry"
                        v2 = vals[2] if len(vals) > 2 else ""
                        if isinstance(v2, (list,tuple)):
                            row[starts[1]] = _multi_labels(len(v2), label_12, _pick_style(rows5_align[1] if 1 < len(rows5_align) else 'CENTER', bold=True))
                            row[starts[2]] = _multi_values(v2, _pick_style(rows5_align[2] if 2 < len(rows5_align) else 'CENTER'))
                        else:
                            row[starts[1]] = _p(label_12, _pick_style(rows5_align[1] if 1 < len(rows5_align) else 'CENTER', bold=True))
                            row[starts[2]] = _p(v2, _pick_style(rows5_align[2] if 2 < len(rows5_align) else 'CENTER'))
    
                        # col 3 (LABEL) + col 4 (VALUE)  → support multi-values in col 4 (vertical)
                        label_34 = "Material C of C\nMaterial Batch"
                        v4 = vals[4] if len(vals) > 4 else ""
                        if isinstance(v4, (list,tuple)):
                            row[starts[3]] = _multi_labels(len(v4), label_34, _pick_style(rows5_align[3] if 3 < len(rows5_align) else 'CENTER', bold=True))
                            row[starts[4]] = _multi_values(v4, _pick_style(rows5_align[4] if 4 < len(rows5_align) else 'CENTER'))
                        else:
                            row[starts[3]] = _p(label_34, _pick_style(rows5_align[3] if 3 < len(rows5_align) else 'CENTER', bold=True))
                            row[starts[4]] = _p(v4, _pick_style(rows5_align[4] if 4 < len(rows5_align) else 'CENTER'))
    
                        r += 1
    
            t = Table(data, colWidths=cw8)
            t.setStyle(TableStyle([
                ('LINEABOVE',(0,0),(-1,0),0.5,colors.black),
                ('LINEBELOW',(0,0),(-1,-1),0.5,colors.black),
                ('BACKGROUND',(0,0),(-1,0),header_bg),
                ('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),
                ('FONTSIZE',(0,0),(-1,0),TABLE_HEADER_PT),
                ('ALIGN',(0,0),(-1,0),'CENTER'),
                ('ALIGN',(0,1),(-1,-1),'CENTER'),
                ('VALIGN',(0,0),(-1,-1),'MIDDLE'),
                ('LEFTPADDING',(0,0),(-1,-1),TABLE_CELL_PAD),
                ('RIGHTPADDING',(0,0),(-1,-1),TABLE_CELL_PAD),
                ('TOPPADDING',(0,0),(-1,-1),TABLE_CELL_PAD),
                ('BOTTOMPADDING',(0,0),(-1,-1),TABLE_CELL_PAD),
            ] + spans))
            return t
    
        def make_signoff_row(doc_w, ratios=END_ROW_RATIOS):
            w1,w2,w3 = ratios; col_w=[doc_w*w1, doc_w*w2, doc_w*w3]
            cert = (
                "We certify that the whole consignment listed above has been inspected, tested and unless "
                "otherwise stated, conforms to the appropriate agreed specifications of the contract order "
                "and any associated supply level agreement. It should be noted that Ambient Expiry Hours is "
                "the difference between the Ambient Expiry Date and the Delivery Note Date.\n\n"
                "Velocity Composites is a AS 9100 Revision D & BS EN ISO 9001:2015 registered company, "
                "certificate number 25820,"
            )
            para = _p(cert, BODY_P)
            sig = Table([["Signed", "", "   Received by", ""]], colWidths=list(SIG_COLS),
                        style=TableStyle([
                            ('LINEBELOW',(1,0),(1,0),SIG_LINE_THICK,colors.black),
                            ('LINEBELOW',(3,0),(3,0),SIG_LINE_THICK,colors.black),
                            ('LEFTPADDING',(1,0),(1,0),4), ('RIGHTPADDING',(1,0),(1,0),4),
                            ('LEFTPADDING',(3,0),(3,0),4), ('RIGHTPADDING',(3,0),(3,0),4),
                            ('TOPPADDING',(0,0),(-1,-1),6), ('BOTTOMPADDING',(0,0),(-1,-1),2),
                            ('LEFTPADDING',(0,0),(0,0),0),  ('LEFTPADDING',(2,0),(2,0),0),
                        ]))
            left = Table([[para],[sig]], style=TableStyle([
                ('LEFTPADDING',(0,0),(-1,-1),6), ('RIGHTPADDING',(0,0),(-1,-1),6),
                ('TOPPADDING',(0,0),(-1,-1),6),  ('BOTTOMPADDING',(0,0),(-1,-1),6),
                ('VALIGN',(0,0),(-1,-1),'TOP'),
            ]))
            ib = Paragraph("Inspected<br/>By", ParagraphStyle('ib', alignment=TA_CENTER, fontName='Helvetica', fontSize=9, leading=11))
            stamp = Table([[""]], colWidths=[40], rowHeights=[40], style=TableStyle([('BOX',(0,0),(0,0),0.5,colors.black)]))
            right = Table([[ib],[stamp]], style=TableStyle([
                ('ALIGN',(0,0),(-1,-1),'CENTER'), ('VALIGN',(0,0),(-1,-1),'MIDDLE'),
                ('LEFTPADDING',(0,0),(-1,-1),6), ('RIGHTPADDING',(0,0),(-1,-1),6),
                ('TOPPADDING',(0,0),(-1,-1),6),  ('BOTTOMPADDING',(0,0),(-1,-1),6),
            ]))
            return Table([[left, "", right]], colWidths=col_w, style=TableStyle([
                ('BOX',(0,0),(0,0),0.5,colors.black), ('BOX',(2,0),(2,0),0.5,colors.black),
                ('VALIGN',(0,0),(-1,-1),'TOP'),
                ('LEFTPADDING',(0,0),(-1,-1),0), ('RIGHTPADDING',(0,0),(-1,-1),0),
                ('TOPPADDING',(0,0),(-1,-1),0),  ('BOTTOMPADDING',(0,0),(-1,-1),0),
            ]))
    
        # ── DATA (supports multiple masterkits via table['kits'])
        def _fmt_date(dt):
            if not dt:
                return ""
            # render with local tz
            return fields.Datetime.context_timestamp(self, dt).strftime('%d/%m/%Y')
        
        for picking in self:  # LOOP OVER ORDER
            _logger.warning("")
        
            # ----- order / header values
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
            all_working_life_hours = []     # <<< NEW: collect subkit working life values
            tack_life_violations = []
        
            for move_line in picking.move_line_ids:  # LOOP OVER MKT
                _logger.warning("")
        
                # ----- masterkit (MKT) values
                mkt_batch    = (move_line.lot_id.name or "")                                # MKT Batch
                mkt_cust_ref = (move_line.product_id.vc_customer_part_no or "")             # MKT Customer Part Number (VCL Kit Ref)
                mkt_desc     = (move_line.product_id.name or "")                            # MKT Description
                mkt_ref      = (move_line.product_id.vc_cutting_programme or "")            # MKT Reference (internal kit ref)
                mkt_cos      = (move_line.product_id.description_pickingout or "")          # MKT COS
                mkt_line_no  = (move_line.product_id.product_tmpl_id.line_number or "")     # Line Number (from template)

                tmpl = move_line.product_id.product_tmpl_id
                mkt_bags = tmpl.kit_bags if tmpl.kit_bags is not None else 0
                mkt_rolls = tmpl.kit_rolls if tmpl.kit_rolls is not None else 0
                
                delivery_hours = float(getattr(move_line.product_id, "vc_delivery_hours", 0.0))
        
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
                        sk_default_work_life = float(subkit.product_id.product_tmpl_id.default_work_life or 0.0)
                        sk_actual_life       = float(getattr(subkit, 'vc_actual_life_hrs', 0.0) or 0.0)
                        sk_current_remaining = float(getattr(subkit, 'vc_current_remaining_life_hrs', 0.0) or 0.0)
                        sk_working_life = sk_default_work_life - (sk_actual_life - sk_current_remaining)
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
    
                        if kit_amb_exp and delivery_hours and float(kit_amb_exp) < delivery_hours:
                            tack_life_violations.append(
                                f"Kit '{move_line.product_id.display_name}' "
                                f"has Tack Life {int(kit_amb_exp)} hrs, below required Delivery Hours "
                                f"{int(delivery_hours)} hrs."
                            )
                        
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
                        str(mkt_rolls),                                         # Rolls (pending at MKT level)
                        str(mkt_bags),                                          # Bags  (pending at MKT level)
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
        
            data = {
                'deliver_to_name': "WTK",  # hardcoded
                'deliver_to_addr': ["GKN Aerospace", "Govier Way", "Western Approach", "Bristol", "BS35 4GG"],  # hardcoded
                'order_no': order_no,
                'coc_no': order_c_of_c,
                'airbus_approval': "308636",  # hardcoded
                'right_values': {
                    "Date": order_dep_date,
                    "Temp Log ID": order_temp_log_id,  # order_temp_log_id
                    "Tack Life (hrs)": min_tack,       # min of subkit vc_remaining_life_hrs
                    "Working Life (hrs)": min_working_life,  # <<< NEW
                    "-18 Expiry": min_frz,             # min -18 expiry across subkits
                },
                'table': {
                    'headers8': ["Batch", "Kit Ref.", "VCL Kit Ref.", "Condition of Supply", "QTY", "Rolls", "Bags", "Line no."],
                    'kits': kits_payload,
                    'rows2_align': ['CENTER', 'LEFT'],
                    'rows5_align': ['CENTER'] * len(ROW5_WIDTHS),
                },
                'logo_path': get_module_resource('velocity_composite', 'static/description', 'icon.png'),
            }
            
        if tack_life_violations and not self.env.user.has_group('velocity_composite.group_kit_passport_user'):
            raise UserError(
                "Cannot generate Delivery PDF due to Tack Life validation failure:\n\n"
                + "\n".join(f"- {msg}" for msg in tack_life_violations)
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
            make_body_table_kits(doc.width, headers8, kits, rows2_align, rows5_align),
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
