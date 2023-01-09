from collections import defaultdict
from datetime import timedelta
from operator import itemgetter

from odoo import _, api, Command, fields, models
from odoo.exceptions import UserError
from odoo.osv import expression
from odoo.tools.float_utils import float_compare, float_is_zero, float_round
from odoo.tools.misc import clean_context, OrderedSet, groupby

class StockMoves(models.Model):
    _inherit = 'stock.move'
    
    def _set_quantity_done_prepare_vals(self, qty):
        res = super(StockMoves, self)._set_quantity_done_prepare_vals(qty)
        for move_line in res:
            if move_line[0] == 0 and self.product_id.tracking != 'none' and not move_line[2].get('lot_id') and self.raw_material_production_id and self.raw_material_production_id.vc_nest_id:
                stock_allocation_lots = self.env['velocity_composite.nest_serial_allocation'].sudo().search([
                                                    ('product_id','=',move_line[2]['product_id']),
                                                    ('production_id','=', self.raw_material_production_id.id)]).mapped('lot_ids')
                available_quantity = {}
                for lot in stock_allocation_lots:
                    available_quantity[lot] = self.env['stock.quant']._get_available_quantity(product_id = self.product_id, location_id = self.location_id, lot_id = lot, strict=True)
                sorted_available_quantity = sorted(available_quantity.items(), key=lambda x:x[1])
                for lot, quantity in sorted_available_quantity:
                    if quantity > 0 and move_line[2]['qty_done'] > 0:
                        required_qty = move_line[2]['qty_done']
                        if quantity >= required_qty:
                            need = required_qty
                        else:
                            need = quantity
                        self._update_reserved_quantity(need, quantity, self.location_id, lot)
                        move_line[2]['qty_done'] -= need
        return super(StockMoves, self)._set_quantity_done_prepare_vals(qty)    
        
    def _action_assign(self, force_qty=False):
        """ Reserve stock moves by creating their stock move lines. A stock move is
        considered reserved once the sum of `reserved_qty` for all its move lines is
        equal to its `product_qty`. If it is less, the stock move is considered
        partially available.
        """
        if self.raw_material_production_id and self.raw_material_production_id.vc_nest_id:
            def _get_available_move_lines(move):
                move_lines_in = move.move_orig_ids.filtered(lambda m: m.state == 'done').mapped('move_line_ids')
                stock_allocation = self.env['velocity_composite.nest_serial_allocation'].sudo().search([
                                                    ('product_id','=',move.product_id.id),
                                                    ('production_id','=', move.raw_material_production_id.id)]).mapped('lot_ids.id')
            
                def _keys_in_groupby(ml):
                    return (ml.location_dest_id, ml.lot_id, ml.result_package_id, ml.owner_id)

                grouped_move_lines_in = {}
                for k, g in groupby(move_lines_in, key=_keys_in_groupby):
                    qty_done = 0
                    for ml in g:
                        qty_done += ml.product_uom_id._compute_quantity(ml.qty_done, ml.product_id.uom_id)
                    grouped_move_lines_in[k] = qty_done
                move_lines_out_done = (move.move_orig_ids.mapped('move_dest_ids') - move)\
                    .filtered(lambda m: m.state in ['done'])\
                    .mapped('move_line_ids')
                # As we defer the write on the stock.move's state at the end of the loop, there
                # could be moves to consider in what our siblings already took.
                moves_out_siblings = move.move_orig_ids.mapped('move_dest_ids') - move
                moves_out_siblings_to_consider = moves_out_siblings & (StockMove.browse(assigned_moves_ids) + StockMove.browse(partially_available_moves_ids))
                reserved_moves_out_siblings = moves_out_siblings.filtered(lambda m: m.state in ['partially_available', 'assigned'])
                move_lines_out_reserved = (reserved_moves_out_siblings | moves_out_siblings_to_consider).mapped('move_line_ids')

                def _keys_out_groupby(ml):
                    return (ml.location_id, ml.lot_id, ml.package_id, ml.owner_id)

                grouped_move_lines_out = {}
                for k, g in groupby(move_lines_out_done, key=_keys_out_groupby):
                    qty_done = 0
                    for ml in g:
                        qty_done += ml.product_uom_id._compute_quantity(ml.qty_done, ml.product_id.uom_id)
                    grouped_move_lines_out[k] = qty_done
                for k, g in groupby(move_lines_out_reserved, key=_keys_out_groupby):
                    grouped_move_lines_out[k] = sum(self.env['stock.move.line'].concat(*g).mapped('reserved_qty'))
                _available_move_lines = {key: grouped_move_lines_in[key] - grouped_move_lines_out.get(key, 0) for key in grouped_move_lines_in}
                _available_move_lines = dict(sorted(_available_move_lines.items(), key=lambda x:x[1]))
                available_move_lines = {}
                for key, value in _available_move_lines.items():
                    if (not key[1]) or (key[1].id in stock_allocation):
                        available_move_lines[key] = value
                # pop key if the quantity available amount to 0
                rounding = move.product_id.uom_id.rounding
                return dict((k, v) for k, v in available_move_lines.items() if float_compare(v, 0, precision_rounding=rounding) > 0)

            StockMove = self.env['stock.move']
            assigned_moves_ids = OrderedSet()
            partially_available_moves_ids = OrderedSet()
            # Read the `reserved_availability` field of the moves out of the loop to prevent unwanted
            # cache invalidation when actually reserving the move.
            reserved_availability = {move: move.reserved_availability for move in self}
            roundings = {move: move.product_id.uom_id.rounding for move in self}
            move_line_vals_list = []
            # Once the quantities are assigned, we want to find a better destination location thanks
            # to the putaway rules. This redirection will be applied on moves of `moves_to_redirect`.
            moves_to_redirect = OrderedSet()
            moves_to_assign = self
            if not force_qty:
                moves_to_assign = self.filtered(lambda m: m.state in ['confirmed', 'waiting', 'partially_available'])
            for move in moves_to_assign:
                rounding = roundings[move]
                if not force_qty:
                    missing_reserved_uom_quantity = move.product_uom_qty
                else:
                    missing_reserved_uom_quantity = force_qty
                missing_reserved_uom_quantity -= reserved_availability[move]
                missing_reserved_quantity = move.product_uom._compute_quantity(missing_reserved_uom_quantity, move.product_id.uom_id, rounding_method='HALF-UP')
                if move._should_bypass_reservation():
                    # create the move line(s) but do not impact quants
                    if move.move_orig_ids:
                        available_move_lines = _get_available_move_lines(move)
                        for (location_id, lot_id, package_id, owner_id), quantity in available_move_lines.items():
                            qty_added = min(missing_reserved_quantity, quantity)
                            move_line_vals = move._prepare_move_line_vals(qty_added)
                            move_line_vals.update({
                                'location_id': location_id.id,
                                'lot_id': lot_id.id,
                                'lot_name': lot_id.name,
                                'owner_id': owner_id.id,
                            })
                            move_line_vals_list.append(move_line_vals)
                            missing_reserved_quantity -= qty_added
                            if float_is_zero(missing_reserved_quantity, precision_rounding=move.product_id.uom_id.rounding):
                                break

                    if missing_reserved_quantity and move.product_id.tracking == 'serial' and (move.picking_type_id.use_create_lots or move.picking_type_id.use_existing_lots):
                        for i in range(0, int(missing_reserved_quantity)):
                            move_line_vals_list.append(move._prepare_move_line_vals(quantity=1))
                    elif missing_reserved_quantity:
                        to_update = move.move_line_ids.filtered(lambda ml: ml.product_uom_id == move.product_uom and
                                                                ml.location_id == move.location_id and
                                                                ml.location_dest_id == move.location_dest_id and
                                                                ml.picking_id == move.picking_id and
                                                                not ml.lot_id and
                                                                not ml.package_id and
                                                                not ml.owner_id)
                        if to_update:
                            to_update[0].reserved_uom_qty += move.product_id.uom_id._compute_quantity(
                                missing_reserved_quantity, move.product_uom, rounding_method='HALF-UP')
                        else:
                            move_line_vals_list.append(move._prepare_move_line_vals(quantity=missing_reserved_quantity))
                    assigned_moves_ids.add(move.id)
                    moves_to_redirect.add(move.id)
                else:
                    if float_is_zero(move.product_uom_qty, precision_rounding=move.product_uom.rounding):
                        assigned_moves_ids.add(move.id)
                    elif not move.move_orig_ids:
                        if move.procure_method == 'make_to_order':
                            continue
                        # If we don't need any quantity, consider the move assigned.
                        need = missing_reserved_quantity
                        if float_is_zero(need, precision_rounding=rounding):
                            assigned_moves_ids.add(move.id)
                            continue
                        # Reserve new quants and create move lines accordingly.
                        forced_package_id = move.package_level_id.package_id or None
                        available_quantity = move._get_available_quantity(move.location_id, package_id=forced_package_id)
                        if available_quantity <= 0:
                            continue
                        taken_quantity = move._update_reserved_quantity(need, available_quantity, move.location_id, package_id=forced_package_id, strict=False)
                        if float_is_zero(taken_quantity, precision_rounding=rounding):
                            continue
                        moves_to_redirect.add(move.id)
                        if float_compare(need, taken_quantity, precision_rounding=rounding) == 0:
                            assigned_moves_ids.add(move.id)
                        else:
                            partially_available_moves_ids.add(move.id)
                    else:
                        # Check what our parents brought and what our siblings took in order to
                        # determine what we can distribute.
                        # `qty_done` is in `ml.product_uom_id` and, as we will later increase
                        # the reserved quantity on the quants, convert it here in
                        # `product_id.uom_id` (the UOM of the quants is the UOM of the product).
                        available_move_lines = _get_available_move_lines(move)
                        if not available_move_lines:
                            continue
                        for move_line in move.move_line_ids.filtered(lambda m: m.reserved_qty):
                            if available_move_lines.get((move_line.location_id, move_line.lot_id, move_line.result_package_id, move_line.owner_id)):
                                available_move_lines[(move_line.location_id, move_line.lot_id, move_line.result_package_id, move_line.owner_id)] -= move_line.reserved_qty
                        for (location_id, lot_id, package_id, owner_id), quantity in available_move_lines.items():
                            need = move.product_qty - sum(move.move_line_ids.mapped('reserved_qty'))
                            # `quantity` is what is brought by chained done move lines. We double check
                            # here this quantity is available on the quants themselves. If not, this
                            # could be the result of an inventory adjustment that removed totally of
                            # partially `quantity`. When this happens, we chose to reserve the maximum
                            # still available. This situation could not happen on MTS move, because in
                            # this case `quantity` is directly the quantity on the quants themselves.
                            available_quantity = move._get_available_quantity(location_id, lot_id=lot_id, package_id=package_id, owner_id=owner_id, strict=True)
                            if float_is_zero(available_quantity, precision_rounding=rounding):
                                continue
                            taken_quantity = move._update_reserved_quantity(need, min(quantity, available_quantity), location_id, lot_id, package_id, owner_id)
                            if float_is_zero(taken_quantity, precision_rounding=rounding):
                                continue
                            moves_to_redirect.add(move.id)
                            if float_is_zero(need - taken_quantity, precision_rounding=rounding):
                                assigned_moves_ids.add(move.id)
                                break
                            partially_available_moves_ids.add(move.id)
                if move.product_id.tracking == 'serial':
                    move.next_serial_count = move.product_uom_qty

            self.env['stock.move.line'].create(move_line_vals_list)
            StockMove.browse(partially_available_moves_ids).write({'state': 'partially_available'})
            StockMove.browse(assigned_moves_ids).write({'state': 'assigned'})
            if self.env.context.get('bypass_entire_pack'):
                return
            self.mapped('picking_id')._check_entire_pack()
            StockMove.browse(moves_to_redirect).move_line_ids._apply_putaway_strategy()
        else:
            return super(StockMoves, self)._action_assign(force_qty)
    
     