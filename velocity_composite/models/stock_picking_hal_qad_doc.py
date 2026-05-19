from odoo import models, fields, api, _
from odoo.exceptions import ValidationError, UserError
import csv
import io
import base64
from datetime import datetime

class StockBatchPicking(models.Model):
    _inherit = 'stock.picking'


    def action_generate_qad839_pdf(self):
        import logging
        from reportlab.pdfgen import canvas
        from reportlab.lib.pagesizes import A4
        from reportlab.graphics.barcode import code128
        from reportlab.lib.pagesizes import landscape
        from reportlab.lib.colors import red, black, lightgrey, darkgrey
        from io import BytesIO
        import base64
        from datetime import datetime, timedelta
    
        _logger = logging.getLogger(__name__)
        _logger.info(">>>>>> action_generate_qad839_pdf CALLED for record(s): %s", self.ids)
    
        buffer = BytesIO()
        c = canvas.Canvas(buffer, pagesize=A4)
        width, height = A4
        left_margin = 47.635
        right_margin = 47.635

        qad_issue = "Issue 29"
        
        # per-serial page counter
        def draw_footer(serial_page, job_ref=""):
            footer_y = 30
            footer_font_main = "Helvetica-Bold"
            footer_font_secondary = "Helvetica"
            footer_size_main = 7
            footer_size_secondary = 6

            c.setFont(footer_font_main, footer_size_main)
            c.setFont(footer_font_main, footer_size_main)
            c.drawString(left_margin, footer_y + 8, f"{job_ref}")  # job on its own line above
            c.drawString(left_margin, footer_y, f"QAD 839 - Page {serial_page}")
            c.drawCentredString(width / 2, footer_y, "HISTORICAL RECORD - DO NOT DESTROY (this form replaces QAD426)")
            text_width = c.stringWidth(qad_issue, footer_font_main, footer_size_main)
            c.drawString(width - right_margin - text_width, footer_y, qad_issue)

            c.setFont(footer_font_secondary, footer_size_secondary)
            c.drawCentredString(width / 2, footer_y - 9, "Aeronova Group confidential information. Limited use on a need-to-know basis. All rights reserved.")

        # Lifeless materials must not influence expiry/ambient calculations
        def is_lifeless_material(material_code: str) -> bool:
            return (material_code or "").strip().upper() == "TWH10BS3"


        for picking in self:
            for move_line in picking.move_line_ids:
                serial_page = 1  # Reset per serial
                if not move_line.lot_id:
                    continue
                    
                c.setPageSize(A4)
                width, height = A4
                lot = move_line.lot_id
                job = lot.name or 'N/A'
                hal_route_card_ref = job  # use master lot serial for HAL Route Card Ref
                kit_stage = move_line.product_id.vc_kit_stage or 'N/A'
                program_variant = move_line.product_id.name or 'N/A'
                hal_master_kit_no = move_line.product_id.description_sale or 'N/A'
                supplier_master_kit_no = move_line.product_id.default_code or 'N/A'
                ahl_reference = move_line.product_id.description_pickingout or 'N/A'
    
                # --- NEW: build MSUM + expiry data from Lot → Components UI route (master lot → subkits → materials) ---
                
                # Inspector stamp stays as-is (uses picking.write_uid)
                inspector_stamp = picking.write_uid.vc_inspector_stamp or picking.write_uid.name or 'N/A'
                
                shortest_ambient_hours = 'N/A'
                earliest_expiration_date = 'N/A'
                
                # These will drive main-page calculations (consistent dataset)
                material_remaining_hours = []     # float hours remaining (ambient life)
                material_expiration_dates = []    # datetime/date expiration dates for -18
                
                # MSUM dataset (same keys you later render on the landscape page)
                msum_data = {
                    "Subkit Job": [],
                    "Subkit Kit Ref.": [],
                    "Material Ref.": [],
                    "Material Spec.": [],
                    "Material Batch": [],
                    "Material C. of C.": [],
                    "-18 Expiry Kit": [],         # now: expiry of the MATERIAL lot (freezer shelf expiry)
                    "Ambient Expiry": [],         # now: departure + MATERIAL remaining hours
                    "D/N": [],
                    "GE Master Kit No.": [],
                    "remaining_life_hrs_kit": []  # now: MATERIAL remaining hours (used for red colouring logic)
                }
                
                master_lot = move_line.lot_id  # the serial/lot on the OUT
                
                # First level: Master lot → Subkits (Components tab on master lot)
                for subkit_line in master_lot.vc_components:
                    subkit_lot = subkit_line.component_lot_id
                    if not subkit_lot:
                        continue
                
                    subkit_job = subkit_lot.name or ''
                    subkit_kit_ref = subkit_lot.product_id.default_code or ''
                    subkit_desc = subkit_lot.product_id.description_sale or ''
                
                    # 1) subkit remaining life (what we are aligning to)
                    subkit_remaining_hrs = subkit_line.remaining_life
                    if subkit_remaining_hrs is None:
                        subkit_remaining_hrs = 0.0
                    subkit_remaining_hrs = float(subkit_remaining_hrs)
                
                    # 2) compute min material remaining life for THIS subkit (exclude lifeless + missing)
                    material_candidates = []
                    for ml in subkit_lot.vc_components:
                        mat_lot = ml.component_lot_id
                        if not mat_lot:
                            continue
                        mat_code = (mat_lot.product_id.default_code or "")
                        if is_lifeless_material(mat_code):
                            continue
                        ml_rem = ml.remaining_life
                        if ml_rem is None:
                            continue
                        material_candidates.append(float(ml_rem))
                
                    min_material_remaining_hrs = min(material_candidates) if material_candidates else None
                
                    # 3) delta = min_material - subkit_remaining
                    delta = 0.0
                    if min_material_remaining_hrs is not None:
                        delta = float(min_material_remaining_hrs) - subkit_remaining_hrs
                
                    # 4) now build MSUM rows with adjusted remaining life
                    for material_line in subkit_lot.vc_components:
                        material_lot = material_line.component_lot_id
                        if not material_lot:
                            continue
                
                        material_product = material_lot.product_id
                        material_code = material_product.default_code or ""
                        lifeless = is_lifeless_material(material_code)
                
                        remaining_hrs = material_line.remaining_life
                        if remaining_hrs is None:
                            remaining_hrs = 0.0
                        remaining_hrs = float(remaining_hrs)
                
                        # Expiration Date shown in the Components tab is on the tracker line, not the stock.lot
                        exp_dt = material_line.expiration_date  # datetime (velocity_composite.lot_tracker)
                
                        # Apply adjustment (skip lifeless)
                        adjusted_remaining_hrs = 0.0
                        if not lifeless:
                            adjusted_remaining_hrs = remaining_hrs - delta
                            if adjusted_remaining_hrs < 0:
                                adjusted_remaining_hrs = 0.0
                
                        # Ambient expiry = departure + adjusted remaining hours
                        ambient_expiry_dt = None
                        if picking.vc_departure_time and not lifeless:
                            ambient_expiry_dt = picking.vc_departure_time + timedelta(hours=adjusted_remaining_hrs)
                
                        # Main-page summaries (using adjusted)
                        if not lifeless:
                            material_remaining_hours.append(adjusted_remaining_hrs)
                            if exp_dt:
                                material_expiration_dates.append(exp_dt)
                
                        # Fill MSUM row (one row per MATERIAL)
                        msum_data["Subkit Kit Ref."].append(subkit_kit_ref)
                        msum_data["Subkit Job"].append(subkit_job)
                
                        msum_data["Material Batch"].append(material_lot.name or "")
                        msum_data["Material C. of C."].append(material_lot.x_cert_of_conformity_ref or "")
                        msum_data["Material Ref."].append(material_code)
                
                        mat_spec = material_product.description_purchase or ""
                        mat_spec = mat_spec.split("[", 1)[-1].split("]", 1)[0].strip() if "[" in mat_spec and "]" in mat_spec else mat_spec
                        msum_data["Material Spec."].append(mat_spec)
                
                        msum_data["D/N"].append(picking.name or "")
                        msum_data["GE Master Kit No."].append(subkit_desc or "")
                
                        if lifeless:
                            msum_data["-18 Expiry Kit"].append("")
                            msum_data["Ambient Expiry"].append("")
                            msum_data["remaining_life_hrs_kit"].append(0.0)
                        else:
                            msum_data["-18 Expiry Kit"].append(exp_dt.strftime("%d/%m/%Y") if exp_dt else "")
                            msum_data["Ambient Expiry"].append(ambient_expiry_dt.strftime("%d/%m/%Y %H:%M") if ambient_expiry_dt else "")
                            msum_data["remaining_life_hrs_kit"].append(float(adjusted_remaining_hrs))


                
                # Main-page values now computed from MATERIAL dataset (not production/raw moves)
                if material_remaining_hours:
                    shortest_ambient_hours = f"{min(material_remaining_hours):.2f}"
                
                if material_expiration_dates:
                    # if you have a mix of date/datetime, strftime still works for both if it's datetime;
                    # if date objects appear, you may need to handle them separately.
                    earliest_expiration_date = min(material_expiration_dates).strftime('%d/%m/%Y')
                
                # If you still want a logged earliest -18 (from MSUM column)
                if msum_data.get('-18 Expiry Kit'):
                    valid = [d for d in msum_data['-18 Expiry Kit'] if isinstance(d, str) and d]
                    if valid:
                        earliest_minus_18 = min(datetime.strptime(d, '%d/%m/%Y') for d in valid).strftime('%d/%m/%Y')
                        _logger.warning(f"MIN -18 Expiry Kit (material-based): {earliest_minus_18}")
                
                # Cure By = departure + remaining life hours of the MASTER lot (stock.lot.vc_current_remaining_life_hrs)
                cure_by_date = 'N/A'
                try:
                    master_remaining = master_lot.vc_current_remaining_life_hrs  # float hours on stock.lot
                    if picking.vc_departure_time and master_remaining is not None:
                        cure_dt = picking.vc_departure_time + timedelta(hours=float(master_remaining))
                        cure_by_date = cure_dt.strftime('%d/%m/%Y %H:%M')
                except Exception as e:
                    _logger.warning("Error calculating cure by date from master lot: %s", e)

                
                _logger.warning(f" 1111111111111 - {msum_data['-18 Expiry Kit']}") # NEW 30/07
                _logger.warning(f"0000000 - remaining_life_hrs_kit {msum_data['remaining_life_hrs_kit']}")

                
                # --- Draw header ---
                header_top_y = height - 40
                dn_value = picking.name or 'N/A'
                
                c.setFont("Helvetica-Bold", 10)
                c.drawString(left_margin, header_top_y, "D/N:")
                c.setFont("Helvetica", 10)
                c.drawString(left_margin + 35, header_top_y, dn_value)
                
                c.setFont("Helvetica-Bold", 10)
                c.drawString(left_margin, header_top_y - 12, "Job:")
                c.setFont("Helvetica", 10)
                c.drawString(left_margin + 35, header_top_y - 12, job)
                
                right_half_center_x = (((width / 2) + (width - right_margin)) / 2) - 8
                c.setFont("Helvetica-Bold", 18)
                c.drawCentredString(right_half_center_x, header_top_y, "QAD839")
                c.setFont("Helvetica-Bold", 14)
                c.drawCentredString(right_half_center_x, header_top_y - 14, "Quality Record Card Prepreg Kit Report")

                # --- Prepare values for grid ---
                details = [
                    ("D/N:", picking.name or 'N/A'),
                    ("Job:", job),
                    ("HAL Master Kit No.:", hal_master_kit_no),
                    ("AHL Reference:", ahl_reference),
                    ("Programme/Variant/Description:", program_variant),
                    ("Supplier Master Kit No.:", supplier_master_kit_no),
                    ("Inspector Stamp:", inspector_stamp),
                    ("Drop Point:", "B33"),
                    ("Earliest Shelf Expiry:", earliest_expiration_date),
                    ("Hours Remaining:", shortest_ambient_hours),
                    ("Cure By:", cure_by_date),
                ]
    
                # --- Draw center table ---
                start_x = left_margin
                start_y = height - 70
                col_widths = [125, 125, 125, 125]
                x = start_x
                y = start_y
                narrow = 10
                standard = 25
                
                # Utility coordinates
                col2_x = x + col_widths[0]
                col23_width = col_widths[1] + col_widths[2]
                col4_x = col2_x + col23_width
                
                # Helper function
                def draw_cell_text(text, font, size, x_start, y_start, width, height, centered=True):
                    text = str(text)
                    c.setFont(font, size)
                    text_width = c.stringWidth(text, font, size)
                    x_pos = x_start + (width - text_width) / 2 if centered else x_start + 5
                    y_pos = y_start - (height / 2) - 3
                    c.drawString(x_pos, y_pos, text)
                
                # Row 1–2: Order No.
                block_height = narrow + standard + narrow + standard
                c.setFillColor(lightgrey)
                c.rect(x, y - block_height, col_widths[0], block_height, stroke=1, fill=1)
                c.rect(col2_x, y - narrow, col_widths[1], narrow, stroke=1, fill=1)
                c.rect(col2_x + col_widths[1], y - narrow, col_widths[2], narrow, stroke=1, fill=1)
                c.rect(col4_x, y - narrow, col_widths[3], narrow, stroke=1, fill=1)
                c.setFillColorRGB(0, 0, 0)
                draw_cell_text("Order No.", "Helvetica-Bold", 10, x, y, col_widths[0], block_height)
                draw_cell_text("Velocity Batch Ref.", "Helvetica-Bold", 7, col2_x, y, col_widths[1], narrow)
                draw_cell_text("Kit Stage", "Helvetica-Bold", 7, col2_x + col_widths[1], y, col_widths[2], narrow)
                draw_cell_text("Velocity Batch Ref. Barcode", "Helvetica-Bold", 7, col4_x, y, col_widths[3], narrow)
                
                # Row 2 data
                y -= narrow
                c.rect(col2_x, y - standard, col_widths[1], standard, stroke=1, fill=0)
                c.rect(col2_x + col_widths[1], y - standard, col_widths[2], standard, stroke=1, fill=0)
                c.rect(col4_x, y - standard, col_widths[3], standard, stroke=1, fill=0)
                draw_cell_text(hal_route_card_ref, "Helvetica", 10, col2_x, y, col_widths[1], standard)
                draw_cell_text(kit_stage, "Helvetica", 10, col2_x + col_widths[1], y, col_widths[2], standard)
                # Generate barcode object for pnumber
                barcode = code128.Code128(hal_route_card_ref, barHeight=standard - 8, barWidth=0.5)
                barcode_width = barcode.width
                barcode_x = col4_x + (col_widths[3] - barcode_width) / 2
                barcode_y = y - standard + 4  # Leave margin from bottom
                barcode.drawOn(c, barcode_x, barcode_y)
                
                # Row 3: HAL MES Material Barcode label
                y -= standard
                total_width = sum(col_widths[1:])
                c.setFillColor(lightgrey)
                c.rect(col2_x, y - narrow, total_width, narrow, stroke=1, fill=1)
                c.setFillColorRGB(0, 0, 0)
                draw_cell_text("HAL MES Material Barcode", "Helvetica-Bold", 7, col2_x, y, total_width, narrow)
                
                # Row 4: Barcode
                y -= narrow
                c.rect(col2_x, y - standard, total_width, standard, stroke=1, fill=0)
                mes_barcode = f"{job}{kit_stage}{earliest_expiration_date}"
                # Generate barcode object
                barcode = code128.Code128(mes_barcode, barHeight=standard - 8, barWidth=0.5)
                barcode_width = barcode.width
                barcode_x = col2_x + (total_width - barcode_width) / 2  # corrected centering
                barcode_y = y - standard + 4  # small bottom margin
                barcode.drawOn(c, barcode_x, barcode_y)
                #draw_cell_text("BARCODE", "Helvetica", 10, col2_x, y, total_width, standard)              
                
                # Row 5: Panel
                y -= standard
                block_height = narrow + standard
                c.setFillColor(lightgrey)
                c.rect(x, y - block_height, col_widths[0], block_height, stroke=1, fill=1)
                c.rect(col2_x, y - narrow, total_width, narrow, stroke=1, fill=1)
                c.setFillColorRGB(0, 0, 0)
                draw_cell_text("Panel", "Helvetica-Bold", 9, x, y, col_widths[0], block_height)
                draw_cell_text("Programme/Variant/Description/Hand", "Helvetica-Bold", 7, col2_x, y, total_width, narrow)
                
                # Row 6: Panel data
                y -= narrow
                c.rect(col2_x, y - standard, total_width, standard, stroke=1, fill=0)
                draw_cell_text(program_variant, "Helvetica", 10, col2_x, y, total_width, standard)
                
                # Row 7: Kit No.
                y -= standard
                block_height = narrow * 2 + standard * 2
                c.setFillColor(lightgrey)
                c.rect(x, y - block_height, col_widths[0], block_height, stroke=1, fill=1)
                c.rect(col2_x, y - narrow, total_width, narrow, stroke=1, fill=1)
                c.setFillColorRGB(0, 0, 0)
                draw_cell_text("Kit No.", "Helvetica-Bold", 9, x, y, col_widths[0], block_height)
                draw_cell_text("HAL Master Kit No.", "Helvetica-Bold", 7, col2_x, y, total_width, narrow)
                
                # Row 8: Kit No. value
                y -= narrow
                c.rect(col2_x, y - standard, total_width, standard, stroke=1, fill=0)
                draw_cell_text(hal_master_kit_no, "Helvetica", 10, col2_x, y, total_width, standard)
                
                # Row 9: Supplier Master Kit
                y -= standard
                c.setFillColor(lightgrey)
                c.rect(col2_x, y - narrow, total_width, narrow, stroke=1, fill=1)
                c.setFillColorRGB(0, 0, 0)
                draw_cell_text("Supplier Master Kit No.", "Helvetica-Bold", 7, col2_x, y, total_width, narrow)

                # Row 10: Supplier Master Kit value
                y -= narrow
                c.rect(col2_x, y - standard, total_width, standard, stroke=1, fill=0)
                draw_cell_text(supplier_master_kit_no, "Helvetica", 10, col2_x, y, total_width, standard)
                
                # Row 11: COS No.
                y -= standard
                block_height = narrow + standard
                c.setFillColor(lightgrey)
                c.rect(x, y - block_height, col_widths[0], block_height, stroke=1, fill=1)
                c.rect(col2_x, y - narrow, total_width, narrow, stroke=1, fill=1)
                c.setFillColorRGB(0, 0, 0)
                draw_cell_text("COS No.", "Helvetica-Bold", 9, x, y, col_widths[0], block_height)
                draw_cell_text("AHL Reference", "Helvetica-Bold", 7, col2_x, y, total_width, narrow)
                
                # Row 12: COS No. value
                y -= narrow
                c.rect(col2_x, y - standard, total_width, standard, stroke=1, fill=0)
                draw_cell_text(ahl_reference, "Helvetica", 10, col2_x, y, total_width, standard)
                
                # Row 13: Supplier
                y -= standard
                block_height = standard
                c.setFillColor(lightgrey)
                c.rect(x, y - block_height, col_widths[0], block_height, stroke=1, fill=1)
                c.setFillColorRGB(0, 0, 0)
                c.rect(col2_x, y - block_height, total_width, block_height, stroke=1, fill=0)
                draw_cell_text("Supplier", "Helvetica-Bold", 9, x, y, col_widths[0], block_height)
                draw_cell_text("Velocity Composites PLC Airbus Approval No. 308636", "Helvetica", 9, col2_x, y, total_width, block_height)

                # Row 14
                y -= standard
                block_height = narrow + standard
                c.setFillColor(lightgrey)
                c.rect(x, y - block_height, col_widths[0], block_height, stroke=1, fill=1)
                c.rect(col2_x, y - narrow, col23_width, narrow, stroke=1, fill=1)
                c.rect(col4_x, y - narrow, col_widths[3], narrow, stroke=1, fill=1)
                c.setFillColorRGB(0, 0, 0)
                draw_cell_text("Supplier Release", "Helvetica-Bold", 9, x, y, col_widths[0], block_height)
                draw_cell_text("Supplier Inspector Stamp", "Helvetica-Bold", 7, col2_x, y, col23_width, narrow)
                draw_cell_text("Supplier Inspector Stamp Barcode", "Helvetica-Bold", 7, col4_x, y, col_widths[3], narrow)
                
                # Row 15
                y -= narrow
                c.rect(col2_x, y - standard, col23_width, standard, stroke=1, fill=0)
                sup_stamp = master_lot.vc_inspector_stamp or 'N/A'
                draw_cell_text(sup_stamp, "Helvetica", 10, col2_x, y, col23_width, standard)
                c.rect(col4_x, y - standard, col_widths[3], standard, stroke=1, fill=0)
                
                # Generate barcode object for pnumber
                barcode = code128.Code128(sup_stamp, barHeight=standard - 8, barWidth=0.5)
                barcode_width = barcode.width
                barcode_x = col4_x + (col_widths[3] - barcode_width) / 2
                barcode_y = y - standard + 4  # Leave margin from bottom
                barcode.drawOn(c, barcode_x, barcode_y)
                
                # # Row 16
                y -= standard
                block_height = narrow + standard
                c.setFillColor(lightgrey)
                c.rect(x, y - block_height, col_widths[0], block_height, stroke=1, fill=1)
                c.rect(col2_x, y - narrow, col23_width + col_widths[3], narrow, stroke=1, fill=1)
                c.setFillColorRGB(0, 0, 0)
                draw_cell_text("Drop Point", "Helvetica-Bold", 9, x, y, col_widths[0], block_height)
                draw_cell_text("HAL Building Drop Point", "Helvetica-Bold", 7, col2_x, y, col23_width + col_widths[3], narrow)
                
                # Row 17
                y -= narrow
                c.rect(col2_x, y - standard, col23_width + col_widths[3], standard, stroke=1, fill=0)
                draw_cell_text("B33", "Helvetica", 10, col2_x, y, col23_width + col_widths[3], standard)

                # Row 18 # NEW
                y -= standard
                block_height = standard
                c.setFillColor(lightgrey)
                c.rect(x, y - block_height, col_widths[0], block_height, stroke=1, fill=1)
                c.setFillColorRGB(0, 0, 0)
                c.rect(col2_x, y - block_height, total_width, block_height, stroke=1, fill=0)
                draw_cell_text("Velocity Freezer Out Time:", "Helvetica-Bold", 9, x, y, col_widths[0], block_height)
                vc_freezer_out_time = picking.vc_departure_time# + timedelta(hours=1)
                vc_freezer_out_time_formatted = vc_freezer_out_time.strftime("%d/%m/%Y %H:%M")
                draw_cell_text(vc_freezer_out_time_formatted, "Helvetica", 10, col2_x, y, total_width, block_height)
                
                # # Row 19
                y -= standard
                block_height = narrow + standard
                c.setFillColor(lightgrey)
                c.rect(x, y - block_height, col_widths[0], block_height, stroke=1, fill=1)
                c.rect(col2_x, y - narrow, col23_width + col_widths[3], narrow, stroke=1, fill=1)
                c.setFillColorRGB(0, 0, 0)
                draw_cell_text("Cure By", "Helvetica-Bold", 9, x, y, col_widths[0], block_height)
                draw_cell_text("DD/MM/YYYY HH:MM", "Helvetica-Bold", 7, col2_x, y, col23_width + col_widths[3], narrow)
                
                # Row 20
                y -= narrow
                c.rect(col2_x, y - standard, col23_width + col_widths[3], standard, stroke=1, fill=0)
                draw_cell_text(cure_by_date, "Helvetica", 10, col2_x, y, col23_width + col_widths[3], standard)

                # Row 21
                y -= standard
                block_height = narrow + standard
                c.setFillColor(lightgrey)
                c.rect(x, y - block_height, col_widths[0], block_height, stroke=1, fill=1)
                c.rect(col2_x, y - narrow, col23_width, narrow, stroke=1, fill=1)
                c.rect(col4_x, y - narrow, col_widths[3], narrow, stroke=1, fill=1)
                c.setFillColorRGB(0, 0, 0)
                draw_cell_text("Additional Kit Information", "Helvetica-Bold", 9, x, y, col_widths[0], block_height)
                draw_cell_text("Hours Remaining Out Life (time in decimal format)", "Helvetica-Bold", 7, col2_x, y, col23_width, narrow)
                draw_cell_text("Shelf Life Expiry Date", "Helvetica-Bold", 7, col4_x, y, col_widths[3], narrow)

                # Row 22
                y -= narrow
                c.rect(col2_x, y - standard, col23_width, standard, stroke=1, fill=0)
                draw_cell_text(shortest_ambient_hours, "Helvetica", 10, col2_x, y, col23_width, standard)
                c.rect(col4_x, y - standard, col_widths[3], standard, stroke=1, fill=0)
                draw_cell_text(earliest_expiration_date, "Helvetica", 10, col4_x, y, col_widths[3], standard)

                # --- Table Separator ---
                y -= standard*1.5
                c.setFont("Helvetica-Bold", 8)
                c.drawCentredString(width / 2, y, "HAL Use Only: If kit is frozen before cure date, fill below table and amend the cure date")

                # # --- Freezer Table ---
                y -= 10
                block_height = standard
                full_width = sum(col_widths)
                equal_width = full_width / 5
                freezer_table_header = ["Date", "A. O. STAMP", "Time OUT", "Time IN", "HOURS REMAINING"]
                
                for row_index in range(9): # Change number to genereate n-1 number of rows in the freezer table
                    for col_index, label in enumerate(freezer_table_header):
                        col_x = x + col_index * equal_width
                
                        if row_index == 0:
                            c.setFillColor(lightgrey)
                            c.rect(col_x, y - block_height, equal_width, block_height, stroke=1, fill=1)
                            c.setFillColorRGB(0, 0, 0)
                            draw_cell_text(label, "Helvetica-Bold", 9, col_x, y, equal_width, block_height)
                        else:
                            if row_index % 2 == 1 and col_index == 2:  # even-numbered row visually, index-wise it's odd
                                c.setFillColor(darkgrey)
                                c.rect(col_x, y - block_height, equal_width, block_height, stroke=1, fill=1)
                            elif row_index % 2 == 0 and col_index == 3:  # odd-numbered row visually, index-wise it's even
                                c.setFillColor(darkgrey)
                                c.rect(col_x, y - block_height, equal_width, block_height, stroke=1, fill=1)
                            else:
                                c.setFillColorRGB(1, 1, 1)
                                c.rect(col_x, y - block_height, equal_width, block_height, stroke=1, fill=1)
                    c.setFillColorRGB(0, 0, 0)
                    y -= standard
                
                # --- Cure By Section ---
                equal_width = full_width / 3
                new_standard = standard - 5
                block_height = new_standard * 3
                c.setFillColor(lightgrey)
                c.rect(x, y - block_height, equal_width, block_height, stroke=1, fill=1)
                c.setFillColorRGB(0, 0, 0)
                draw_cell_text("Amended Cure By:", "Helvetica-Bold", 10, x, y, equal_width, block_height)
                for col_index in [1, 2]:
                    for row_index in range(3):
                        col_x = x + col_index * equal_width
                        row_y = y - row_index * new_standard
                        if row_index == 0:
                            c.setFillColor(lightgrey)
                        else:
                            c.setFillColorRGB(1, 1, 1)
                        c.rect(col_x, row_y - new_standard, equal_width, new_standard, stroke=1, fill=1)
                        c.setFillColorRGB(0, 0, 0)
                        if col_index == 1 and row_index == 0:
                            draw_cell_text("DD/MM/YYYY:", "Helvetica", 9, col_x, row_y, equal_width, new_standard)
                        elif col_index == 2 and row_index == 0:
                            draw_cell_text("Time (24 hr):", "Helvetica", 9, col_x, row_y, equal_width, new_standard)
                
                serial_page = 1  # start page numbering at 1 for each serial
                draw_footer(serial_page, job)
                c.showPage()
                serial_page += 1

                #######################################################################################################################
                # Add second page in landscape orientation
                c.setPageSize(landscape(A4))  # Change orientation
                width, height = landscape(A4)
                
                title_y = height - 50
                c.setFont("Helvetica-Bold", 16)
                c.drawCentredString(width / 2, title_y, "QAD839")
                c.setFont("Helvetica-Bold", 10)
                c.drawCentredString(width / 2, title_y - 14, "Quality Record Card Prepreg Kit Record")
                
                # Table layout setup
                row_height = 12  # smaller row height
                font_size = 7
                table_width = width * 0.85  # reduce width
                table_left_x = (width - table_width) / 2  # center table
                num_cols = 5
                col_width = table_width / num_cols
                table_top_y = height - 75  # tighten space under title
                
                # Table headers
                headers = [
                    "Material Description",
                    "Material Spec.",
                    "Material Spec. Revision",
                    "Mat’l code (Internal to HAL - IDSYG)",
                    "Material Detail"
                ]
                
                # Example data (add more rows as needed)
                table_data = [
                    ["Hexcel 8552 Carbon", "IPS05-01-004-03", "9", "6380375QQ", "8552S/37%/AGP280/C1500"],
                    ["Hexcel 8552 Glass", "IPS05-02-002-03", "3", "6380377T", "8552/42%/220/965MM"],
                    ["Solvay MTM44-1 Carbon", "IPS05-01-013-01", "5", "6520303N", "MTM44-1/CF5804A-40%RW-DC"],
                    ["Solvay MTM44-1 Glass", "IPS05-02-002-05", "5", "6380376R", "MTM44-1/GF0903-40%RW"],
                    ["Hysol EA9695 Film Adh.", "IPS10-01-005-02", "6", "6380399L", "EA9695.05/PSF/K/AERO/36X167"],
                    ["Syensqo (Cytec) Surface Master", "IPS10-06-001-06", "9", "6520332V", "SM905M.035PSF36"],
                    ["Syensqo (Cytec) Surface Master", "IPS10-06-001-06", "10", "", "SM905M.035PSF48"],
                    ["Solvay SM Copper (Light)", "IPS05-12-007-03", "12", "6380379V", "SM905M-68%-ECS73gsm-889mm"],
                    ["Syensqo (Cytec) SM Copper (Heavy)", "IPS05-12-006-02", "11", "6380401U", "SM905M-43%-ECS195gsm-889mm"],
                    ["Loctite Foam Adh.", "IPS10-02-003-01", "9", "6116305H", "EF562"],
                    ["TEDLAR", "DAN 95", "8", "6380342E", "DAN 95 Grade P"],
                    ["Hexcel 7781 Glass", "IPS05-02-003-03", "4", "6380485H", "8552/37%/7781"],
                    ["Cytec FM300K Film Adh.", "IPS10-01-006-02", "12", "6380373N", "FM300K.05"],
                    ["Hexcel Bronze Mesh", "IPS05-12-001-02", "4", "6520275H", "Bronze mesh ref P0154A"],
                    ["Hysol Surface Film", "IPS10-06-001-03", "6", "6520278L", "Surface film L9837.1-030 Synskin"],
                    ["Hexcel Redux 322 Adh.", "SPE-J-513-E-3012-TP1", "G", "6380038ZZ", "Hexcel Redux 322 Adh. Type 1 380g/m²"],
                    ["Hexcel 8552 Copper Mesh", "SPE-J-513-E-3022", "D", "6520103V", "8552/40%/72/Cu"],
                    ["Hexcel 8552 Glass", "SPE-J-513-E-3023", "D", "6520102T", "8552/42%/120G"],
                    ["Hexcel 8552 Carbon", "SPE-J-513-E-3036", "C", "6520101R", "8552S/37%/AGP280/C"]
                ]

                # First, insert the "HAL USE ONLY" row
                c.setFont("Helvetica-Bold", font_size)
                c.setFillColor(lightgrey)
                # Total table width
                table_width = col_width * len(headers)
                # Single light grey cell spanning the whole table
                c.rect(table_left_x, table_top_y - row_height, table_width, row_height, stroke=1, fill=1)
                # Draw centered text
                c.setFillColorRGB(0, 0, 0)
                hal_text = "HAL USE ONLY - COMMUNICATION OF REQUIREMENTS"
                text_width = c.stringWidth(hal_text, "Helvetica-Bold", font_size)
                text_x = table_left_x + (table_width - text_width) / 2
                text_y = table_top_y - row_height + 3  # adjust as needed
                c.drawString(text_x, text_y, hal_text)
                # Move table_top_y down for the actual header row
                table_top_y -= row_height

                c.setFont("Helvetica-Bold", font_size)
                c.setFillColor(lightgrey)
                for col_index, header in enumerate(headers):
                    x = table_left_x + col_index * col_width
                    c.rect(x, table_top_y - row_height, col_width, row_height, stroke=1, fill=1)
                c.setFillColorRGB(0, 0, 0)
                for col_index, header in enumerate(headers):
                    x = table_left_x + col_index * col_width
                    text_width = c.stringWidth(header, "Helvetica-Bold", font_size)
                    text_x = x + (col_width - text_width) / 2
                    c.drawString(text_x, table_top_y - row_height + 3, header)
                
                # Draw data rows
                c.setFont("Helvetica", font_size)
                y = table_top_y - row_height
                for row in table_data:
                    y -= row_height
                    for col_index, cell in enumerate(row):
                        x = table_left_x + col_index * col_width
                        c.rect(x, y, col_width, row_height, stroke=1, fill=0)
                
                        # Center column 3 data, left-align others
                        if col_index == 2:
                            text_width = c.stringWidth(str(cell), "Helvetica", font_size)
                            text_x = x + (col_width - text_width) / 2
                        else:
                            text_x = x + 2
                
                        c.drawString(text_x, y + 3, str(cell))
                
               # Layout config
                row_height = 14
                font_size = 7
                headers_level_2 = [key for key in msum_data.keys() if key != "remaining_life_hrs_kit"]

                num_cols = len(headers_level_2)
                table_width = width * 0.85
                table_left_x = (width - table_width) / 2
                second_table_top_y = y - 20
                
                # --- Dynamically calculate column widths ---
                c.setFont("Helvetica", font_size)
                max_col_widths_pt = []
                for key in headers_level_2:
                    values = msum_data[key]
                    longest = max([key] + values, key=lambda s: c.stringWidth(str(s), "Helvetica", font_size))
                    max_width = c.stringWidth(str(longest), "Helvetica", font_size)
                    max_col_widths_pt.append(max_width + 6)  # Add padding
                
                # Normalize to total table width
                total_pt_width = sum(max_col_widths_pt)
                scale_factor = table_width / total_pt_width
                col_widths = [w * scale_factor for w in max_col_widths_pt]
                
                # --- Table Title ---
                title_text = "Material Batch Numbers & Kit Info."
                c.setFont("Helvetica-Bold", font_size + 2)
                text_width = c.stringWidth(title_text, "Helvetica-Bold", font_size + 1)
                c.drawString((width - text_width) / 2, second_table_top_y, title_text)

                # ✅ Add gap before starting the header rows
                second_table_top_y -= 20
            
                # --- Header Row 1 ---
                c.setFont("Helvetica-Bold", font_size)
                header_titles = ["Master Job", f"{job}", "Master Kit No.", f"{supplier_master_kit_no}"]
                for i, title in enumerate(header_titles):
                    x = table_left_x + i * (table_width / 4)
                    if i % 2 == 0:
                        c.setFillColor(lightgrey)
                        c.rect(x, second_table_top_y - row_height, table_width / 4, row_height, stroke=1, fill=1)
                    else:
                        c.setFillColorRGB(1, 1, 1)
                        c.rect(x, second_table_top_y - row_height, table_width / 4, row_height, stroke=1, fill=1)
                    c.setFillColorRGB(0, 0, 0)
                    text_width = c.stringWidth(title, "Helvetica-Bold", font_size)
                    c.drawString(x + (table_width / 4 - text_width) / 2, second_table_top_y - row_height + 4, title)
                
                # ✅ Move the y-position AFTER drawing the first header
                second_table_top_y -= row_height
                
                # --- Header Row 2 ---
                y = second_table_top_y     # <-- don’t drop yet
                c.setFillColor(lightgrey)
                for i, title in enumerate(headers_level_2):
                    x = table_left_x + sum(col_widths[:i])
                    w = col_widths[i]
                    c.rect(x, y - row_height, w, row_height, stroke=1, fill=1)
                c.setFillColorRGB(0, 0, 0)
                for i, title in enumerate(headers_level_2):
                    x = table_left_x + sum(col_widths[:i])
                    w = col_widths[i]
                    text_width = c.stringWidth(title, "Helvetica-Bold", font_size)
                    c.drawString(x + (w - text_width) / 2, y - row_height + 4, title)
                y -= row_height  # move below header before drawing first data row
                
                # --- Data Rows ---
                c.setFont("Helvetica", font_size)
                num_rows = len(next(iter(msum_data.values())))
                
                for row_idx in range(num_rows):
                    # Check for page break
                    if y - row_height < 80:
                        draw_footer(serial_page, job)
                        c.showPage()
                        serial_page += 1
                        c.setPageSize(landscape(A4))
                        width, height = landscape(A4)
                        table_width = width * 0.85
                        table_left_x = (width - table_width) / 2

                        # Re-draw the MSUM title and master header on continued pages
                        c.setFont("Helvetica-Bold", font_size + 2)
                        title_text = "Material Batch Numbers & Kit Info. (cont.)"
                        text_width = c.stringWidth(title_text, "Helvetica-Bold", font_size + 1)
                        c.drawString((width - text_width) / 2, height - 60, title_text)
                    
                        # Recreate the master job/supplier header row
                        header_titles = ["Master Job", f"{job}", "Master Kit No.", f"{supplier_master_kit_no}"]
                        c.setFont("Helvetica-Bold", font_size)
                        for i, title in enumerate(header_titles):
                            x = table_left_x + i * (table_width / 4)
                            if i % 2 == 0:
                                c.setFillColor(lightgrey)
                                c.rect(x, height - 75 - row_height, table_width / 4, row_height, stroke=1, fill=1)
                            else:
                                c.setFillColorRGB(1, 1, 1)
                                c.rect(x, height - 75 - row_height, table_width / 4, row_height, stroke=1, fill=1)
                            c.setFillColorRGB(0, 0, 0)
                            text_width = c.stringWidth(title, "Helvetica-Bold", font_size)
                            c.drawString(x + (table_width / 4 - text_width) / 2, height - 75 - row_height + 4, title)
                    
                        # Move cursor below the header rows for the next data block
                        y = height - 90 - row_height
                        # Move cursor near top of new page
                        y = height - 75
                
                        # Redraw header
                        c.setFont("Helvetica-Bold", font_size)
                        c.setFillColor(lightgrey)
                        for i, title in enumerate(headers_level_2):
                            x = table_left_x + sum(col_widths[:i])
                            w = col_widths[i]
                            c.rect(x, y - row_height, w, row_height, stroke=1, fill=1)
                        c.setFillColorRGB(0, 0, 0)
                        for i, title in enumerate(headers_level_2):
                            x = table_left_x + sum(col_widths[:i])
                            w = col_widths[i]
                            text_width = c.stringWidth(title, "Helvetica-Bold", font_size)
                            c.drawString(x + (w - text_width) / 2, y - row_height + 4, title)
                
                        # Move below header for next row
                        y -= row_height * 2
                        c.setFont("Helvetica", font_size)  # reset to non-bold for data rows
                    
                        # --- draw the CURRENT row RIGHT NOW (so it isn't skipped) ---
                        for col_idx, key in enumerate(headers_level_2):
                            x = table_left_x + sum(col_widths[:col_idx])
                            w = col_widths[col_idx]
                    
                            if is_lifeless_material(msum_data['Material Ref.'][row_idx]) and (key == "-18 Expiry Kit" or key == "Ambient Expiry"):
                                cell_text = "N/A"
                            else:
                                cell_text = str(msum_data[key][row_idx])
                    
                            c.rect(x, y, w, row_height, stroke=1, fill=0)
                    
                            # Truncate if necessary
                            max_width = w - 4
                            display_text = cell_text
                            while c.stringWidth(display_text, "Helvetica", font_size) > max_width and len(display_text) > 3:
                                display_text = display_text[:-1]
                            if display_text != cell_text:
                                display_text = display_text[:-3] + "..."
                    
                            # Conditional colour for "Ambient Expiry"
                            if key == "Ambient Expiry" and msum_data['Material Ref.'][row_idx] != "TWH10BS3":
                                try:
                                    hrs = float(msum_data["remaining_life_hrs_kit"][row_idx])
                                    if hrs < 100:
                                        c.setFillColor(red)
                                    else:
                                        c.setFillColor(black)
                                except:
                                    c.setFillColor(black)
                            else:
                                c.setFillColor(black)
                    
                            c.drawString(x + 2, y + 4, display_text)
                    
                        continue  # go to next iteration (next row_idx)

                
                    # Normal row drawing (only reached when not page-breaking)
                    y -= row_height
                    for col_idx, key in enumerate(headers_level_2):
                        x = table_left_x + sum(col_widths[:col_idx])
                        w = col_widths[col_idx]
                        #if msum_data['Material Ref.'][row_idx] == "TWH10BS3" and key == "-18 Expiry":
                        if is_lifeless_material(msum_data['Material Ref.'][row_idx]) and (key == "-18 Expiry Kit" or key == "Ambient Expiry"):
                            cell_text = "N/A"
                        else:
                            cell_text = str(msum_data[key][row_idx])
                        c.rect(x, y, w, row_height, stroke=1, fill=0)
                
                        # Truncate if necessary
                        max_width = w - 4
                        display_text = cell_text
                        while c.stringWidth(display_text, "Helvetica", font_size) > max_width and len(display_text) > 3:
                            display_text = display_text[:-1]
                        if display_text != cell_text:
                            display_text = display_text[:-3] + "..."

                        # Set fill color conditionally for "Ambient Expiry" !!!!!!!!!!!!!!!!!!!!!!!!
                        if key == "Ambient Expiry" and msum_data['Material Ref.'][row_idx] != "TWH10BS3": # NEW 30/07
                            try:
                                hrs = float(msum_data["remaining_life_hrs_kit"][row_idx])
                                if hrs < 100:
                                    c.setFillColor(red)
                                else:
                                    c.setFillColor(black)
                            except:
                                c.setFillColor(black)
                        else:
                            c.setFillColor(black)
                        # Set fill color conditionally for "Ambient Expiry" !!!!!!!!!!!!!!!!!!!!!!!!
                
                        c.drawString(x + 2, y + 4, display_text)
                
                draw_footer(serial_page, job)
                c.showPage()
                serial_page += 1


                #######################################################################################################################
                
        c.save()
        pdf_content = buffer.getvalue()
        buffer.close()

        _logger.info(">>>>>> PDF generated, length: %s bytes", len(pdf_content))
        
        attachment = self.env['ir.attachment'].create({
            'name': f"QAD - {picking.name}.pdf",
            'type': 'binary',
            'datas': base64.b64encode(pdf_content),
            'mimetype': 'application/pdf',
            'res_model': 'stock.picking',
            'res_id': self.id,
        })
        
        return {
            'type': 'ir.actions.act_url',
            'url': f'/web/content/{attachment.id}?download=true',
            'target': 'self',
        }
