from odoo import fields,models,api,_

class AccountMove(models.Model):
    _inherit = 'account.move'

    vc_picking_ids = fields.Many2many('stock.picking', string='Delivery Order Reference', compute='_compute_picking_ids', store=True, readonly=False)

    @api.depends('invoice_line_ids')
    def _compute_picking_ids(self):
        for invoice in self.filtered(lambda x: x.move_type == 'out_invoice'):
            stock_moves = invoice.invoice_line_ids._get_last_step_stock_moves()
            picking_ids = stock_moves.mapped('picking_id')
            invoice.vc_picking_ids = [(6,0,picking_ids.ids)]


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    vc_line_item = fields.Char('Line Item', store=True)

    def _get_last_step_stock_moves(self):
        stock_moves = self.env['stock.move']
        for line in self.filtered(lambda x: x.move_type == 'out_invoice'):
            quantity = line.quantity
            last_moves = line.mapped('sale_line_ids.move_ids').filtered(lambda x: x.state == 'done' and x.location_dest_id.usage == 'customer' and x.date < line.create_date).sorted(lambda m: (m.date, m.id), reverse=True)
            for move in last_moves:
                if quantity <= 0:
                    break
                if move.quantity_done <= quantity:
                    stock_moves += move
                    quantity -= move.quantity_done
        return stock_moves