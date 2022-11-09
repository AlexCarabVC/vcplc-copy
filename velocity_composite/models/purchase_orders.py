from odoo import api, fields, models

class PurchaseOrderLines(models.Model):
    _inherit = 'purchase.order.line'
    
    vc_po_uom = fields.Many2one("uom.uom", "UoM (PO)",compute="_compute_vc_po_qty", readonly=False, store=True)
    vc_po_qty = fields.Float('PO Quantity')

    @api.depends('product_qty', 'product_uom')
    def _compute_vc_po_qty(self):
        for line in self:
            if line.product_id:
                params = {'order_id': line.order_id}
                seller = line.product_id._select_seller(
                    partner_id=line.partner_id,
                    quantity=line.product_qty,
                    date=line.order_id.date_order and line.order_id.date_order.date(),
                    uom_id=line.product_uom,
                    params=params)
                if seller and seller.vc_po_uom:
                    line.vc_po_uom = seller.vc_po_uom.id