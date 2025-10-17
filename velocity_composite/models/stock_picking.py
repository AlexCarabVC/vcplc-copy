from odoo import models, fields, api, _
from odoo.exceptions import ValidationError, UserError
import csv
import io
import base64
from datetime import datetime

class StockBatchPicking(models.Model):
    _inherit = 'stock.picking'

    vc_nest_id = fields.Many2one("velocity_composite.mrp_nest", "Nest", copy=False)
    vc_picking_ready = fields.Boolean("Picking Ready", compute="_compute_picking_ready", store=True)
    shipment_number_barcode = fields.Char(
        string='Shipment Number (Barcode)',
        compute='_compute_shipment_number_barcode',
        store=True,
    )

    temp_log_id = fields.Char(
        string="Temp Log ID",
        index=True,   # handy for searches
        copy=False,   # avoid copying on duplicate pickings
        help="Enter the serial number of the Temp Logger(s) being used for delivery",
    )

    vc_departure_time = fields.Datetime(string='Departure Time')
    x_cert_of_conformity_ref = fields.Char(string="Certificate of Conformity Ref")

    def button_validate(self):
        res = super().button_validate()
        for picking in self:
            cert_ref = picking.x_cert_of_conformity_ref
            if cert_ref:
                for move_line in picking.move_line_ids:
                    if move_line.lot_id:
                        move_line.lot_id.x_cert_of_conformity_ref = cert_ref
        return res

    def _get_formatted_shipment_number(self, picking):
        velocity_supplier_code = picking.partner_id.velocity_supplier_code or ''
        shipment_ref_parts = picking.name.split('/')
        if len(shipment_ref_parts) >= 2:
            shipment_ref = ''.join(shipment_ref_parts[-2:])
        else:
            shipment_ref = picking.name.replace('/', '')
        return f"{velocity_supplier_code}/{shipment_ref}"

    @api.depends('partner_id.velocity_supplier_code', 'name')
    def _compute_shipment_number_barcode(self):
        for picking in self:
            picking.shipment_number_barcode = self._get_formatted_shipment_number(picking)

    def action_create_asn_manifest(self):
        """ Generates ASN Manifest CSV for selected delivery orders """
        # Ensure only Delivery Order type operations
        if any(picking.picking_type_id.code != 'outgoing' for picking in self):
            raise UserError(_("ASN Manifest can only be created for Delivery Orders."))

        # Ensure all selected records belong to the same customer
        customers = self.mapped('partner_id')
        if len(customers) > 1:
            raise UserError(_("Select records for the same customer."))

        customer = customers[0]  # Single customer
        velocity_supplier_code = customer.velocity_supplier_code or "Not Set"

        # CSV File Name Format: "Velocity Supplier Code/yyyyMMdd_HHmm.csv"
        timestamp = datetime.now().strftime("%Y%m%d_%H%M")
        file_name = f"{velocity_supplier_code}/{timestamp}.csv"

        # CSV Data
        csv_data = io.StringIO()
        csv_writer = csv.writer(csv_data, delimiter=',', quotechar='"', quoting=csv.QUOTE_MINIMAL)

        # Header Row
        csv_writer.writerow([
            "Item Unique Identifier", "Shipment Number", "Customer PO Number",
            "Customer PO Line Number", "Customer Part Number", "Quantity Delivered",
            "C of C Reference", "Batch Number"
        ])

        for picking in self:
            shipment_number = self._get_formatted_shipment_number(picking)
            cof_c_reference = picking.name.split('/')[-1]

            for move in picking.move_ids:
                if not move.product_id.product_tmpl_id.line_number:
                    raise UserError(_(
                        "Missing Line Number on product '%s' in delivery order '%s'. "
                        "ASN generation requires all products to have a Line Number."
                    ) % (move.product_id.display_name, picking.name))
                    
                product = move.product_id
                line_number = product.product_tmpl_id.line_number or "Not Set"
                sales_description = product.product_tmpl_id.description_sale or "Not Set"
                customer_po_number = picking.sale_id.client_order_ref or "Not Set"

                if move.product_id.tracking == 'none':
                    csv_writer.writerow([
                        f"{customer_po_number}_{line_number}_NO_TRACK",
                        shipment_number, customer_po_number, line_number,
                        sales_description, move.quantity_done, cof_c_reference, "N/A"
                    ])
                else:
                    for move_line in move.move_line_ids:
                        batch_number = move_line.lot_id.name or "N/A"
                        unique_id = f"{customer_po_number}_{line_number}_{batch_number}"
                        csv_writer.writerow([
                            unique_id, shipment_number, customer_po_number,
                            line_number, sales_description, move_line.qty_done,
                            cof_c_reference, batch_number
                        ])

        # Convert to Base64 to store as an attachment
        csv_data.seek(0)
        csv_content = base64.b64encode(csv_data.getvalue().encode())

        attachment = self.env['ir.attachment'].create({
            'name': file_name,
            'type': 'binary',
            'datas': csv_content,
            'store_fname': file_name,
            'mimetype': 'text/csv'
        })

        return {
            'type': 'ir.actions.act_url',
            'url': f'/web/content/{attachment.id}?download=true',
            'target': 'new',
            'nodestroy': False,
        }
    
   
    @api.depends("move_ids.product_uom_qty", "move_ids.reserved_availability")
    def _compute_picking_ready(self):
        for record in self:
            record.vc_picking_ready = all(map(lambda x: x.reserved_availability >= x.product_uom_qty, record.move_ids))

    def _check_exceeded_qty(self):
        exceeded_qty_pickings = self.move_ids.filtered(lambda m: m.product_uom_qty < m.quantity_done).picking_id
        return exceeded_qty_pickings

    def _check_quarantine_moves(self):
        quarantine_moves = self.move_line_ids.filtered(lambda m: m.location_id.vc_is_quarantine_location)
        return quarantine_moves

    def _pre_action_done_hook(self):
        pickings_with_expired_lots = self._check_expired_lots()
        if pickings_with_expired_lots and self.picking_type_code == 'outgoing':
            raise ValidationError("Transfer contains expired Lot.")
        pickings_with_exceeded_qty = self._check_exceeded_qty()
        if pickings_with_exceeded_qty:
            raise ValidationError("Booking quantity is more than ordered quantity.")
        pickings_with_quarantine_moves = self._check_quarantine_moves()
        if pickings_with_quarantine_moves and not self.env.user.has_group('velocity_composite.group_quarantine_release_user'):
            raise ValidationError("You are not allowed to do this transaction.")
        return super()._pre_action_done_hook()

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

        qad_issue = "Issue 28"
        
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


        for picking in self:
            for move_line in picking.move_line_ids:
                serial_page = 1  # Reset per serial
                if not move_line.lot_id:
                    continue
                    
                c.setPageSize(A4)
                width, height = A4
                lot = move_line.lot_id
                job = lot.name or 'N/A'
                kit_stage = move_line.product_id.vc_kit_stage or 'N/A'
                program_variant = move_line.product_id.name or 'N/A'
                hal_master_kit_no = move_line.product_id.description_sale or 'N/A'
                supplier_master_kit_no = move_line.product_id.default_code or 'N/A'
                ahl_reference = move_line.product_id.description_pickingout or 'N/A'
    
                pnumber = 'N/A'
                production = self.env['mrp.production'].search([
                    ('lot_producing_id.name', '=', lot.name)
                ], limit=1)
                if production:
                    pnumber = production.vc_pnumber or 'N/A'
    
                inspector_stamp = picking.write_uid.vc_inspector_stamp or picking.write_uid.name or 'N/A'
    
                shortest_ambient_hours = 'N/A'
                earliest_expiration_date = 'N/A'
    
                component_ambient_hours = []
                component_expiration_dates = []

                if production:
                    subkit_lots = production.move_raw_ids.mapped('lot_ids')
                    msum_data = {
                        "Subkit Job": [],
                        "Subkit Kit Ref.": [],
                        "Material Ref.": [],
                        "Material Spec.": [],
                        "Material Batch": [],
                        "Material C. of C.": [],
                        #"-18 Expiry Component": [], # NEW 30/07
                        "-18 Expiry Kit": [], # NEW 30/07
                        "Ambient Expiry": [],
                        "D/N": [],
                        "GE Master Kit No.": [],
                        #"remaining_life_hrs": [], # NEW 30/07
                        "remaining_life_hrs_kit": [] # NEW 30/07
                    }

                    for subkit in subkit_lots:                      
                        subkit_kit_ref = subkit.product_id.default_code
                        subkit_job = subkit.name
                        subkit_desc = subkit.product_id.description_sale
                        subkit_hours = subkit.vc_remaining_life_hrs
                        
                        if subkit_hours is not None:
                            component_ambient_hours.append(subkit_hours)
                        if subkit.expiration_date:
                            component_expiration_dates.append(subkit.expiration_date)
                        
                        for component in subkit.vc_components:
                            lot = component.component_lot_id
                            product = lot.product_id
                            msum_data["Subkit Kit Ref."].append(subkit_kit_ref)
                            msum_data["Subkit Job"].append(subkit_job)
                            msum_data["Material Batch"].append(lot.name)
                            msum_data["Material C. of C."].append(lot.x_cert_of_conformity_ref)
                            msum_data["Material Ref."].append(product.default_code)
                            mat_spec = product.description_purchase or ""
                            mat_spec = mat_spec.split("[", 1)[-1].split("]", 1)[0].strip() if "[" in mat_spec and "]" in mat_spec else mat_spec
                            msum_data["Material Spec."].append(mat_spec)
                            
                            #msum_data["-18 Expiry Component"].append(lot.expiration_date.strftime("%d/%m/%Y") if isinstance(lot.expiration_date, datetime) else None) # NEW 30/07 Comment out
                            
                            remaining_hrs = component.remaining_life
                            departure_dt = datetime.strptime(picking.vc_departure_time.strftime("%d/%m/%Y"), "%d/%m/%Y")
                            expiry_dt = picking.vc_departure_time + timedelta(hours=remaining_hrs)
                            msum_data["Ambient Expiry"].append(expiry_dt.strftime("%d/%m/%Y %H:%M"))
                            msum_data["D/N"].append(picking.name)
                            msum_data["GE Master Kit No."].append(subkit_desc)
                            #msum_data["remaining_life_hrs"].append(remaining_hrs)

                            # Append -18 expiry for each subkit - this affect calculation for Cure By and Additional Kit Information calculations
                            formatted = [d.strftime("%d/%m/%Y") for d in component_expiration_dates if isinstance(d, datetime)]  # NEW 30/07
                            msum_data["-18 Expiry Kit"].append(formatted[-1]) if formatted else msum_data["-18 Expiry Kit"].append(None)  # FIXED

                            msum_data["remaining_life_hrs_kit"].append(subkit_hours)
                
                            #_logger.warning(f"AAA - subkit job {subkit_job} with remaining hrs: {remaining_hrs} ({timedelta(hours=remaining_hrs)}) (Cut with {lot.name} exp. {lot.vc_current_remaining_life_hrs}) -> Leaving at {picking.vc_departure_time} will expire on {expiry_dt}")

                #_logger.warning(f" 0000000000000 - {msum_data['-18 Expiry Component']}") # NEW 30/07
                _logger.warning(f" 1111111111111 - {msum_data['-18 Expiry Kit']}") # NEW 30/07
                _logger.warning(f"0000000 - remaining_life_hrs_kit {msum_data['remaining_life_hrs_kit']}")
                
                if component_ambient_hours:
                    min_hours = min(component_ambient_hours)
                    shortest_ambient_hours = f"{min_hours:.2f}"
    
                if component_expiration_dates:
                    earliest_expiration_date = min(component_expiration_dates).strftime('%d/%m/%Y')
                    _logger.warning(f"BBB - component_expiration_dates: {component_expiration_dates}")

                if msum_data.get('-18 Expiry Kit'): # NEW 30/07
                    earliest_minus_18 = min(datetime.strptime(d, '%d/%m/%Y') for d in msum_data['-18 Expiry Kit'] if isinstance(d, str)).strftime('%d/%m/%Y')
                    _logger.warning(f"MIN -18 Expiry Kit: {earliest_minus_18}")
    
                cure_by_date = 'N/A'
                if picking.vc_departure_time and component_ambient_hours:
                    try:
                        min_hours_value = min(component_ambient_hours)
                        if min_hours_value is not None:
                            cure_date = picking.vc_departure_time + timedelta(hours=min_hours_value)
                            cure_by_date = cure_date.strftime('%d/%m/%Y %H:%M')
                    except Exception as e:
                        _logger.warning("Error calculating cure by date: %s", e)
    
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
                    ("P/Number:", pnumber),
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
                draw_cell_text("HAL Route Card Ref.", "Helvetica-Bold", 7, col2_x, y, col_widths[1], narrow)
                draw_cell_text("Kit Stage", "Helvetica-Bold", 7, col2_x + col_widths[1], y, col_widths[2], narrow)
                draw_cell_text("HAL Route Card Ref. Barcode", "Helvetica-Bold", 7, col4_x, y, col_widths[3], narrow)
                
                # Row 2 data
                y -= narrow
                c.rect(col2_x, y - standard, col_widths[1], standard, stroke=1, fill=0)
                c.rect(col2_x + col_widths[1], y - standard, col_widths[2], standard, stroke=1, fill=0)
                c.rect(col4_x, y - standard, col_widths[3], standard, stroke=1, fill=0)
                draw_cell_text(pnumber, "Helvetica", 10, col2_x, y, col_widths[1], standard)
                draw_cell_text(kit_stage, "Helvetica", 10, col2_x + col_widths[1], y, col_widths[2], standard)
                # Generate barcode object for pnumber
                barcode = code128.Code128(pnumber, barHeight=standard - 8, barWidth=0.5)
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
                mes_barcode = f"{pnumber}{kit_stage}{earliest_expiration_date}"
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
                sup_stamp = production.lot_producing_id.vc_inspector_stamp or 'N/A'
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
                    
                            if msum_data['Material Ref.'][row_idx] == "TWH10BS3" and (key == "-18 Expiry Kit" or key == "Ambient Expiry"):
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
                        if msum_data['Material Ref.'][row_idx] == "TWH10BS3" and (key == "-18 Expiry Kit" or key == "Ambient Expiry"):  # NEW 30/07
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

    ##################################################################################################################################################################################
    ##################################################################################################################################################################################
    ##################################################################################################################################################################################
    ##################################################################################################################################################################################
    ##################################################################################################################################################################################
    ##################################################################################################################################################################################
    ##################################################################################################################################################################################
    ##################################################################################################################################################################################
    ##################################################################################################################################################################################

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
