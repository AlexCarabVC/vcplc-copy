from odoo import models, fields, api
from odoo.exceptions import UserError

class Products(models.Model):
    _inherit = 'product.product'
    
    vc_product_type_id = fields.Many2one('velocity_composite.product_types', 'VC Refrigeration Type', tracking=True)
    
    def action_ply(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Ply',
            'res_model': 'velocity_composite.ply',
            'view_mode': 'tree',
            'domain': [('product_id', '=', self.product_tmpl_id.id)],
            'context': {'default_product_id': self.id}
        }

    @api.onchange('vc_projectcode')
    def onchange_vc_projectcode(self):
        for record in self:
            if record.vc_projectcode:
                record.vc_customer = record.vc_projectcode.partner_id and record.vc_projectcode.partner_id.id or False
                record.vc_platform = record.vc_projectcode.vc_platform and record.vc_projectcode.vc_platform.id or False

    def _set_price_from_bom(self, boms_to_recompute=False):
        raise UserError('Compute Price from BoM is disabled !')


class ProductTemplate(models.Model):
    _inherit = 'product.template'
    
    line_number = fields.Char(
        string="Line Number",
        help="Used to manage item line numbers on customer purchase orders."
    )    
    vc_cut_side_up = fields.Char('Cut Side Up')
    vc_product_type_id = fields.Many2one('velocity_composite.product_types', 
                                         'VC Refrigeration Type', 
                                         compute="_compute_product_type",
                                         inverse = "_set_product_type")
    vc_revision = fields.Char('Revision')
    vc_projectcode = fields.Many2one('project.project','Project Code')
    vc_customer = fields.Many2one('res.partner','Customer')
    vc_platform = fields.Many2one('velocity_composite.platform','Platform')
    vc_kit_stage = fields.Char(string='Kit Stage', tracking=True)
    material_specification = fields.Text(string="Material Specification")

    vc_roll_width = fields.Float("Roll Width")
    vc_width_uom = fields.Many2one("uom.uom","Width UoM")
    vc_roll_length = fields.Float("Roll Length")
    vc_length_uom = fields.Many2one("uom.uom","Length UoM")
    vc_roll_area = fields.Float("Roll Area",digits=(15, 5))
    vc_area_uom = fields.Many2one("uom.uom","Area UoM")

    vc_is_ply = fields.Boolean('Is Ply')
    vc_surface_area = fields.Float('Surface Area',digits=(15, 5))
    vc_surface_area_uom = fields.Many2one("uom.uom","Surface Area UoM")
    vc_abs_length = fields.Float('Abs Length')
    vc_abs_length_uom = fields.Many2one("uom.uom","Abs Length UoM")
    vc_abs_width = fields.Float('Abs Width')
    vc_abs_width_uom = fields.Many2one("uom.uom","Abs Width UoM")
    vc_abs_area = fields.Float('Abs Area', compute='_compute_abs_area',digits=(15, 5))
    vc_abs_area_uom = fields.Many2one("uom.uom","Abs Area UoM")
    vc_default_thaw_time = fields.Float(string="Default Thaw Time (Hours)")

    # {AC
    vc_sales_bom = fields.Float(
        string="BoM - Sales",
        help="Customer-agreed sales pricing structure for delivered kits."
    )
    vc_costed_bom = fields.Float(
        string="BoM - Costed",
        help="Estimated cost baseline from an optimized nesting solution (legacy reference)."
    )
    vc_standard_bom = fields.Float(
        string="BoM - Standard",
        help="Benchmark derived from last year’s cutting performance; used as the realistic efficiency target."
    )
    vc_single_bom = fields.Float(
        string="BoM - Single",
        help="One-to-one material usage reference for a single kit build."
    )
    vc_fly_away_bom = fields.Float(
        string="BoM - Fly-Away",
        help="Minimum material required for the final aircraft assembly (no waste or cutting inefficiency - Ply Surface Aerea Only)."
    )

    # {AC UOM
    # --- UoM selection for BoM fields ---
    UOM_SELECTION = [
        ('lm', 'Lm'),   # linear metres
        ('lft', 'Lft'), # linear feet
        ('lyd', 'Lyd'), # linear yards
    ]
    vc_bom_uom = fields.Selection(
        UOM_SELECTION,
        string="BoM - UoM",
        help="BoM Unit of Measure."
    )
    # AC UOM}

    
    manual_standard_price = fields.Float(string="Manual Standard Price")

    default_work_life = fields.Float(
        string="Default Work Life",
        digits=(16, 2),
        help="Start Work Life based on Material"
    )
    kit_bags = fields.Integer(
        string="Bags",
        help="Number of flat bags"
    )
    kit_rolls = fields.Integer(
        string="Rolls",
        help="Number of Cores"
    )
    # AC}

    vc_ply_count = fields.Integer('Ply Count', compute='_compute_ply_count', compute_sudo=True)
    vc_ply_ids = fields.One2many('velocity_composite.ply', 'product_id', string='Ply')

    vc_customer_part_no = fields.Char('Customer Part Number')
    vc_work_instruction = fields.Char('Work Instruction')
    vc_label_outputs = fields.Integer("Label Outputs", default=1)
    vc_cutting_programme = fields.Char('Cutting Prog. Rev')
    vc_delivery_hours = fields.Integer('Delivery Hours', default=120)

    operation_ids = fields.One2many('product.operation', 'product_id', string='Operations')

    @api.depends('vc_abs_length','vc_abs_width')
    def _compute_abs_area(self):
        for record in self:
            record.vc_abs_area = (record.vc_abs_length * record.vc_abs_width)/1000000


    @api.depends('vc_ply_ids')
    def _compute_ply_count(self):
        for record in self:
            ply_data = self.env['velocity_composite.ply'].sudo().read_group([('product_id', '=', record.id)], ['product_id'],
                                                                        ['product_id'])
            count = sum([r['product_id_count'] for r in ply_data])
            record.vc_ply_count = count

    def action_ply(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Ply',
            'res_model': 'velocity_composite.ply',
            'view_mode': 'tree',
            'domain': [('product_id', '=', self.id)],
            'context': {'default_product_id': self.id}
        }


    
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
