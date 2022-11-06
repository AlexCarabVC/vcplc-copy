# -*- coding: utf-8 -*-
# from odoo import http


# class VelocityComposite(http.Controller):
#     @http.route('/velocity_composite/velocity_composite', auth='public')
#     def index(self, **kw):
#         return "Hello, world"

#     @http.route('/velocity_composite/velocity_composite/objects', auth='public')
#     def list(self, **kw):
#         return http.request.render('velocity_composite.listing', {
#             'root': '/velocity_composite/velocity_composite',
#             'objects': http.request.env['velocity_composite.velocity_composite'].search([]),
#         })

#     @http.route('/velocity_composite/velocity_composite/objects/<model("velocity_composite.velocity_composite"):obj>', auth='public')
#     def object(self, obj, **kw):
#         return http.request.render('velocity_composite.object', {
#             'object': obj
#         })
