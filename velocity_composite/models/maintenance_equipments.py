from odoo import models, fields, api
from odoo.osv import expression

class MaintenanceEquipments(models.Model):
    _inherit = 'maintenance.equipment'
    
    _sql_constraints = [    
        ('unique_code', 'unique(vc_code)', "Another equipment already exists with this code!"),
    ]
    
    vc_is_freezer = fields.Boolean("Is Freezer?")
    vc_location_id = fields.Many2one("stock.location", "Location")
    vc_code = fields.Char("Internal Code")
    
    @api.model
    def _name_search(self, name, args=None, operator='ilike', limit=100, name_get_uid=None):
        args = args or []
        equipment_ids = []
        if name and operator not in expression.NEGATIVE_TERM_OPERATORS:
            equipment_ids = self._search([('vc_code', '=', name)] + args, limit=limit, access_rights_uid=name_get_uid)
        return equipment_ids or super()._name_search(name, args, operator, limit, name_get_uid)

    def _update_equipment(self):
        for record in self:
            if record.vc_location_id and not record.vc_location_id.vc_equipment_id:
                record.vc_location_id.vc_equipment_id = record
          
    @api.model
    def create(self, vals):
        res = super(MaintenanceEquipments, self).create(vals)
        res._update_equipment()
        return res
    
    def write(self, vals):
        res = super(MaintenanceEquipments, self).write(vals)
        self._update_equipment()
        return res
    