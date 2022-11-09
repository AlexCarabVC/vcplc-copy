from odoo import api, fields, models, _


class SupplierInfo(models.Model):
    _inherit = "product.supplierinfo"

    vc_po_uom = fields.Many2one("uom.uom", "UoM (PO)")