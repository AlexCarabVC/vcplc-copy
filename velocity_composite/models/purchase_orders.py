from odoo import api, fields, models

class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'
    
    vc_revision = fields.Char('Revision')


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    vc_line_item = fields.Char('Line Item', compute='_compute_line_item', store=True)

    @api.depends('sequence', 'order_id', 'product_id.product_tmpl_id.line_number')
    def _compute_line_item(self):
        for order in self.mapped('order_id'):
            sequence_number = 1
            for line in sorted(order.order_line, key=lambda l: l.sequence):
                if line.display_type:
                    line.vc_line_item = sequence_number
                elif line.product_id.product_tmpl_id.line_number:
                    line.vc_line_item = line.product_id.product_tmpl_id.line_number
                else:
                    line.vc_line_item = sequence_number
                sequence_number += 1  

    def _prepare_account_move_line(self, move=False):
        res = super(PurchaseOrderLine, self)._prepare_account_move_line(move=move)
        res.update({
            'vc_line_item': self.vc_line_item,
        })
        return res
