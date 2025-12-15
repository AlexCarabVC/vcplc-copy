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
