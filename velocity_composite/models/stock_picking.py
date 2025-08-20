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

        for picking in self:
            for move_line in picking.move_line_ids:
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
                
                # Footer
                footer_y = 30
                footer_font = "Helvetica-Bold"
                font_size = 7
                c.setFont(footer_font, font_size)
                
                left_text = f"QAD 839 - Page 1 of 2"
                c.drawString(left_margin, footer_y, left_text)
                c.drawCentredString(width / 2, footer_y, "HISTORICAL RECORD - DO NOT DESTROY (this form replaces QAD426)")
                right_text = qad_issue
                text_width = c.stringWidth(right_text, footer_font, font_size)
                c.drawString(width - right_margin - text_width, footer_y, right_text)
    
                c.showPage()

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
                
                # Shift everything down for the 2 header rows
                second_table_top_y -= row_height * 0.75
                
                # --- Header Row 1: 4 equal-width merged cells (1/4 each of full table) ---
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
                for i, title in enumerate(header_titles):
                    x = table_left_x + i * (table_width / 4)
                    text_width = c.stringWidth(title, "Helvetica-Bold", font_size)
                    c.drawString(x + (table_width / 4 - text_width) / 2, second_table_top_y - row_height + 4, title)
                
                # --- Header Row 2 ---
                y = second_table_top_y - row_height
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
                
                # --- Data Rows ---
                c.setFont("Helvetica", font_size)
                num_rows = len(next(iter(msum_data.values())))
                y -= row_height
                for row_idx in range(num_rows):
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
                
                # FOOTER
                footer_y = 30
                footer_font_main = "Helvetica-Bold"
                footer_font_secondary = "Helvetica"
                footer_size_main = 7
                footer_size_secondary = 6
                # Main footer line
                c.setFont(footer_font_main, footer_size_main)
                c.drawString(left_margin, footer_y, f"QAD 839 - Page 2 of 2")
                c.drawCentredString(width / 2, footer_y, "HISTORICAL RECORD - DO NOT DESTROY (this form replaces QAD426)")
                text_width = c.stringWidth(qad_issue, footer_font_main, footer_size_main)
                c.drawString(width - right_margin - text_width, footer_y, qad_issue)
                # Secondary (smaller) footer line
                c.setFont(footer_font_secondary, footer_size_secondary)
                c.drawCentredString(width / 2, footer_y - 9, "Aeronova Group confidential information. Limited use on a need-to-know basis. All rights reserved.")

                c.showPage()
                #######################################################################################################################
                
        c.save()
        pdf_content = buffer.getvalue()
        buffer.close()
    
        _logger.info(">>>>>> PDF generated with length: %s bytes", len(pdf_content))
    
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
