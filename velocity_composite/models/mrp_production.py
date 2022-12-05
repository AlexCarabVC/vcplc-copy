from odoo import api, fields, models, _

class MRPProduction(models.Model):
    _inherit = 'mrp.production'
    
    vc_nest_id = fields.Many2one("velocity_composite.mrp_nest", "Nest", copy=False)
    vc_total_production_time = fields.Float("Total Production Time(Hrs)", copy=False)
    
    def action_generate_serial(self):
        res = super(MRPProduction, self).action_generate_serial()
        if self.lot_producing_id and self.product_id.vc_product_type_id.product_life:
            self.lot_producing_id.vc_actual_life = self.product_id.vc_product_type_id.default_life
            self.lot_producing_id.write({
                                    'vc_components': [(0,0,{
                                                        'actual_life': x.vc_actual_life_hrs,
                                                        'production_id': self.id,
                                                        'component_lot_id': x.id
                                                    }) for x in self.move_raw_ids.mapped('lot_ids')]
                                    })
        return res

    def get_ply_ref(self):
        self.ensure_one()
        ply_list = self.product_id.vc_ply_ids

        ply_ref = []
        part_number = []
        ply_ids = []
        if ply_list:
            for ply in ply_list.mapped('name.default_code'):
                ply_ref.append(ply.split('_')[0])
                if ply_ref:
                    part_number.append(ply.split('_')[1])
                if ply_ids:
                    ply_ids.append(ply.split('_')[2])
        ply_ref = set(ply_ref)
        part_number = set(part_number) if part_number else []
        ply_ids = set(ply_ids) if ply_ids else []

        return {
            'ply_ref': ply_ref,
            'part_number': part_number,
            'ply_ids': ply_ids,
        }

    