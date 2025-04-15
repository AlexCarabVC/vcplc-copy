from odoo import fields, models, api


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    effective_date = fields.Datetime(string="Effective Date", compute='get_effective_date', store=True)
    acknowledge_date = fields.Datetime(string="Acknowledged Date")

    @api.depends('move_ids.state')
    def get_effective_date(self):
        for line in self:
            effective_date = False
            last_done_move = self.env['stock.move'].search([
                ('purchase_line_id', '=', line.id),
                ('state', '=', 'done'),
                ('picking_id.picking_type_code', '=', 'incoming')
            ], order='date DESC', limit=1)
            if last_done_move:
                effective_date = last_done_move.date
            line.effective_date = effective_date

    acknowledge_date = fields.Datetime(string="Acknowledged Date")

    def _prepare_stock_move_vals(self, picking, price_unit, product_uom_qty, product_uom):
        values = super(PurchaseOrderLine, self)._prepare_stock_move_vals(picking, price_unit, product_uom_qty, product_uom)
        if self.acknowledge_date and self.acknowledge_date != self.date_planned:
            values['date'] = self.acknowledge_date
            values['date_deadline'] = self.acknowledge_date
        return values

    def write(self, values):
        res = super(PurchaseOrderLine, self).write(values)
        if values.get('acknowledge_date'):
            new_date = fields.Datetime.to_datetime(values['acknowledge_date'])
            self.filtered(lambda l: not l.display_type and l.acknowledge_date and l.acknowledge_date != l.date_planned)\
                ._update_move_date_deadline(new_date)
        return res
