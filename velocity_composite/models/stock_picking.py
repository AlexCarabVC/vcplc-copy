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
    vc_check_bill_hold = fields.Boolean(string="Bill and Hold") # AC BILL AND HOLD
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
        """Generates HAL ASN Manifest CSV for selected delivery orders."""
        # Ensure only Delivery Order type operations
        if any(picking.picking_type_id.code != 'outgoing' for picking in self):
            raise UserError(_("ASN Manifest can only be created for Delivery Orders."))
    
        # Ensure all selected records belong to the same customer
        customers = self.mapped('partner_id')
        if len(customers) > 1:
            raise UserError(_("Select records for the same customer."))
    
        # Ensure Departure Time exists (needed for GRNDATE)
        missing_departure = self.filtered(lambda p: not p.vc_departure_time)
        if missing_departure:
            raise UserError(_(
                "Departure Time is required to generate the ASN Manifest (GRN Date). "
                "Missing on: %s"
            ) % ", ".join(missing_departure.mapped("name")))
    
        customer = customers[0]
        velocity_supplier_code = customer.velocity_supplier_code or "Not Set"
    
        # CSV File Name Format: "Velocity Supplier Code/yyyyMMdd_HHmm.csv"
        timestamp = datetime.now().strftime("%Y%m%d_%H%M")
        file_name = f"{velocity_supplier_code}/{timestamp}.csv"
    
        def _delivery_note_last5(picking):
            """
            Last 5 digits of the delivery order reference.
            Example: FHM/OUT/00049 -> 00049
            """
            last_part = (picking.name or "").split("/")[-1]
            # Keep only digits if present; otherwise use last_part as-is
            digits = "".join(ch for ch in last_part if ch.isdigit())
            value = digits if digits else last_part
            return value[-5:].zfill(5) if value else ""
    
        def _fmt_grn_date(dt):
            """GRNDATE: DD-MM-YY (delivery date)"""
            if not dt:
                return ""
            return dt.strftime("%d-%m-%y")
        
        def _fmt_expiry_date(d):
            """GRNCOMMENT: DD/MM/YYYY (shelf life expiry)"""
            if not d:
                return ""
            return d.strftime("%d/%m/%Y")

    
        # CSV Data
        csv_data = io.StringIO()
        csv_writer = csv.writer(csv_data, delimiter=",", quotechar='"', quoting=csv.QUOTE_MINIMAL)
    
        # Header Row (exact names requested)
        csv_writer.writerow([
            "HAL Purchase Order No\n(PORDNOENT)",
            "HAL Purchase Order line No\n(PORDITM-GRN)",
            "Qty Delivered\n(GRNADVISE)",
            "Velocity Delivery Note\n(GRNELADV)",
            "Velocity Batch Number\n(GRNRELEASE)",
            "HAL Printer\n(REPORTDEST)",
            "Onsite default location\n(ONSITELOC)",
            "GRN comment (Shelf Life Expiry Date)\n(GRNCOMMENT)",
            "GRN Date (Delivery Date)\n(GRNDATE)",
        ])
    
        REPORTDEST = "ARP384"
        ONSITELOC = "DB"
    
        for picking in self:
            # Column mappings
            pordnoent = picking.sale_id.client_order_ref or "Not Set"
            grneladv = _delivery_note_last5(picking)
            grndate = _fmt_grn_date(picking.vc_departure_time)
    
            for move in picking.move_ids:
                product = move.product_id
                #line_number = product.product_tmpl_id.line_number
                line_number = move.sale_line_id.vc_line_item
    
                if not line_number:
                    raise UserError(_(
                        #"Missing Line Number on product '%s' in delivery order '%s'. "
                        #"ASN generation requires all products to have a Line Number."
                        "Missing Line Item on sale order line for product '%s' in delivery order '%s'. "
                        "ASN generation requires all stock moves to be linked to a sale order line with Line Item populated."
                    ) % (product.display_name, picking.name))
    
                # If no tracking, write one line with no batch/expiry
                if product.tracking == "none":
                    csv_writer.writerow([
                        pordnoent,                          # PORDNOENT
                        line_number,                        # PORDITM-GRN
                        move.quantity_done,                 # GRNADVISE
                        grneladv,                           # GRNELADV
                        "",                                 # GRNRELEASE (no batch)
                        REPORTDEST,                         # REPORTDEST
                        ONSITELOC,                          # ONSITELOC
                        "",                                 # GRNCOMMENT (no lot => no expiry)
                        grndate,                            # GRNDATE
                    ])
                    continue
    
                # Tracked: one row per move line (batch/lot)
                for move_line in move.move_line_ids:
                    lot = move_line.lot_id
                    batch_number = lot.name if lot else ""
                    # Pull Expiration Date from the lot/serial
                    expiry = lot.expiration_date if lot else False
                    grncomment = _fmt_expiry_date(expiry) if expiry else ""
    
                    csv_writer.writerow([
                        pordnoent,                          # PORDNOENT
                        line_number,                        # PORDITM-GRN
                        move_line.qty_done,                 # GRNADVISE
                        grneladv,                           # GRNELADV
                        batch_number,                       # GRNRELEASE
                        REPORTDEST,                         # REPORTDEST
                        ONSITELOC,                          # ONSITELOC
                        grncomment,                         # GRNCOMMENT (Shelf Life Expiry Date)
                        grndate,                            # GRNDATE (Delivery Date)
                    ])
    
        # Convert to Base64 to store as an attachment
        csv_data.seek(0)
        csv_content = base64.b64encode(csv_data.getvalue().encode())
    
        attachment = self.env["ir.attachment"].create({
            "name": file_name,
            "type": "binary",
            "datas": csv_content,
            "store_fname": file_name,
            "mimetype": "text/csv",
        })
    
        return {
            "type": "ir.actions.act_url",
            "url": f"/web/content/{attachment.id}?download=true",
            "target": "new",
            "nodestroy": False,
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
