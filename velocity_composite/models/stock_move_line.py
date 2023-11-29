from odoo import models, fields, api, _
from odoo.exceptions import ValidationError

class StockMoves(models.Model):
    _inherit = 'stock.move.line'
    
    vc_total_hours = fields.Float("Time Deduction (Hrs)", readonly=False, compute="_compute_total_deduction", store=True)
    vc_total_time = fields.Float("Total Time(Mins)", compute="_compute_total_time", store=True)
    vc_required_process_time = fields.Boolean("Process time required", 
                                            compute="_compute_required_process_time", store=True)
    vc_total_lot_quantity = fields.Float("Total Lot Quantity", compute="_compute_available_quantity", store=True)
    
    @api.depends('product_id','product_id.vc_product_type_id')
    def _compute_required_process_time(self):
        for record in self:
            record.vc_required_process_time = record.product_id.vc_product_type_id.product_tracking


    @api.depends('vc_total_hours')
    def _compute_total_time(self):
        for record in self:
            record.vc_total_time = (record.vc_total_hours * 60)
    
    def _compute_ambient_time(self, recompute = False):
        for record in self:
            tracking_enabled = record.lot_id.product_id.vc_product_type_id.product_tracking
            does_reduce = record.location_id.usage != 'inventory' and (
                record.location_dest_id.vc_is_freezer or (
                not record.location_id.vc_is_freezer and
                bool(record.location_dest_id.usage == 'customer')))
            if record.lot_id and tracking_enabled and does_reduce and (recompute or not record.vc_total_hours):
                if record.location_dest_id.vc_is_freezer and record.location_id.vc_is_freezer:
                    record.vc_total_hours = 1
                else:
                    last_move = record.env['stock.move.line'].sudo().search(['&','&',
                                                                ('lot_id','=',record.lot_id.id),
                                                                ('state','=', 'done'),
                                                                '|',
                                                                ('location_id.vc_is_freezer','=',True),
                                                                ('location_id.usage','=','production')
                                                                ], limit = 1, order='id desc')
                    if last_move:
                        end_date = last_move.date
                        start_date = record.date
                        if last_move.picking_id:
                            start_date = record.picking_id.date_done or record.picking_id.scheduled_date
                            end_date = last_move.picking_id.date_done 
                        if start_date:
                            delta = start_date - end_date 
                            sec = delta.total_seconds()
                            record.vc_total_hours = sec / (60 * 60)
                    
    @api.depends('lot_id','location_id','location_dest_id')
    def _compute_total_deduction(self):
        self._compute_ambient_time()
        
    @api.onchange('lot_id','location_id','location_dest_id')
    def _onchange_lot_id(self):
        self._compute_ambient_time(recompute=True)
    
    def _action_done(self):
        lot_data = {}
        for record in self:
            if (record.location_usage == 'internal' and 
                record.location_dest_usage == 'internal' and 
                record.tracking == 'lot' and 
                (record.qty_done > (record.vc_total_lot_quantity + record.reserved_uom_qty))):
                raise ValidationError(_(f"Location '{record.location_id.name}' doesn't have sufficient stock for product '{record.product_id.display_name}'"))

            if (record.location_id.vc_is_freezer or record.location_dest_id.vc_is_freezer) and \
                (record.vc_required_process_time):
                if record.lot_id:
                    if record.lot_id.name in lot_data.keys():
                        lot_data[record.lot_id.name]['time'] += record.vc_total_time
                    else:    
                        lot_data[record.lot_id.name] = {'lot': record.lot_id, 'time': record.vc_total_time }
                elif record.lot_name:
                    if record.lot_name in lot_data.keys():
                        lot_data[record.lot_name]['time'] += record.vc_total_time
                    else:
                        lot_data[record.lot_name] = {'lot': False, 'time': record.vc_total_time }     
        res = super(StockMoves, self)._action_done() 
        for key in lot_data.keys():
            lot = lot_data[key]['lot']
            if not lot:
                lot = self.env['stock.lot'].sudo().search([('name','=',key)], limit=1)
            lot.vc_remaining_life -= lot_data[key]['time']
            for component in lot.vc_components:
                component.remaining_life -= (lot_data[key]['time'] / 60)
        return res
    
    @api.depends('lot_id','location_id')
    def _compute_available_quantity(self):
        for record in self:
            record.vc_total_lot_quantity = 0
            if record.lot_id and record.location_id:
                record.vc_total_lot_quantity = self.env['stock.quant']._get_available_quantity(product_id=record.product_id, location_id=record.location_id, lot_id=record.lot_id, strict=True)
                #sum(record.lot_id.quant_ids.filtered(lambda x: x.location_id.id == record.location_id.id).mapped('quantity'))