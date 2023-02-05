from odoo import fields, models, api

class ResCompany(models.Model):
    _inherit = 'res.company'
    
    vc_po_email = fields.Char("PO Email")