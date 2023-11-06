from odoo import fields, models, api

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
            
                    