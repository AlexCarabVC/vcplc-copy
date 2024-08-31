from odoo import models, fields

class OperationMaster(models.Model):
    _name = 'operation.master'
    _description = 'Master List of Operations'

    name = fields.Char(string='Operation Name', required=True)
    description = fields.Text(string='Description')
    operation_type = fields.Selection([
        ('operation1', 'Operation 1'),
        ('operation2', 'Operation 2'),
        ('operation3', 'Operation 3'),
    ], string='Operation Type', required=True)
