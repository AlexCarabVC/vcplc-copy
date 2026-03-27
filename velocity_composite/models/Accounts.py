import base64
import io
import re
import unicodedata
import zipfile

from odoo import fields, models, api, _
from odoo.exceptions import UserError


class AccountMove(models.Model):
    _inherit = 'account.move'

    vc_picking_ids = fields.Many2many(
        'stock.picking',
        string='Delivery Order Reference',
        compute='_compute_picking_ids',
        store=True,
        readonly=False
    )

    @api.depends('invoice_line_ids')
    def _compute_picking_ids(self):
        for invoice in self.filtered(lambda x: x.move_type == 'out_invoice'):
            stock_moves = invoice.invoice_line_ids._get_last_step_stock_moves()
            picking_ids = stock_moves.mapped('picking_id')
            invoice.vc_picking_ids = [(6, 0, picking_ids.ids)]

    def _safe_filename_part(self, value, fallback="Unknown"):
        value = value or fallback
        value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
        value = re.sub(r'[\\/*?:"<>|]', "_", value)
        value = re.sub(r"\s+", " ", value).strip()
        value = value.strip("._- ")
        return value or fallback

    def _get_invoice_report(self, invoice):
        partner_name = (
            invoice.commercial_partner_id.name
            or invoice.partner_id.name
            or ""
        ).lower().strip()

        if partner_name == "hamble aerostructures ltd":
            report = self.env["ir.actions.report"]._get_report_from_name(
                "account.report_invoice_with_payments_copy_2"
            )
            if report:
                return report

        report = self.env.ref("account.account_invoices", raise_if_not_found=False)
        if not report:
            report = self.env["ir.actions.report"]._get_report_from_name("account.report_invoice")
        if not report:
            report = self.env["ir.actions.report"]._get_report_from_name("account.report_invoice_with_payments")
        if not report:
            raise UserError(_("Could not find the standard invoice PDF report."))
        return report

    def action_download_individual_invoice_pdfs(self):
        invoices = self.filtered(lambda m: m.move_type == "out_invoice" and m.state == "posted")
        if not invoices:
            raise UserError(_("Please select at least one posted customer invoice."))

        zip_buffer = io.BytesIO()
        used_names = set()

        with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
            for invoice in invoices:
                report = self._get_invoice_report(invoice)
                pdf_content, _ = report._render_qweb_pdf(report.report_name, res_ids=[invoice.id])

                invoice_number = invoice.name if invoice.name and invoice.name != "/" else "Invoice_%s" % invoice.id
                customer_name = invoice.commercial_partner_id.name or invoice.partner_id.name or "Customer"

                invoice_number = self._safe_filename_part(invoice_number, fallback="Invoice_%s" % invoice.id)
                customer_name = self._safe_filename_part(customer_name, fallback="Customer")

                filename = "%s_%s.pdf" % (invoice_number, customer_name)

                if filename in used_names:
                    base = "%s_%s" % (invoice_number, customer_name)
                    i = 2
                    while "%s_%s.pdf" % (base, i) in used_names:
                        i += 1
                    filename = "%s_%s.pdf" % (base, i)

                used_names.add(filename)
                zip_file.writestr(filename, pdf_content)

        zip_buffer.seek(0)

        attachment = self.env["ir.attachment"].create({
            "name": "Invoices.zip",
            "type": "binary",
            "datas": base64.b64encode(zip_buffer.read()),
            "mimetype": "application/zip",
            "res_model": "account.move",
            "res_id": invoices[0].id,
        })

        return {
            "type": "ir.actions.act_url",
            "url": "/web/content/%s?download=true" % attachment.id,
            "target": "self",
        }


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    vc_line_item = fields.Char('Line Item', store=True)

    def _get_last_step_stock_moves(self):
        stock_moves = self.env['stock.move']
        for line in self.filtered(lambda x: x.move_type == 'out_invoice'):
            quantity = line.quantity
            last_moves = line.mapped('sale_line_ids.move_ids').filtered(
                lambda x: x.state == 'done'
                and x.location_dest_id.usage == 'customer'
                and x.date < line.create_date
            ).sorted(lambda m: (m.date, m.id), reverse=True)
            for move in last_moves:
                if quantity <= 0:
                    break
                if move.quantity_done <= quantity:
                    stock_moves += move
                    quantity -= move.quantity_done
        return stock_moves
