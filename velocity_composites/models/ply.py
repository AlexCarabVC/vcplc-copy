# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import api, models, fields
import logging

_logger = logging.getLogger(__name__)

class Ply(models.Model):
    _inherit = 'velocity_composite.ply'

    bom_id = fields.Many2one('mrp.bom', string='BoM', domain="[('product_tmpl_id', '=', product_id)]")

    @api.onchange('product_id')
    def onchange_root_product(self):
        for record in self:
            record.bom_id = record.product_id.bom_ids[0] if record.product_id.bom_ids else False

    @api.model
    def create(self, vals):
        if vals.get('bom_id', False):
            bom = self.env['mrp.bom'].browse(vals.get('bom_id', False))
            vals['product_id'] = bom.product_tmpl_id.id
        res = super(Ply, self).create(vals)
        return res

    def migrate_bom_ply_historical_data(self):
        batch_size = 500  
        # Search all records
        records = self.env['velocity_composite.ply'].search([])

        # Loop through records in batches
        for batch_start in range(0, len(records), batch_size):
            batch = records[batch_start: batch_start + batch_size]

            for record in batch:
                product = record.sudo().product_id
                bom_ids = product.bom_ids

                if bom_ids:
                    bom_id = bom_ids[0]  #
                    record.sudo().write({'bom_id': bom_id.id})
                else:
                    _logger.warning(f"No BOM found for product {product.name} (Product ID: {product.id})")

