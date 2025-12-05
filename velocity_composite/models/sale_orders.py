from odoo import fields, models, api
from odoo.exceptions import ValidationError


class SaleOrders(models.Model):
    _inherit = 'sale.order'

    blanket_sale_id = fields.Many2one("velocity_composite.blanket_sale", "Blanket Sale", copy=False)

    @api.onchange('blanket_sale_id')
    def _onchange_blanket_sale(self):
        for record in self:
            if not record.partner_id:
                record.partner_id = record.blanket_sale_id.partner_id
                record.pricelist_id = record.blanket_sale_id.pricelist_id
                if record.blanket_sale_id:
                    record.company_id = record.blanket_sale_id.company_id

    @api.model
    def create(self, values):
        order = super(SaleOrders, self).create(values)
        order._check_blanket_sale_constraints()
        return order

    def write(self, values):
        res = super(SaleOrders, self).write(values)
        if 'order_line' in values:
            self._check_blanket_sale_constraints()
        return res

    def _check_blanket_sale_constraints(self):
        for order in self:
            if order.blanket_sale_id:
                for line in order.order_line:
                    if not line.product_id:
                        continue

                    blanket_order_line = order.blanket_sale_id.get_product_line(line.product_id)

                    if not blanket_order_line:
                        raise ValidationError(
                            "Product %s does not exist in the Blanket Sales Order. Please check and amend the order."
                            % (line.product_id.name or 'False')
                        )

                    # ✅ FIX APPLIED HERE: exclude cancelled, keep draft/sale/done
                    total_ordered_quantity = sum(
                        so_line.product_uom_qty
                        for so in order.search([
                            ('blanket_sale_id', '=', order.blanket_sale_id.id),
                            ('state', 'in', ['draft', 'sale', 'done'])
                        ])
                        for so_line in so.order_line
                        if so_line.product_id == line.product_id
                    )

                    if total_ordered_quantity > blanket_order_line.agreed_quantity:
                        raise ValidationError(
                            "The total quantity for product %s would exceed the agreed quantity in the Blanket Sales "
                            "Order. Please amend the quantity." % (line.product_id.name)
                        )

    def action_confirm(self):
        self._check_blanket_sale_constraints()
        return super(SaleOrders, self).action_confirm()


class SaleOrderLines(models.Model):
    _inherit = 'sale.order.line'

    blanket_sale_id = fields.Many2one(
        "velocity_composite.blanket_sale",
        "Blanket Sale",
        related="order_id.blanket_sale_id",
        store=True
    )

    vc_line_item = fields.Char('Line Item', compute='_compute_line_item', store=True)

    @api.onchange('product_uom_qty')
    def _onchange_product_uom_qty(self):
        for line in self:
            # Ensure the blanket sale and product are valid before proceeding
            if not line.blanket_sale_id or not line.product_id:
                return

            blanket_order_line = line.blanket_sale_id.get_product_line(line.product_id)

            # If the blanket order line is not found, provide a meaningful error
            if not blanket_order_line:
                raise ValidationError(
                    "Product %s does not exist in the Blanket Sales Order. Please check and amend the order."
                    % (line.product_id.name or 'False')
                )

            # ✅ FIX APPLIED HERE: exclude cancelled, keep draft/sale/done
            total_ordered_quantity = sum(
                so_line.product_uom_qty
                for so in line.order_id.search([
                    ('blanket_sale_id', '=', line.blanket_sale_id.id),
                    ('state', 'in', ['draft', 'sale', 'done'])
                ])
                for so_line in so.order_line
                if so_line.product_id == line.product_id
            )

            if total_ordered_quantity > blanket_order_line.agreed_quantity:
                raise ValidationError(
                    "The total quantity for product %s would exceed the agreed quantity in the Blanket Sales Order "
                    "after this change. Please amend the quantity." % (line.product_id.name)
                )

    @api.depends('product_id')
    def _compute_product_uom(self):
        for line in self:
            compute_uom = True
            if line.blanket_sale_id:
                blanket_order_line = line.blanket_sale_id.get_product_line(line.product_id)
                uom = blanket_order_line and blanket_order_line.product_uom_id or False
                if uom:
                    line.product_uom = uom
                    compute_uom = False

            if compute_uom:
                return super(SaleOrderLines, self)._compute_product_uom()

    @api.depends('product_id', 'product_uom', 'product_uom_qty')
    def _compute_price_unit(self):
        for record in self:
            compute_price = True
            if record.blanket_sale_id:
                blanket_order_line = record.blanket_sale_id.get_product_line(record.product_id)
                price = blanket_order_line and blanket_order_line.agreed_unit_price
                if price:
                    record.price_unit = price
                    compute_price = False

            if compute_price:
                return super(SaleOrderLines, self)._compute_price_unit()

    @api.depends('sequence', 'order_id', 'product_id.product_tmpl_id.line_number')
    def _compute_line_item(self):
        for order in self.mapped('order_id'):
            sequence_number = 1
            for line in order.order_line:
                if line.display_type:
                    line.vc_line_item = sequence_number
                elif line.product_id.product_tmpl_id.line_number:
                    line.vc_line_item = line.product_id.product_tmpl_id.line_number
                else:
                    line.vc_line_item = sequence_number
                sequence_number += 1
