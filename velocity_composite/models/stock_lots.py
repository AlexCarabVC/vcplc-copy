from datetime import timedelta
from odoo import models, fields, api, _
from odoo.exceptions import ValidationError
from werkzeug.urls import url_encode





# {AC NEW - added new MKT component column ambient life delta - 28-01-2026
'''class LotTracker(models.Model):
    _name = 'velocity_composite.lot_tracker'
    _description = 'Lot Tracker'
    
    lot_id = fields.Many2one("stock.lot", "Lot", ondelete="restrict")
    component_lot_id = fields.Many2one("stock.lot","Component", ondelete="restrict")
    remaining_life = fields.Float("Remaning Life(Hrs)")
    actual_life = fields.Float("Actual Life(Hrs)")
    production_id = fields.Many2one("mrp.production","Production Order")
    expiration_date = fields.Datetime("Expiration Date")'''

class LotTracker(models.Model):
    _name = 'velocity_composite.lot_tracker'
    _description = 'Lot Tracker'

    lot_id = fields.Many2one("stock.lot", "Lot", ondelete="restrict")
    component_lot_id = fields.Many2one("stock.lot","Component", ondelete="restrict")
    remaining_life = fields.Float("Remaning Life(Hrs)")
    actual_life = fields.Float("Actual Life(Hrs)")
    production_id = fields.Many2one("mrp.production","Production Order")
    expiration_date = fields.Datetime("Expiration Date")

    # NEW: helper flag -> True when this line points at a subkit lot (i.e. the component has its own components)
    vc_is_subkit_line = fields.Boolean(
        string="Is Subkit Line",
        compute="_compute_vc_is_subkit_line",
        store=False,
    )

    # NEW: the delta column you want
    vc_remaining_life_delta = fields.Float(
        string="Remaining Life (Hrs) Delta",
        compute="_compute_vc_remaining_life_delta",
        store=False,
    )

    @api.depends("component_lot_id", "component_lot_id.vc_components")
    def _compute_vc_is_subkit_line(self):
        for rec in self:
            rec.vc_is_subkit_line = bool(rec.component_lot_id and rec.component_lot_id.vc_components)

    @api.depends(
        "remaining_life",
        "component_lot_id",
        "component_lot_id.vc_components",
        "component_lot_id.vc_components.remaining_life",
        "component_lot_id.vc_components.component_lot_id",
        "component_lot_id.vc_components.component_lot_id.product_id.default_code",
    )
    def _compute_vc_remaining_life_delta(self):
        LIFLESS_CODE = "TWH10BS3"

        for rec in self:
            # default
            rec.vc_remaining_life_delta = 0.0

            subkit_lot = rec.component_lot_id
            if not subkit_lot or not subkit_lot.vc_components:
                # not a "master -> subkit" line, so hide/zero
                continue

            # subkit remaining life is the value on THIS line
            subkit_remaining = float(rec.remaining_life or 0.0)

            # find min material remaining life under the subkit (exclude lifeless)
            candidates = []
            for ml in subkit_lot.vc_components:
                mat_lot = ml.component_lot_id
                if not mat_lot:
                    continue
                mat_code = (mat_lot.product_id.default_code or "").strip().upper()
                if mat_code == LIFLESS_CODE:
                    continue
                if ml.remaining_life is None:
                    continue
                candidates.append(float(ml.remaining_life))

            if not candidates:
                # no valid materials => keep 0
                continue

            min_material = min(candidates)
            rec.vc_remaining_life_delta = float(min_material) - subkit_remaining
# AC NEW - added new MKT component column ambient life delta - 28-01-2026}



class Lots(models.Model):
    _inherit = 'stock.lot'
    
    vc_remaining_life = fields.Float("Remaining Life(Mins)")
    vc_remaining_life_hrs = fields.Float("Ambient Expiry(Hrs)", compute="_compute_remaining_life_hrs", store=True)
    vc_actual_life_hrs = fields.Float("-18 Exipry(Hr)", compute="_compute_actual_life_hrs", store=True)
    vc_actual_life = fields.Float("Actual Life(Mins)")
    vc_show_life = fields.Boolean("Show Life Parameters", compute="_compute_show_life", store=True)
    vc_components = fields.One2many("velocity_composite.lot_tracker", "lot_id", "Components")
    vc_thaw_time = fields.Float("Thaw Time", tracking="1")
    vc_current_remaining_life_hrs = fields.Float("Current Ambient Expiry(Hrs)")
    vc_quality_alert_id = fields.Many2one("quality.alert", string="QA Reference")
    x_cert_of_conformity_ref = fields.Char(string="Certificate of Conformity Ref")
    
    @api.depends('vc_remaining_life')
    def _compute_remaining_life_hrs(self):
        for record in self:
            print(111111111111111)
            record.vc_remaining_life_hrs = record.vc_remaining_life / 60
            
    @api.depends('vc_actual_life')
    def _compute_actual_life_hrs(self):
        for record in self:
            record.vc_actual_life_hrs = record.vc_actual_life / 60
    
    @api.depends('product_id')
    def _compute_show_life(self):
        for record in self:
            record.vc_show_life = record.product_id.vc_product_type_id.product_life
    
    def action_refresh_remaining_life(self):
        lot_data = bool(self) and self or self.env['stock.lot'].sudo().search([])
        quants = self.env['stock.quant'].sudo().search([('lot_id','in', lot_data.ids),
                                                        ('lot_id.product_id.vc_product_type_id.product_tracking','=',True)])
        lots = {}
        count = len(lot_data)
        # self.env.cr.execute("""
        #     UPDATE stock_lot
        #     SET vc_current_remaining_life_hrs = vc_remaining_life_hrs
        #     WHERE id = ANY (%s)
        # """, [lot_data.ids])
        for record in lot_data:
            print(count)
            count -= 1
            record.vc_current_remaining_life_hrs = record.vc_remaining_life_hrs

            # record.write({'vc_current_remaining_life_hrs': record.vc_remaining_life_hrs})
            lots[record.id] = record

        count = len(quants)
        for quant in quants:
            print(count)
            count -= 1
            if not quant.location_id.vc_is_freezer and quant.location_id.usage == 'internal':
                last_move = self.env['stock.move.line'].sudo().search(['&','&',
                                                             ('lot_id','=', quant.lot_id.id),
                                                             ('state','=', 'done'),
                                                             '|',
                                                             ('location_id.vc_is_freezer','=',True),
                                                             ('location_id.usage','=','production')
                                                             ], limit = 1, order='id desc')
                if last_move:
                    end_date = last_move.date
                    if last_move.picking_id:
                        end_date = last_move.picking_id.date_done 
                    start_date = fields.datetime.now()
                    delta = start_date - end_date 
                    sec = delta.total_seconds()
                    lots[quant.lot_id.id].vc_current_remaining_life_hrs = lots[quant.lot_id.id].vc_remaining_life_hrs - (sec / (60 * 60))
                
                
                     
                
                
    
    @api.model
    def create(self, vals):
        rec = super(Lots, self).create(vals)
        if rec.product_id.vc_product_type_id and \
            rec.product_id.vc_product_type_id.product_tracking:
                rec.vc_actual_life = vals.get('vc_actual_life', rec.product_id.vc_product_type_id.default_life)
                rec.vc_remaining_life = vals.get('vc_remaining_life', rec.product_id.vc_product_type_id.default_life)
                rec.expiration_date = vals.get('expiration_date', fields.datetime.now() + timedelta(minutes=rec.vc_actual_life))
        return rec

    @api.constrains('name', 'company_id')
    def _check_unique_lot(self):
        domain = [('company_id', 'in', self.company_id.ids),
                  ('name', 'in', self.mapped('name'))]
        fields = ['company_id', 'name']
        groupby = ['company_id', 'name']
        records = self._read_group(domain, fields, groupby, lazy=False)
        error_message_lines = []
        for rec in records:
            if rec['__count'] != 1:
                error_message_lines.append(_("Serial Number: %s", rec['name']))
        if error_message_lines:
            raise ValidationError(_('The serial number must be unique across a company.\nFollowing are duplicates:\n') + '\n'.join(error_message_lines))

    # NEW FIELDS ADDED HERE
    vc_pnumber = fields.Char("PNumber")
    vc_inspector_stamp = fields.Char("Inspector Stamp")

    # ---------------------------------------------------
    # REPORT ACTION (ReportLab)
    # ---------------------------------------------------

    def action_print_roll_passport(self):
        """
        Opens the custom ReportLab Roll Passport PDF
        for one or more selected lots.
        """
        lot_ids = ",".join(str(lot_id) for lot_id in self.ids)
        query = url_encode({
            "lot_ids": lot_ids,
            "paper": "a4",
        })
    
        return {
            "type": "ir.actions.act_url",
            "url": f"/velocity_composite/roll_passport?{query}",
            "target": "new",
        }


    def action_print_roll_passport_us(self):
        lot_ids = ",".join(str(lot_id) for lot_id in self.ids)
        query = url_encode({
            "lot_ids": lot_ids,
            "paper": "letter",
        })
    
        return {
            "type": "ir.actions.act_url",
            "url": f"/velocity_composite/roll_passport_us?{query}",
            "target": "new",
        }

