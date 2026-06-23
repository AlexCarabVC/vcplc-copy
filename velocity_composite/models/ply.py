from odoo import models, fields, api

class Ply(models.Model):
    _name = 'velocity_composite.ply'
    _description = 'Ply'
    _order = 'sequence asc'
    _display_name = 'name'  # AC

    name = fields.Many2one('product.template','Ply Name')
    active = fields.Boolean(string='Active', default=True)
    product_id = fields.Many2one('product.template','Product')
    sequence = fields.Integer('Sequence')
    vc_surface_area = fields.Float('Surface Area',digits=(15, 5))
    vc_surface_area_uom = fields.Many2one("uom.uom","Surface Area UoM")
    vc_abs_length = fields.Float('Abs Length')
    vc_abs_length_uom = fields.Many2one("uom.uom","Abs Length UoM")
    vc_abs_width = fields.Float('Abs Width')
    vc_abs_width_uom = fields.Many2one("uom.uom","Abs Width UoM")
    vc_abs_area = fields.Float('Abs Area', compute='_compute_abs_area',digits=(15, 5))
    vc_abs_area_uom = fields.Many2one("uom.uom","Abs Area UoM")
    vc_ply_qty = fields.Integer('Ply Qty')
    def _get_vc_rolled_flag_selection(self):
        selection = [('F', 'F'), ('R', 'R')]
    
        selection += [(f'F{i}', f'F{i}') for i in range(1, 17)]
        selection += [(f'R{i}', f'R{i}') for i in range(1, 18)]
    
        selection += [('TP1', 'TP1'), ('TP2', 'TP2')]
    
        selection += [(f'F1-F{i}', f'F1-F{i}') for i in range(1, 11)]
        return selection
    
    vc_rolled_flag = fields.Selection(
        selection=_get_vc_rolled_flag_selection,
        string="Rolled/Flat")

    @api.onchange('name')
    def onchange_product(self):
        for record in self:
            record.vc_surface_area = record.name.vc_surface_area
            record.vc_abs_length = record.name.vc_abs_length
            record.vc_abs_width = record.name.vc_abs_width
            record.vc_abs_length_uom = record.name.vc_abs_length_uom
            record.vc_abs_width_uom = record.name.vc_abs_width_uom
            record.vc_surface_area_uom = record.name.vc_surface_area_uom
            record.vc_abs_area_uom = record.name.vc_abs_area_uom


    @api.depends('vc_abs_length','vc_abs_width')
    def _compute_abs_area(self):
        for record in self:
            record.vc_abs_area = (record.vc_abs_length * record.vc_abs_width)/1000000

    def update_dimensions(self):
        for record in self:
            if record.name:
                record.vc_surface_area = record.name.vc_surface_area
                record.vc_abs_length = record.name.vc_abs_length
                record.vc_abs_width = record.name.vc_abs_width
                record.vc_abs_length_uom = record.name.vc_abs_length_uom
                record.vc_abs_width_uom = record.name.vc_abs_width_uom
                record.vc_surface_area_uom = record.name.vc_surface_area_uom
                record.vc_abs_area_uom = record.name.vc_abs_area_uom


# { AC
class VelocityCompositePly(models.Model):
    _inherit = 'velocity_composite.ply'

    def name_get(self):
        result = []
        for rec in self:
            # Show only the ply's product default code
            name = rec.name.default_code or rec.name.name or ''
            result.append((rec.id, name))
        return result
# AC }
