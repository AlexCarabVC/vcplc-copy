from odoo import models, fields, api
from odoo.exceptions import ValidationError

class StockBatchPicking(models.Model):
    _inherit = 'stock.picking'
    
    vc_nest_id = fields.Many2one("velocity_composite.mrp_nest","Nest", copy=False)
    vc_picking_ready = fields.Boolean("Picking Ready", compute="_compute_picking_ready", store=True)
    
    @api.depends("move_ids.product_uom_qty", "move_ids.reserved_availability")
    def _compute_picking_ready(self):
        for record in self:
            record.vc_picking_ready = all(map(lambda x: x.reserved_availability >= x.product_uom_qty,record.move_ids))

    def _pre_action_done_hook(self):
        pickings_with_expired_lots = self._check_expired_lots()
        if pickings_with_expired_lots:
            raise ValidationError("Transfer contains expired Lot.")
        return super()._pre_action_done_hook()
