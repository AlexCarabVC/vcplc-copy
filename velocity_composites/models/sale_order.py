from odoo import models, fields, api, _
from datetime import timedelta

class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def action_confirm(self):
        res = super(SaleOrder, self).action_confirm()
        
        self._compute_lead_time_for_lines()
        self._compute_earliest_delivery_date()

        return res

    def _compute_lead_time_for_lines(self):
        """
        Calculate the lead time (customer_lead) for each order line when the sale order is confirmed.
        Lead Time (customer_lead) = Delivery Date - Order Date
        """
        for order in self:
            for line in order.order_line:
                if line.delivery_date and order.date_order:
                    order_date = fields.Date.from_string(order.date_order)
                    delivery_date = fields.Date.from_string(line.delivery_date)
                    lead_time = (delivery_date - order_date).days
                    line.customer_lead = lead_time
                elif not line.delivery_date:
                    # Fall back to Odoo's default behavior if Delivery Date is not set
                    line.delivery_date = fields.Date.to_string(
                        fields.Date.from_string(order.date_order) + timedelta(days=line.customer_lead or 0)
                    )

    def _compute_earliest_delivery_date(self):
        for order in self:
            if order.order_line:
                earliest_date = min(order.order_line.mapped('delivery_date'))
                if earliest_date:
                    order.commitment_date = earliest_date 