from odoo import models, fields, api

class StockLocations(models.Model):
    _inherit = 'stock.location'
    
    vc_equipment_id = fields.Many2one("maintenance.equipment","Equipment")
    vc_is_freezer = fields.Boolean("Is Freezer?")
    vc_is_ambient_location = fields.Boolean("Is Ambient Location")
    vc_is_quarantine_location = fields.Boolean("Is Quarantine Location")
    
    def _update_location(self):
        for record in self:
            if record.vc_equipment_id and not record.vc_equipment_id.vc_location_id:
                record.vc_equipment_id.vc_location_id = record
          
    @api.model
    def create(self, vals):
        res = super(StockLocations, self).create(vals)
        res._update_location()
        return res
    
    def write(self, vals):
        res = super(StockLocations, self).write(vals)
        self._update_location()
        return res