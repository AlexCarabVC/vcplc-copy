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
    
    def _check_exceeded_qty(self):
        exceeded_qty_pickings = self.move_ids.filtered(lambda m: m.product_uom_qty < m.quantity_done).picking_id
        return exceeded_qty_pickings

    def _check_quarantine_moves(self):
        quarantine_moves = self.move_line_ids.filtered(lambda m: m.location_id.vc_is_quarantine_location)
        return quarantine_moves

    def _pre_action_done_hook(self):
        pickings_with_expired_lots = self._check_expired_lots()
        if pickings_with_expired_lots and self.picking_type_code == 'outgoing':
            raise ValidationError("Transfer contains expired Lot.")
        pickings_with_exceeded_qty = self._check_exceeded_qty()
        if pickings_with_exceeded_qty:
            raise ValidationError("Booking quantity is more than ordered quantity.")
        pickings_with_quarantine_moves = self._check_quarantine_moves()
        if pickings_with_quarantine_moves and not self.env.user.has_group('velocity_composite.group_quarantine_release_user'):
            raise ValidationError("You are not allowed to do this transaction.")                      
        return super()._pre_action_done_hook()
