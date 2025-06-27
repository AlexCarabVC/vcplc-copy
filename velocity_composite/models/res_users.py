from odoo import models, fields

class ResUsers(models.Model):
    _inherit = 'res.users'

    vc_inspector_stamp = fields.Char(string='Inspector Stamp')
