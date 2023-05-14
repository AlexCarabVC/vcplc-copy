from odoo import fields,models,api,_

class AccountMove(models.Model):
    _inherit = 'account.move'

    def get_packages(self):
        for record in self:
            sale_order = self.env['sale.order'].search([('name','=',record.invoice_origin)], limit=1)
            count = 0
            if sale_order and sale_order.picking_ids:
                picking = sale_order.picking_ids.filtered(lambda x: x.picking_type_id and x.picking_type_id.sequence_code == 'OUT')
                picking_name = [x.name.split('/')[-1] for x in picking] if picking else False
                return ', '.join(picking_name) if picking else False