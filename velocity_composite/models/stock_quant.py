from odoo import models, fields
from odoo.addons.web.controllers.export import CSVExport
from odoo.tools.misc import format_date
import base64
import logging

_logger = logging.getLogger(__name__)

LIST_OF_FIELDS_TO_EXPORT = [
    "product_id/vc_customer/display_name",
    "product_id/vc_platform/display_name",
    "product_id/project_id/name",
    "product_id/categ_id/name",
    "lot_id/name",
    "lot_id/create_date",
    "in_date",
    "product_id/display_name",
    "location_id/complete_name",
    "inventory_quantity_auto_apply",
    "reserved_quantity",
    "lot_id/vc_remaining_life",
    "lot_id/vc_components/component_lot_id",
    "lot_id/expiration_date",
    "lot_id/vc_components/expiration_date",
    "product_id/default_code",
    "product_id/bom_ids/bom_line_ids",
    "product_id/vc_customer_part_no",
    "value",
    "product_id/vc_roll_length",
    "product_id/vc_roll_width",
    "product_id/vc_roll_area",
    "lot_id/vc_quality_alert_id/display_name",
    "lot_id/vc_quality_alert_id/action_corrective",
    "lot_id/vc_quality_alert_id/x_studio_car_type",
    "lot_id/vc_quality_alert_id/x_studio_alert_category",
    "lot_id/vc_quality_alert_id/x_studio_vc_analysis_code",
    "lot_id/vc_quality_alert_id/reason_id",
    "lot_id/vc_quality_alert_id/x_studio_vc_total_affected_kits",
    "lot_id/vc_quality_alert_id/x_studio_liability",
]

COLUMNS_HEADERS = [
    "Product/Customer",
    "Product/Platform",
    "Product/Project",
    "Product Category",
    "Lot/Serial Number",
    "Lot/Serial Number/Created on",
    "Lot/Serial Number/Quants/Incoming Date",
    "Product",
    "Location",
    "Inventoried Quantity",
    "Reserved Quantity",
    "Lot/Serial Number/Remaining Life(Mins)",
    "Lot/Serial Number/Components/Component",
    "Lot/Serial Number/Expiration Date",
    "Lot/Serial Number/Components/Expiration Date",
    "Product/Internal Reference",
    "Product/Bill of Materials/BoM Lines",
    "Product/Customer Part Number",
    "Value",
    "Product/Roll Length",
    "Product/Roll Width",
    "Product/Roll Area",
    "Lot/Serial Number/QA Reference",
    "Lot/Serial Number/QA Reference/Corrective Action",
    "Lot/Serial Number/QA Reference/VC_CAR Type",
    "Lot/Serial Number/QA Reference/VC_Alert Category",
    "Lot/Serial Number/QA Reference/VC_Analysis Code",
    "Lot/Serial Number/QA Reference/VC_Root Cause",
    "Lot/Serial Number/QA Reference/VC_Total Affected Kits",
    "Lot/Serial Number/QA Reference/VC_Liability"
]


class StockQuant(models.Model):
    _inherit = "stock.quant"

    def _export_inventory_location_month_end_uk(self):
        """Generate month end inventory report for UK company."""
        return self._generate_month_end_inventory_report(company_ref="UK")

    def _export_inventory_location_month_end_us(self):
        """Generate month end inventory report for US company."""
        return self._generate_month_end_inventory_report(company_ref="US")

    def _generate_month_end_inventory_report(self, company_ref):
        """Generate month end inventory report for specified company.
        :param company_ref: Reference string to identify the company ('UK' or 'US').
        """
        company_dict = {
            "UK": self.sudo().env.ref("__export__.res_company_2_0ef5fe62"),
            "US": self.sudo().env.ref("__export__.res_company_3_1f149d8f")
        }
        company = company_dict.get(company_ref)

        if not company:
            _logger.error("Company with reference %s not found.", company_ref)
            return None

        model = self._name
        # Fetch stock quants for internal locations of the specified company
        stock_quants = self.env[model].sudo().search([
            ("location_id.usage", "=", "internal"),
            ("company_id", "=", company.id),
            ("active", "=", True)
        ])

        # Export data
        datas_to_export = stock_quants.export_data(LIST_OF_FIELDS_TO_EXPORT).get("datas", [])

        # Create object of CSVExport to format data
        CSVExportObj = CSVExport()
        format_data = CSVExportObj.from_data(fields=COLUMNS_HEADERS, rows=datas_to_export)

        # Base64 encode the CSV data
        encoded_csv = base64.b64encode(format_data)

        # Create attachment
        date_today = format_date(self.env, fields.Datetime.now())
        attachment = self.env["ir.attachment"].sudo().create({
            "name": "Month End Inventory Report(%s) - %s.csv" % (date_today, company_ref),
            "type": "binary",
            "datas": encoded_csv,
            "mimetype": "text/csv",
        })
        _logger.info("Month end inventory report generated for company %s Attachment ID: %s", company_ref,
                     attachment.id)
        email_template = self.env.ref("velocity_composite.email_template_inventory_month_end_report")
        email_template.sudo().with_context(company_name=company.name, date_today=date_today).send_mail(
            self.id if self.id else 0,
            force_send=True,
            email_values={
                "attachment_ids": [(4, attachment.id)]
            }
        )