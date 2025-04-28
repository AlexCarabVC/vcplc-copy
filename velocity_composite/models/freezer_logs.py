from odoo import api, fields, models, _
from odoo.exceptions import ValidationError

class FreezerLogs(models.Model):
    _name = 'velocity_composite.freezer_logs'
    _description = 'Freezer Logs'
    _rec_name = 'log_date'

    active = fields.Boolean(string='Active', default=True)
    stock_location_id = fields.Many2one('stock.location', 'Location', domain=[('vc_is_freezer', '=', True)])
    equipment_id = fields.Many2one("maintenance.equipment", "Equipment", required=True, domain=[('vc_is_freezer', '=', True)])
    log_date = fields.Datetime("Date", required=True)
    specification_id = fields.Many2one("velocity_composite.specifications", "Specification")
    specification_name = fields.Char("Specification Name")
    total_time = fields.Float("Time in mins", required=True)

    @api.constrains('specification_id', 'specification_name')
    def _constraint_specification(self):
        for record in self:
            if not record.specification_id and not record.specification_name:
                raise ValidationError(_("Specification is required!"))
            elif record.specification_name and not record.specification_id:
                found = self.env['velocity_composite.specifications'].sudo().search_count([
                    ('name', '=', record.specification_name)
                ])
                if not found:
                    raise ValidationError(_("Specification not found against the value {}".format(record.specification_name)))

    @api.onchange('log_date')
    def _onchange_log_date(self):
        for record in self:
            if record.log_date and record.log_date > fields.Datetime.now():
                raise ValidationError(_("The log date cannot be in the future."))

    @api.onchange('specification_name')
    def _onchange_specification_name(self):
        for record in self:
            if record.specification_name and not record.specification_id:
                spec = self.env['velocity_composite.specifications'].sudo().search([
                    ('name', '=', record.specification_name)
                ], limit=1)
                if not spec:
                    raise ValidationError(_("Specification {} not found in the system".format(record.specification_name)))
                record.specification_id = spec.id

    @api.onchange('equipment_id')
    def _onchange_equipment(self):
        for record in self:
            if record.equipment_id:
                # Get first linked location just to display something if needed
                linked_locations = self.env['stock.location'].search([
                    ('vc_equipment_id', '=', record.equipment_id.id)
                ], limit=1)
                record.stock_location_id = linked_locations.id if linked_locations else False

    @api.model
    def create(self, vals):
        res = super(FreezerLogs, self).create(vals)

        # Set location for reference, even if not user-supplied
        if not res.stock_location_id:
            res.stock_location_id = res.equipment_id.vc_location_id

        # Link specification if only name was provided
        if not res.specification_id and res.specification_name:
            spec = self.env['velocity_composite.specifications'].sudo().search([
                ('name', '=', res.specification_name)
            ], limit=1)
            res.specification_id = spec.id if spec else False

        # Fetch all stock locations linked to this equipment
        locations = self.env['stock.location'].sudo().search([
            ('vc_equipment_id', '=', res.equipment_id.id)
        ])
        if locations:
            # Fetch all lots from those locations
            lots = self.env['stock.quant'].sudo().search([
                ('location_id', 'in', locations.ids),
                ('lot_id', '!=', False)
            ]).mapped('lot_id')

            # Filter by matching specification
            matching_lots = lots.filtered(lambda l: l.product_id.vc_product_type_id.specification_id.id == res.specification_id.id)

            for lot in matching_lots:
                lot.vc_remaining_life -= res.total_time
                for component in lot.vc_components:
                    component.remaining_life -= (res.total_time / 60)

        return res
