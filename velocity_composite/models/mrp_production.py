from odoo import api, fields, models, _
from datetime import datetime
from odoo.exceptions import ValidationError
import re

class MRPProduction(models.Model):
    _inherit = 'mrp.production'

    vc_pnumber = fields.Char("P/Number")
    vc_nest_id = fields.Many2one("velocity_composite.mrp_nest", "Nest", copy=False)
    vc_total_production_time = fields.Float("Total Production Time(Hrs)", copy=False)
    vc_label_outputs = fields.Integer("Label Outputs", compute="_compute_label_outputs", store=True, readonly=False)
     
    # { /AC REPLACEMENT }  
    vc_is_replacement_ply = fields.Boolean(string="Replacement Ply")

    vc_parent_serial = fields.Many2one(
        'stock.lot',
        string="Original Job Batch",
        help="Select the Original Job Batch of the Replacement Ply"
    )

    vc_original_cutting_program = fields.Char(
        string="Original Cutting Program",
        readonly=True,
        store=True,
        compute="_compute_original_cutting_program",
    )

    vc_original_cutting_program_tmpl_code = fields.Char(
        string="Template Cutting Program",
        compute="_compute_original_cutting_program_tmpl_code",
        store=False
    )

    vc_replacement_ply_ref = fields.Many2one(
        'velocity_composite.ply',
        string="Replacement Ply Ref",
        domain="[('product_id.default_code', '=', vc_original_cutting_program_tmpl_code)]",
        help="Select the Replacement Ply Reference",
    )

    # AC Replacemetn Ply Action Button to copy over RP MO Component data into Parent serial
    def action_vc_replacement_ply(self):
        self.ensure_one()
    
        if self.state != "done":
            raise ValidationError(_("This action can only be run when the MO is Done."))
        if not self.vc_is_replacement_ply:
            raise ValidationError(_("This action can only be run when Replacement Ply is ticked."))
        if not self.vc_parent_serial:
            raise ValidationError(_("Please set 'Original Job Batch' (vc_parent_serial) first."))
        if not self.lot_producing_id:
            raise ValidationError(_("This MO has no produced lot/serial (lot_producing_id)."))
    
        parent_lot = self.vc_parent_serial
        replacement_lot = self.lot_producing_id
    
        LotTracker = self.env["velocity_composite.lot_tracker"].sudo()
    
        # 1) Find the component lines currently shown on the replacement lot
        # These are the lines that already have the correct "remaining life" values/deltas.
        source_lines = LotTracker.search([("lot_id", "=", replacement_lot.id)])
    
        if not source_lines:
            raise ValidationError(_("No component lines were found on the replacement lot %s.") % replacement_lot.name)
    
        created = 0
        for line in source_lines:
            # 2) Prevent duplicates if button is clicked multiple times
            # (same parent lot + same component lot + same originating MO)
            dup_domain = [
                ("lot_id", "=", parent_lot.id),
                ("component_lot_id", "=", line.component_lot_id.id),
                ("production_id", "=", self.id),
            ]
            if LotTracker.search_count(dup_domain):
                continue
    
            # 3) Clone line values, but attach to parent lot
            vals = {
                "lot_id": parent_lot.id,
                "component_lot_id": line.component_lot_id.id,
                "production_id": self.id,
    
                # copy the life fields EXACTLY as stored on the replacement lot line
                "actual_life": line.actual_life,
                "remaining_life": line.remaining_life,
                "expiration_date": line.expiration_date,
            }
    
            # If your tracker model has other columns you want carried over, copy them too.
            # Common ones (only copied if they exist on the model):
            optional_fields = [
                "remaining_life_delta",
                "qty_done",
                "done_qty",
                "quantity",
                "component_qty",
            ]
            for fname in optional_fields:
                if fname in LotTracker._fields and fname in line._fields:
                    vals[fname] = line[fname]
    
            LotTracker.create(vals)
            created += 1
    
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Replacement Ply Components Linked"),
                "message": _("Added %s component line(s) from %s to parent serial %s.")
                           % (created, replacement_lot.name, parent_lot.name),
                "type": "success",
                "sticky": False,
            },
        }

    # { /AC JS PLY CHECK } 
    def fit_font_to_cell(self, *args, **kwargs):
        return self.env['report.velocity_composite.report_ply_check_document']._fit_font_to_cell(*args, **kwargs)
    # { /AC JS PLY CHECK } 

    @api.depends('vc_parent_serial')
    def _compute_original_cutting_program(self):
        """Get the variant product's cutting programme instead of default_code."""
        for rec in self:
            if rec.vc_parent_serial and rec.vc_parent_serial.product_id:
                rec.vc_original_cutting_program = rec.vc_parent_serial.product_id.vc_cutting_programme or ''
            else:
                rec.vc_original_cutting_program = ''

    @api.depends('vc_parent_serial')
    def _compute_original_cutting_program_tmpl_code(self):
        """Get the product template's default_code for filtering plies."""
        for rec in self:
            if rec.vc_parent_serial and rec.vc_parent_serial.product_id:
                rec.vc_original_cutting_program_tmpl_code = rec.vc_parent_serial.product_id.product_tmpl_id.default_code or ''
            else:
                rec.vc_original_cutting_program_tmpl_code = ''
    # { AC REPLACEMENT/ }
        
    @api.depends('product_id')
    def _compute_label_outputs(self):
        for order in self:
            order.vc_label_outputs = order.product_id.vc_label_outputs or 1

    def _post_inventory(self, cancel_backorder=False):
        res = super()._post_inventory()
        for mo in self:
            if mo.lot_producing_id and mo.product_id.vc_product_type_id.product_life:
                lots = mo.move_raw_ids.mapped('lot_ids')
                data_to_update = {}

                for lot in lots:
                    last_move = self.env['stock.move.line'].sudo().search([
                        ('lot_id', '=', lot.id),
                        ('state', '=', 'done'),
                        ('picking_id', '!=', False),
                        ('location_id.vc_is_freezer', '=', True)
                    ], limit=1, order='id desc')
                    total_hours = 0
                    if last_move.location_id.vc_is_freezer:
                        if not mo.vc_total_production_time and not total_hours:
                            start_date = last_move.picking_id.date_done
                            end_date = fields.Datetime.now()
                            delta = end_date - start_date
                            sec = delta.total_seconds()
                            total_hours = sec / (60 * 60)
                        else:
                            total_hours = mo.vc_total_production_time

                    self.env['velocity_composite.lot_tracker'].sudo().create({
                        'actual_life': lot.vc_actual_life_hrs,
                        'production_id': mo.id,
                        'expiration_date': lot.expiration_date,
                        'component_lot_id': lot.id,
                        'remaining_life': lot.vc_remaining_life_hrs - total_hours,
                        'lot_id': mo.lot_producing_id.id
                    })
                    if ('expiration_date' not in data_to_update.keys()) or (lot.expiration_date < data_to_update.get('expiration_date')):
                        data_to_update['expiration_date'] = lot.expiration_date
                    if ('remaining_life' not in data_to_update.keys()) or ((lot.vc_remaining_life - (total_hours * 60)) < data_to_update.get('remaining_life')):
                        data_to_update['remaining_life'] = (lot.vc_remaining_life - (total_hours * 60))
                    if ('actual_life' not in data_to_update.keys()) or ((lot.vc_actual_life) < data_to_update.get('actual_life')):
                        data_to_update['actual_life'] = lot.vc_actual_life

                # Update Final Serial
                mo.lot_producing_id.vc_actual_life = data_to_update.get('actual_life')
                mo.lot_producing_id.vc_remaining_life = data_to_update.get('remaining_life')
                mo.lot_producing_id.expiration_date = data_to_update.get('expiration_date')
        return res

    '''def get_ply_ref(self):
        self.ensure_one()
        ply_list = self.product_id.vc_ply_ids
    
        ply_ref = []
        part_number = []
        ply_ids = []
        if ply_list:
            for ply in ply_list:
                new_list = ply.name.default_code.split('_',2)
                if new_list and len(new_list) >= 1:
                    ply_ref.append(new_list[0][:3])
                if new_list and len(new_list) >= 2:
                    part_number.append(new_list[1])
                if new_list and len(new_list) >= 3:
                    ply_ids.append((ply.vc_rolled_flag, new_list[2]))
        ply_ref = set(list(filter(None, ply_ref)))
        part_number = set(list(filter(None, part_number)))
        ply_ids = list(filter(None, ply_ids))
    
        return {
            'ply_ref': ply_ref,
            'part_number': part_number,
            'ply_ids': ply_ids,
        }'''
        
    '''AC - JobSheet Ply Sequencing Code. 
    Old get_ply_ref orders ply check sheet based on sequencing only.
    New get_ply_ref groups by Rolled/Flat and then orders based on sequencing.'''
    def get_ply_ref(self):
        self.ensure_one()
        ply_list = self.product_id.vc_ply_ids
    
        def parse_flag(flag):
            s = (flag or '').strip().upper()
            m = re.match(r'^([A-Z]+)(\d+)?$', s)
            if not m:
                return (s, None)
            prefix = m.group(1)
            num = int(m.group(2)) if m.group(2) else None
            return (prefix, num)
    
        def sort_key(p):
            prefix, num = parse_flag(p.vc_rolled_flag)
            return (
                prefix,            # alphabetical category
                num is None,       # numeric before non-numeric
                num or 0,          # numeric ordering
                p.sequence or 0,   # your sequence field
                p.id               # stable tie-breaker
            )
    
        ply_list = ply_list.sorted(key=sort_key)
    
        ply_ref, part_number, ply_ids = [], [], []
        for ply in ply_list:
            default_code = ply.name.default_code or ''
            parts = default_code.split('_', 2)
    
            if len(parts) >= 1 and parts[0]:
                ply_ref.append(parts[0][:3])
            if len(parts) >= 2 and parts[1]:
                part_number.append(parts[1])
            if len(parts) >= 3 and parts[2]:
                ply_ids.append((ply.vc_rolled_flag, parts[2]))
    
        ply_ref = sorted(set(filter(None, ply_ref)))
        part_number = sorted(set(filter(None, part_number)))
    
        return {'ply_ref': ply_ref, 'part_number': part_number, 'ply_ids': ply_ids}


    # { /AC REPLACEMENT }
    def get_replacement_ply_info(self):
        self.ensure_one()
        ply = self.vc_replacement_ply_ref
        if not ply:
            return {}
    
        default_code = ply.name.default_code or ''
        parts = default_code.split('_', 2)
        rolled_flag = ply.vc_rolled_flag or ''
    
        return {
            'ply_ref': [parts[0][:3]] if len(parts) > 0 else [],
            'part_number': [parts[1]] if len(parts) > 1 else [],
            'ply_ids': [(rolled_flag, parts[2])] if len(parts) > 2 else [],
        }
        # { AC REPLACEMENT/ }

    def current_date(self):
        return datetime.now().strftime("%d/%m/%Y")

    def get_purchase_description(self):
        self.ensure_one()
        records = self.move_raw_ids.mapped('product_id')
        value = []
        if records:
            for record in records:
                if record.description_purchase:
                    value.append(record.description_purchase)
        out_value = ','.join(value)
        return out_value or False

    def get_default_code(self):
        self.ensure_one()
        records = self.move_raw_ids.mapped('product_id')
        value = []
        if records:
            for record in records:
                if record.default_code:
                    value.append(record.default_code)
        out_value = ','.join(value)
        return out_value or False

    def action_close_nests(self):
        nest = set(self.mapped('vc_nest_id.id'))
        if len(nest) != 1:
            raise ValidationError("Please work only on a single Nest at a time!")
        result = {
            "type": "ir.actions.act_window",
            "res_model": "velocity_composite.nest_closure",
            "context": {
                "default_nest_id": list(nest)[0],
                "default_production_ids": self.ids
            },
            "name": _("Nest Closure"),
            'view_mode': 'form',
            'target': 'new'
        }
        return result

    # Added stored computed field to make components_availability searchable/sortable
    components_availability_searchable = fields.Selection(
        selection=[
            ('assigned', 'Available'),
            ('waiting', 'Waiting'),
            ('partially_available', 'Partially Available'),
            ('not_available', 'Not Available'),
        ],
        string='Components Availability (Searchable)',
        compute='_compute_components_availability_searchable',
        store=True
    )

    @api.depends('move_raw_ids.state', 'move_raw_ids.reserved_availability', 'move_raw_ids.product_uom_qty')
    def _compute_components_availability_searchable(self):
        valid_values = ['assigned', 'waiting', 'partially_available', 'not_available']
        for production in self:
            key = production.components_availability
            # Defensive coding: default to 'not_available' if unexpected value is found
            if key not in valid_values:
                key = 'not_available'
            production.components_availability_searchable = key

    def button_mark_done(self):
        # Call the standard close routine first
        res = super().button_mark_done()

        for production in self:
            lot = production.lot_producing_id
            if lot:
                # Update P/Number if present
                if production.vc_pnumber:
                    lot.vc_pnumber = production.vc_pnumber
                # Update Inspector Stamp from current user
                if self.env.user.vc_inspector_stamp:
                    lot.vc_inspector_stamp = self.env.user.vc_inspector_stamp
        return res
