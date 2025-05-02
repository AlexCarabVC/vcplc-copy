from odoo import models, fields, api, _
from odoo.exceptions import ValidationError
import re

class ResPartnerBank(models.Model):
    _inherit = 'res.partner.bank'
    
    sort_code = fields.Char(string='Sort Code', size=6, help='Bank sort code (6 digits)')
    
    @api.constrains('sort_code')
    def _check_sort_code_format(self):
        for record in self:
            if record.sort_code:
                if not re.match(r'^\d{6}$', record.sort_code):
                    raise ValidationError(_("Please provide only six digits number in the sort code field."))