from datetime import timedelta
from odoo import models, fields, api

class LotTracker(models.Model):
    _name = 'velocity_composite.lot_tracker'
    _description = 'Lot Tracker'
    
    lot_id = fields.Many2one("stock.lot", "Lot", ondelete="restrict")
    component_lot_id = fields.Many2one("stock.lot","Component", ondelete="restrict")
    remaining_life = fields.Float("Remaning Life(Hrs)")
    actual_life = fields.Float("Actual Life(Hrs)")
    production_id = fields.Many2one("mrp.production","Production Order")
    expiration_date = fields.Datetime("Expiration Date")
    
class Lots(models.Model):
    _inherit = 'stock.lot'
    
    vc_remaining_life = fields.Float("Remaining Life(Mins)")
    vc_remaining_life_hrs = fields.Float("Ambient Expiry(Hrs)", compute="_compute_remaining_life_hrs", store=True)
    vc_actual_life_hrs = fields.Float("-18 Exipry(Hr)", compute="_compute_actual_life_hrs", store=True)
    vc_actual_life = fields.Float("Actual Life(Mins)")
    vc_show_life = fields.Boolean("Show Life Parameters", compute="_compute_show_life", store=True)
    vc_components = fields.One2many("velocity_composite.lot_tracker", "lot_id", "Components")
    vc_thaw_time = fields.Float("Thaw Time", tracking="1")
    vc_current_remaining_life_hrs = fields.Float("Current Ambient Expiry(Hrs)")
    
    @api.depends('vc_remaining_life')
    def _compute_remaining_life_hrs(self):
        for record in self:
            record.vc_remaining_life_hrs = record.vc_remaining_life / 60
            
    @api.depends('vc_actual_life')
    def _compute_actual_life_hrs(self):
        for record in self:
            record.vc_actual_life_hrs = record.vc_actual_life / 60
    
    @api.depends('product_id')
    def _compute_show_life(self):
        for record in self:
            record.vc_show_life = record.product_id.vc_product_type_id.product_life
    
    def action_refresh_remaining_life(self):
        lot_data = bool(self) and self or self.env['stock.lot'].sudo().search([])
        quants = self.env['stock.quant'].sudo().search([('lot_id','in', lot_data.ids),
                                                        ('quantity', '>', 0),
                                                        ('lot_id.product_id.vc_product_type_id.product_tracking','=',True)])
        lots = {}
        for record in lot_data:
            record.vc_current_remaining_life_hrs = record.vc_remaining_life_hrs
            lots[record.id] = record
            
        for quant in quants:
            if not quant.location_id.vc_is_freezer and quant.location_id.usage == 'internal':
                last_move = self.env['stock.move.line'].sudo().search(['&','&',
                                                             ('lot_id','=', quant.lot_id.id),
                                                             ('state','=', 'done'),
                                                             '|',
                                                             ('location_id.vc_is_freezer','=',True),
                                                             ('location_id.usage','=','production')
                                                             ], limit = 1, order='id desc')
                if last_move:
                    end_date = last_move.date
                    if last_move.picking_id:
                        end_date = last_move.picking_id.date_done 
                    start_date = fields.datetime.now()
                    delta = start_date - end_date 
                    sec = delta.total_seconds()
                    lots[quant.lot_id.id].vc_current_remaining_life_hrs = lots[quant.lot_id.id].vc_remaining_life_hrs - (sec / (60 * 60))
                
                
                     
                
                
    
    @api.model
    def create(self, vals):
        rec = super(Lots, self).create(vals)
        if rec.product_id.vc_product_type_id and \
            rec.product_id.vc_product_type_id.product_tracking:
                rec.vc_actual_life = vals.get('vc_actual_life', rec.product_id.vc_product_type_id.default_life)
                rec.vc_remaining_life = vals.get('vc_remaining_life', rec.product_id.vc_product_type_id.default_life)
                rec.expiration_date = vals.get('expiration_date', fields.datetime.now() + timedelta(minutes=rec.vc_actual_life))
        return rec

    
