from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
from itertools import groupby
class NestComponents(models.Model):
    _name = 'velocity_composite.mrp_nest_lines'
    _description = 'Nest Components'
    
    product_id = fields.Many2one('product.product','Product', compute="_compute_product_id", store=True)
    stock_move = fields.Many2many("stock.move", string="Move")
    qty_to_consume = fields.Float("Quantity To Consume", compute="_compute_qty_to_consume", store=True)
    qty_consumed = fields.Float("Quantity Consumed")
    product_uom = fields.Many2one("uom.uom","Product UoM", related="product_id.uom_id")
    qty_ratio = fields.Float("Quantity Ratio", compute="_compute_qty_ratio", store=True)
    nest_id = fields.Many2one("velocity_composite.mrp_nest", "Nest")
    
    @api.depends('stock_move')
    def _compute_product_id(self):
        for record in self:
            record.product_id = False
            if record.stock_move:
                record.product_id = record.stock_move[-1].product_id
    
    @api.depends('stock_move')
    def _compute_qty_to_consume(self):
        for record in self:
            record.qty_to_consume = 0
            if record.stock_move:
                record.qty_to_consume = sum(record.stock_move.mapped('product_uom_qty'))
                
    
    @api.depends('qty_to_consume', 'qty_consumed')
    def _compute_qty_ratio(self):
        for record in self:
            record.qty_ratio = (record.qty_consumed or record.qty_to_consume)/ (record.qty_to_consume or 1) 

    
    
class MRPNest(models.Model):
    _name = 'velocity_composite.mrp_nest'
    _description = 'Nest'
    
    name = fields.Char("Name", required=True, readonly=True, default=lambda self: self.env['ir.sequence'].next_by_code('velocity_composite.mrp_nest'))
    product_id = fields.Many2one("product.product","Product", required=True)
    manufacturing_ids = fields.One2many("mrp.production","vc_nest_id","Manfacturing Orders")
    component_ids = fields.One2many("velocity_composite.mrp_nest_lines","nest_id","Components")
    state = fields.Selection([('Draft', 'Draft'), ('Confirmed','Confirmed'),('Close','Close')], default="Draft")
    manufacturing_order_count = fields.Integer("Manfacturing Order Count", compute="_compute_manufacturing_count")
    batch_transfer_count = fields.Integer("Batch tranfer Count", compute="_compute_batch_transfer_count")
    total_production_time = fields.Float("Total Production time(Hrs)")
    
    def _compute_batch_transfer_count(self):
        for record in self:
            record.batch_transfer_count = self.env['stock.picking.batch'].sudo().search_count([('vc_nest_id','=',record.id)])
    
    def _compute_manufacturing_count(self):
        for record in self:
            record.manufacturing_order_count = len(record.manufacturing_ids)
            
    def button_add_manufacturing_orders(self):
        return {
            'name': 'Order Selection',
            'type': 'ir.actions.act_window',
            'view_type': 'form',
            'view_mode': 'form',
            'res_model': 'velocity_composite.mrp_order_selection',
            'context': {'default_nest_id': self.id},
            'target': 'new'
        }
    
    def button_reset(self):
        self.manufacturing_ids.write({'vc_nest_id': False})
        self.component_ids = False
        batches = self.env['stock.picking.batch'].sudo().search([('vc_nest_id','=',self.id)])
        batches.unlink()
        self.state = 'Draft'
            
    def button_confirm(self):
        key = (lambda x : x.product_id.id)
        for key, group in groupby(sorted(self.manufacturing_ids.mapped('move_raw_ids'), key=key), key=key):
            moves = self.env['stock.move'].concat(*list(group))
            self.env['velocity_composite.mrp_nest_lines'].sudo().create({
                'stock_move': [(6,0, moves.ids)],
                'nest_id': self.id
            })
        transfers = self.manufacturing_ids.picking_ids.ids
        self.env['stock.picking.batch'].sudo().create({
            'picking_ids': [(6,0,transfers)],
            'vc_nest_id': self.id
        })
        self.state = 'Confirmed'
        
    def button_close(self):
        for record in self.mapped('component_ids'):
            for move in record.stock_move:
                move.quantity_done = record.qty_to_consume * record.qty_ratio
            
        for mo in self.manufacturing_ids:
            mo.vc_total_production_time = self.total_production_time
            mo.action_generate_serial()
            mo.button_mark_done()
        
        self.state = 'Close'
        
    def unlink(self):
        for record in self:
            if record.state == 'Confirmed':
                raise ValidationError("Cannot delete Confirmed Nest!")
        return super(MRPNest, self).unlink()
    