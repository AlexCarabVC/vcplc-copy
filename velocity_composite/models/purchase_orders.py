from odoo import api, fields, models

class PurchaseOrderLines(models.Model):
    _inherit = 'purchase.order.line'
    
    vc_po_uom = fields.Many2one("uom.uom", "PO UoM")