from odoo import models, fields, api

class StockBatchPicking(models.Model):
    _inherit = 'stock.picking'
    
    vc_nest_id = fields.Many2one("velocity_composite.mrp_nest","Nest")
    
    def _action_done(self):
        for record in self:
            if record.vc_nest_id:
                record.vc_nest_id.return_picking(record)
        return super(StockBatchPicking, self)._action_done()