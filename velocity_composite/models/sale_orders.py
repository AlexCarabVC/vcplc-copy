from odoo import fields, models, api
from odoo.exceptions import UserError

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

    def action_confirm(self):
        for order in self:
            if order.blanket_sale_id:
                for line in order.order_line:
                    blanket_order_line = order.blanket_sale_id.get_product_line(line.product_id)
                    
                    if not blanket_order_line:
                        raise UserError(
                            "Product %s does not exist in the Blanket Sales Order. Please check and amend the order." % (line.product_id.name)
                        )
                    total_quantity_after_so = blanket_order_line.quantity_order_till_date + line.product_uom_qty
                        
                    if total_quantity_after_so > blanket_order_line.agreed_quantity:
                        raise UserError(
                            "The total quantity for product %s would exceed the agreed quantity in the Blanket Sales Order after confirming this order. Please amend the quantity." % (line.product_id.name)
                        )
                    
        return super(SaleOrders, self).action_confirm()

class SaleOrderLines(models.Model):
    _inherit = 'sale.order.line'
    
    blanket_sale_id = fields.Many2one("velocity_composite.blanket_sale", "Blanket Sale", related="order_id.blanket_sale_id", store=True)
    vc_line_item = fields.Integer('Line Item', compute='_compute_line_item')
    
    @api.depends('product_id')
    def _compute_product_uom(self):
        for line in self:
            compute_uom = True
            if line.blanket_sale_id:
                blanker_order_line = line.blanket_sale_id.get_product_line(line.product_id)
                uom = blanker_order_line and blanker_order_line.product_uom_id or False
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
                blanker_order_line = record.blanket_sale_id.get_product_line(record.product_id)
                price = blanker_order_line and blanker_order_line.agreed_unit_price
                if price:
                    record.price_unit = price
                    compute_price = False
                    
            if compute_price:
                return super(SaleOrderLines, self)._compute_price_unit()
            
    @api.depends('sequence', 'order_id')
    def _compute_line_item(self):
        for order in self.mapped('order_id'):
            sequence_number = 1
            for line in order.order_line:
                if line.display_type:
                    line.vc_line_item = sequence_number
                else:
                    line.vc_line_item = sequence_number
                    sequence_number += 1
            
                    