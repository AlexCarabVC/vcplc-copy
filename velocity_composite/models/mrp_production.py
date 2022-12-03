from odoo import api, fields, models, _

class MRPProduction(models.Model):
    _inherit = 'mrp.production'
    
    vc_nest_id = fields.Many2one("velocity_composite.mrp_nest", "Nest", copy=False)
    vc_total_production_time = fields.Float("Total Production Time(Hrs)", copy=False)
    
    def action_generate_serial(self):
        res = super(MRPProduction, self).action_generate_serial()
        if self.lot_producing_id and self.product_id.vc_product_type_id.product_life:
            self.lot_producing_id.vc_actual_life = self.product_id.vc_product_type_id.default_life
            self.lot_producing_id.vc_remaining_life = min(self.move_raw_ids.lot_ids.mapped('vc_remaining_life')) - (self.vc_total_production_time * 60)
            self.lot_producing_id.write({
                                    'vc_components': [(0,0,{
                                                        'remaining_life': x.vc_remaining_life_hrs,
                                                        'actual_life': x.vc_actual_life_hrs,
                                                        'production_id': self.id
                                                    }) for x in self.move_raw_ids.mapped('lot_ids')]
                                    })
        return 

    
    