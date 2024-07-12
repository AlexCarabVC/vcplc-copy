from odoo import api, fields, models

class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'
    
    vc_revision = fields.Char('Revision')


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    vc_line_item = fields.Integer('Line Item', compute='_compute_line_item')

    @api.depends('sequence', 'order_id')
    def _compute_line_item(self):
        for order in self.mapped('order_id'):
            sequence_number = 1
            for lines in order.order_line:
                if lines.display_type:
                    lines.vc_line_item = sequence_number
                    sequence_number += 0
                else:
                    lines.vc_line_item = sequence_number
                    sequence_number += 1

    def _prepare_account_move_line(self, move=False):
        res = super(PurchaseOrderLine, self)._prepare_account_move_line(move=move)
        res.update({
            'vc_line_item': self.vc_line_item,
        })
        return res
