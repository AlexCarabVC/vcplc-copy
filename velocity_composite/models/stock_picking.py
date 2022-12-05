from odoo import models, fields, api

class StockBatchPicking(models.Model):
    _inherit = 'stock.picking'
    
    vc_nest_id = fields.Many2one("velocity_composite.mrp_nest","Nest", copy=False)
    
    def _action_done(self):
        res = super(StockBatchPicking, self)._action_done()
        for record in self:
            if record.vc_nest_id and record.vc_nest_id.state == 'Close':
                for lot in record.vc_nest_id.mapped('manufacturing_ids.lot_producing_id'):
                    if lot.vc_components:
                        remaining_life = []
                        expiration_life = {}
                        for component in lot.vc_components:
                            component.remaining_life = component.component_lot_id.vc_remaining_life_hrs
                            remaining_life.append(component.component_lot_id.vc_remaining_life)
                            expiration_life[component.component_lot_id.vc_actual_life] = component.component_lot_id
                        if remaining_life:
                            lot.vc_remaining_life = min(remaining_life)
                        if expiration_life:
                            min_expiration_life = min(expiration_life.keys())
                            lot.vc_actual_life = min_expiration_life
                            lot.expiration_date = expiration_life[min_expiration_life].expiration_date
        return res
    