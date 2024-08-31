from odoo import fields, models, api

class BlanketSaleOrder(models.Model):
    _name = 'velocity_composite.blanket_sale'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _description = 'Blanket Sale Order'
    _check_company_auto = True
    _rec_names_search = ['name', 'partner_id', 'phone', 'email']
    _order = 'name desc, id desc'
    
    name = fields.Char("Name", required=True, readonly=True, default='New')
    active = fields.Boolean(string='Active', default=True)
    state = fields.Selection([('draft','New'),('in_progress','In Progress'),('done','Done')], "state", default="draft", required=True)
    currency_id = fields.Many2one("res.currency", "Currency", default=lambda self: self.env.company.currency_id)
    partner_id = fields.Many2one("res.partner", "Contact", required=True)
    phone = fields.Char("Phone")
    email = fields.Char("Email")
    value = fields.Monetary("Value", currency_field="currency_id")
    start_date = fields.Datetime("Start Date")
    end_date = fields.Datetime("End Date")
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    order_line_ids = fields.One2many("velocity_composite.blanket_sale_line", "blanket_sale_id", "Order Lines")
    schedule_line_ids = fields.One2many("velocity_composite.order_schedule", "blanket_sale_id", "Schedule")
    sale_order_count = fields.Integer("Sale Order Count", compute="_compute_sale_orders")
    sale_order_lines_count = fields.Integer("Sale Order Count", compute="_compute_sale_lines_orders")
    pricelist_id = fields.Many2one("product.pricelist","Price List", required=True)
    customer_po = fields.Char("Customer PO")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals['name'] = self.env['ir.sequence'].next_by_code('velocity_composite.blanket_order')
        return super().create(vals_list)
    
    def _compute_sale_orders(self):
        for record in self:
            record.sale_order_count = self.env['sale.order'].sudo().search_count([('blanket_sale_id','=', record.id)])
    
    def _compute_sale_lines_orders(self):
        for record in self:
            record.sale_order_lines_count = self.env['sale.order.line'].sudo().search_count([('order_id.blanket_sale_id','=', record.id)])
    
    def get_product_line(self, product_id):
        self.ensure_one()
        blanker_order_line = self.order_line_ids.filtered(lambda x : x.product_id.id == product_id.id)
        return blanker_order_line and blanker_order_line[0] or False
        
    @api.onchange("pricelist_id")
    def _onchange_pricelist(self):
        for record in self:
            if record.pricelist_id:
                record.currency_id = record.pricelist_id.currency_id
    
                        
class BlanketSaleOrderLines(models.Model):
    _name = 'velocity_composite.blanket_sale_line'
    _description = 'Blanket Sale Order Lines'
    _order = 'sequence, id desc'
    
    def _default_product_uom(self):
        return self.product_id.uom_id
    
    blanket_sale_id = fields.Many2one("velocity_composite.blanket_sale", "Blanket Sale Id")
    currency_id = fields.Many2one("res.currency", "Currency", related="blanket_sale_id.currency_id", store=True)
    product_id = fields.Many2one("product.product","Product", required=True)
    agreed_unit_price = fields.Monetary("Agreed Unit Price", required=True, currency_field="currency_id")
    agreed_quantity = fields.Float("Quantity Agreed", required=True, default=1)
    product_uom_id = fields.Many2one("uom.uom", required=True, default=_default_product_uom)
    quantity_clip_rate = fields.Float("Quantity Clip Rate", compute="_compute_clip_rate")
    price_clip_rate = fields.Float("Price Clip Rate", compute="_compute_clip_rate")
    quantity_order_till_date = fields.Float("Quantity Ordered Till Date", compute="_compute_quantity_ordered")
    balance_quantity = fields.Float("Balance Quantity", compute="_compute_balance_quantity")
    percentage_done = fields.Float("Percentage Achieved", compute="_compute_percentage_done")
    sequence = fields.Integer("Sequence", default=1)
    company_id = fields.Many2one('res.company', related="blanket_sale_id.company_id", store=True)
    line_item = fields.Integer('Line Item', compute='_compute_line_item')
    
    @api.onchange('product_id', 'agreed_quantity')
    def _onchange_product_id(self):
        for record in self:
            record.product_uom_id = record.product_id and record.product_id.uom_id or False
            if record.blanket_sale_id.pricelist_id and record.product_id:
                record.agreed_unit_price = record.blanket_sale_id.pricelist_id._get_product_price(record.product_id, record.agreed_quantity)
    
            
    def _compute_quantity_ordered(self):
        for record in self:
            record.quantity_order_till_date = sum(map(lambda x: x.product_uom._compute_quantity(x.product_uom_qty, record.product_uom_id), 
                                                        self.env['sale.order.line'].sudo().search([
                                                            ('blanket_sale_id', '=', record.blanket_sale_id.id),
                                                            ('product_id','=', record.product_id.id),
                                                            ('state','in',['sale','done'])])))
                                                  
    def _compute_balance_quantity(self):
        for record in self:
            record.balance_quantity = record.agreed_quantity - record.quantity_order_till_date
    
    def _compute_percentage_done(self):
        for record in self:
            if record.agreed_quantity > 0:
                record.percentage_done = record.quantity_order_till_date and (record.quantity_order_till_date / record.agreed_quantity) * 100
            else:
                record.percentage_done = 0

    def _clip_rate(self, value):
        start = self.blanket_sale_id.start_date
        today = fields.datetime.now()
        end = self.blanket_sale_id.end_date
        return (value * (today - start).days)/((end - start).days or 1) 
          
    @api.depends('agreed_quantity', 'agreed_unit_price', 'blanket_sale_id.start_date', 'blanket_sale_id.end_date')
    def _compute_clip_rate(self):
        for record in self:
            record.quantity_clip_rate = 0
            record.price_clip_rate = 0
            if record.blanket_sale_id.start_date and record.blanket_sale_id.end_date:
                record.quantity_clip_rate = record._clip_rate(record.agreed_quantity)
                record.price_clip_rate = record._clip_rate(record.agreed_unit_price)
    
    @api.depends('sequence', 'blanket_sale_id')
    def _compute_line_item(self):
        for order in self.mapped('blanket_sale_id'):
            sequence_number = 1
            for line in order.order_line_ids:
                line.line_item = sequence_number
                sequence_number += 1
    
class BlanketSaleOrderSchedule(models.Model):
    _name = 'velocity_composite.order_schedule'
    _description = 'Schedule for Blanket Order'
    
    delivery_date = fields.Date("Date of Delivery", required=True)
    product_id = fields.Many2one("product.product","Product", required=True)
    qty_to_delivered = fields.Float("Quantity to deliver", required=True)
    blanket_sale_id = fields.Many2one("velocity_composite.blanket_sale", "Blanket Sale Id")
    company_id = fields.Many2one('res.company', related="blanket_sale_id.company_id", store=True)
    