from odoo import models, fields, api, _
from odoo.exceptions import ValidationError


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    delivery_date = fields.Date(string="Delivery Date", required=False)

    @api.onchange('delivery_date')
    def _onchange_delivery_date(self):
        if self.order_id.state not in ['draft', 'sent']:
            if self.delivery_date and self.order_id.date_order:
                order_date = fields.Date.from_string(self.order_id.date_order)
                delivery_date = fields.Date.from_string(self.delivery_date)
                lead_time = (delivery_date - order_date).days
                self.customer_lead = lead_time
            else:
                self.customer_lead = 0 
                
    def _prepare_procurement_values(self, group_id=False):
        values = super(SaleOrderLine, self)._prepare_procurement_values(group_id)
        
        if self.delivery_date:
            values.update({
                'date_planned': self.delivery_date
            })
        
        return values
