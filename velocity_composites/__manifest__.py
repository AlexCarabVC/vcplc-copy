# -*- coding: utf-8 -*-
{
    "name": "Velocity Composites UK",
    "version": "16.0.1",
    "author": "Smart IT Ltd",
    "category": "Other",
    "summary": "velocityplc",
    'description': "Custom module for Velocity Composites UK developed by Smart IT Ltd",
    'maintainer': "Smart IT Ltd",
    'website': 'smart-ltd.co.uk',
    'images': [],
    "depends": ['base', 'sale', 'stock', 'mrp', 'sale_stock', 'sale_management', 'purchase_stock', 'project', 'velocity_composite'],
    "data": [
        "views/sale_order_views.xml",
        'views/blanket_orders_view.xml',
        'views/product_template_views.xml',
        'views/purchase_views.xml',
        'views/mrp_bom_views.xml',
        'views/stock_orderpoint_views.xml',
        'views/ply.xml'
    ],
    'assets': {
        'web.assets_backend': [

        ],
        'web_editor.assets_wysiwyg': [

        ],
    },
    'external_dependencies': {
    },
    "auto_install": True,
    "application": True,
    "installable": True,
}