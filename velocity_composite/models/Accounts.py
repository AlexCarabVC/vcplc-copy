from odoo import fields,models,api,_

class AccountMove(models.Model):
    _inherit = 'account.move'

    vc_picking_ids = fields.Many2many('stock.picking', string='Delivery Orders', compute='_compute_picking_ids', store=True, readonly=False)

    @api.depends('invoice_line_ids')
    def _compute_picking_ids(self):
        for invoice in self.filtered(lambda x: x.move_type == 'out_invoice'):
            stock_moves = invoice.invoice_line_ids._get_last_step_stock_moves()
            picking_ids = stock_moves.mapped('picking_id')
            invoice.vc_picking_ids = [(6,0,picking_ids.ids)]

    def get_packages(self):
        for record in self:
            sale_order = self.env['sale.order'].search([('name','=',record.invoice_origin)], limit=1)
            count = 0
            if sale_order and sale_order.picking_ids:
                picking = sale_order.picking_ids.filtered(lambda x: x.picking_type_id and x.picking_type_id.sequence_code == 'OUT')
                picking_name = [x.name.split('/')[-1] for x in picking] if picking else False
                return ', '.join(picking_name) if picking else False


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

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