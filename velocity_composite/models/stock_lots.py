from odoo import models, fields, api

class Lots(models.Model):
    _inherit = 'stock.lot'
    
    vc_remaining_life = fields.Float("Remaining Life(Mins)")
    vc_remaining_life_hrs = fields.Float("Remaining Life(Hrs", compute="_compute_remaining_life_hrs", store=True)
    vc_actual_life_hrs = fields.Float("Actual Life(Hrs)", compute="_compute_actual_life_hrs", store=True)
    vc_actual_life = fields.Float("Actual Life(Mins)")
    vc_show_life = fields.Boolean("Show Life Parameters", compute="_compute_show_life", store=True)
    
    @api.depends('vc_remaining_life')
    def _compute_remaining_life_hrs(self):
        for record in self:
            record.vc_remaining_life_hrs = record.vc_remaining_life / 60
            
    @api.depends('vc_actual_life')
    def _compute_actual_life_hrs(self):
        for record in self:
            record.vc_actual_life_hrs = record.vc_remaining_life / 60
    
    @api.depends('product_id')
    def _compute_show_life(self):
        for record in self:
            record.vc_show_life = record.product_id.vc_product_type_id.product_life
    
    @api.model
    def create(self, vals):
        rec = super(Lots, self).create(vals)
        if rec.product_id.vc_product_type_id and \
            rec.product_id.vc_product_type_id.product_tracking:
                rec.vc_actual_life = rec.product_id.vc_product_type_id.default_life
                rec.vc_remaining_life = rec.product_id.vc_product_type_id.default_life
        return rec
                