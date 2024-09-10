from odoo import models, fields

class OperationMaster(models.Model):
    _name = 'operation.master'
    _description = 'Master List of Operations'

    name = fields.Char(string='Operation Name', required=True)
    description = fields.Text(string='Description')
    active = fields.Boolean(string='Active', default=True)

class ProductOperations(models.Model):
    _name = 'product.operation'
    _description = 'Operations linked to Product'
    _order = 'sequence'

    product_id = fields.Many2one('product.template', string='Product', required=True, ondelete='cascade')
    sequence = fields.Integer(string='Sequence', default=10)
    cell = fields.Selection([
        ('1', '1'),
        ('2', '2'),
        ('3', '3'),
    ], string='Cell', required=True)
    operation_id = fields.Many2one('operation.master', string='Operation', required=True)
    operation_description = fields.Text(related='operation_id.description', string='Description', readonly=False)
