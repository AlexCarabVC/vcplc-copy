# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import _, api, fields, models
from odoo.tools.float_utils import float_is_zero
from odoo.osv.expression import AND
from dateutil.relativedelta import relativedelta
from collections import defaultdict
from odoo.osv import expression


class StockWarehouseOrderpoint(models.Model):
    _inherit = 'stock.warehouse.orderpoint'

    stock_over = fields.Float(
        string='Stock Over',
        compute='_compute_stock_over',
        store=True,
        exportable=False,
        help='The difference between Forecast and Max Quantity'
    )

    @api.depends('qty_forecast', 'product_max_qty')
    def _compute_stock_over(self):
        for record in self:
            record.stock_over = record.qty_forecast - record.product_max_qty
