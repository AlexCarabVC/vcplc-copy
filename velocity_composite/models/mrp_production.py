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
                                                        'expiration_date': x.expiration_date,
                                                        'component_lot_id': x.id
                                                    }) for x in self.move_raw_ids.mapped('lot_ids')]
                                    })
        return res

    def get_ply_ref(self):
        self.ensure_one()
        ply_list = self.product_id.vc_ply_ids
        
        dic = {}
        ply_ref = []
        part_number = []
        ply_ids = []
        if ply_list:
            for ply in ply_list:
                dic[ply.name.default_code] = int(ply.sequence)
            sorted_dict = dict(sorted(dic.items(), key=lambda x: x[1]))
            sorted_ply = list(sorted_dict.keys())        
            for ply in sorted_ply.mapped('name.default_code'):
                new_list = ply.split('_')
                if new_list and len(new_list) >=1:
                    ply_ref.append(new_list[0][0:3])
                if new_list and len(new_list) >= 2:
                    part_number.append(new_list[1])
                if new_list and len(new_list) >= 3:
                    ply_ids.append(new_list[2])
        ply_ref = set(list(filter(None,ply_ref)))
        part_number = set(list(filter(None,part_number)))
        ply_ids = list(filter(None,ply_ids))

        return {
            'ply_ref': ply_ref,
            'part_number': part_number,
            'ply_ids': ply_ids,
        }