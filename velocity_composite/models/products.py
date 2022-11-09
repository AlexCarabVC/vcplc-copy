from odoo import models, fields, api

class Products(models.Model):
    _inherit = 'product.product'
    
    vc_product_type_id = fields.Many2one('velocity_composite.product_types', 'VC Refrigeration Type')

    @api.onchange('vc_projectcode')
    def onchange_vc_projectcode(self):
        for record in self:
            if record.vc_projectcode:
                record.vc_customer = record.vc_projectcode.partner_id and record.vc_projectcode.partner_id.id or False
                record.vc_platform = record.vc_projectcode.vc_platform and record.vc_projectcode.vc_platform.id or False

class ProductTemplate(models.Model):
    _inherit = 'product.template'
    
    vc_product_type_id = fields.Many2one('velocity_composite.product_types', 
                                         'VC Refrigeration Type', 
                                         compute="_compute_product_type",
                                         inverse = "_set_product_type")
    vc_revision = fields.Char('Revision')
    vc_projectcode = fields.Many2one('project.project','Project Code')
    vc_customer = fields.Many2one('res.partner','Customer')
    vc_platform = fields.Many2one('velocity_composite.platform','Platform')

    vc_roll_width = fields.Float("Roll Width")
    vc_width_uom = fields.Many2one("uom.uom","Width UoM")
    vc_roll_length = fields.Float("Roll Length")
    vc_length_uom = fields.Many2one("uom.uom","Length UoM")
    vc_roll_area = fields.Float("Roll Area")
    vc_area_uom = fields.Many2one("uom.uom","Area UoM")
    
    @api.depends('product_variant_ids', 'product_variant_ids.vc_product_type_id')
    def _compute_product_type(self):
        unique_variants = self.filtered(lambda template: len(template.product_variant_ids) == 1)
        for template in unique_variants:
            template.vc_product_type_id = template.product_variant_ids.vc_product_type_id
        for template in (self - unique_variants):
            template.vc_product_type_id = False
            
    def _set_product_type(self):
        for template in self:
            if len(template.product_variant_ids) == 1:
                template.product_variant_ids.vc_product_type_id = template.vc_product_type_id
                
    def _get_related_fields_variant_template(self):
        data = super(ProductTemplate, self)._get_related_fields_variant_template()
        data.append('vc_product_type_id')
        return data

    @api.onchange('vc_projectcode')
    def onchange_vc_projectcode(self):
        for record in self:
            if record.vc_projectcode:
                record.vc_customer = record.vc_projectcode.partner_id and record.vc_projectcode.partner_id.id or False
                record.vc_platform = record.vc_projectcode.vc_platform and record.vc_projectcode.vc_platform.id or False