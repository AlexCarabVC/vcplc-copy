# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import api, fields, models


class MrpBom(models.Model):
    _inherit = 'mrp.bom'

    ply_ids = fields.One2many('velocity_composite.ply', 'bom_id', string='Ply Information', copy=True)
