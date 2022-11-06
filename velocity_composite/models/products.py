from odoo import models, fields, api

class Products(models.Model):
    _inherit = 'product.product'
    
    vc_product_type_id = fields.Many2one('velocity_composite.product_types', 'Product Type')

class ProductTemplate(models.Model):
    _inherit = 'product.template'
    
    vc_product_type_id = fields.Many2one('velocity_composite.product_types', 
                                         'Product Type', 
                                         compute="_compute_product_type",
                                         inverse = "_set_product_type")
    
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