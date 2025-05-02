# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.
from odoo import models


class PurchaseReport(models.Model):
    _inherit = "purchase.report"

    def _group_by(self):
        return super(PurchaseReport, self)._group_by().replace('effective_date', 'po.effective_date')
