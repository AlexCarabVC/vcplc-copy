# -*- coding: utf-8 -*-
# Part of Browseinfo. See LICENSE file for full copyright and licensing details.
{
    'name': 'Auto Generate serial/lot number from Manufacturing order in odoo',
    'version': '16.0.1.0',
    'category': 'Manufacturing',
    "author": "BROWSEINFO",
    'sequence': 15,
    'summary': 'Auto Generate lot number in manufacturing auto serial number generate serial from MO auto lot generation auto lot number create auto lot from MO auto lot create lot auto generate lot for manufacturing auto generate serial for mrp Automatic lot creation',
    'description': """ Generate serial/lot number based from MO in odoo

    Manufacturing Auto Generate serial number from Manufacturing order Generate serial/lot number based on MO in odoo Automatic Generation of lot number from Manufacturing order
    Manufacturing Auto Generate lot number from Manufacturing order Manufacturing order based serial/lot number
    Manufacturing order Generate serial/lot number in odoo Manufacturing Automatic Generate serial number from Manufacturing order 
    Manufacturing order Automatic Generate serial number based on Manufacturing order Generate serial number from work order in odoo,
	
    Manufacturing Automatic Generate lot number from Manufacturing order 
    Generate lot number based upon workorder create lot number based upon workorder allocate lot number from work order , 
	
Generate serial number from Manufacturing order Generate serial number in Manufacturing in odoo lot number in manufacturing order 
Manufacturing order Auto Generate serial number from MO Manufacturing order Auto Generate lot number from MO
    Manufacturing order Automatic Generate serial number from MO
    Manufacturing order Automatic Generate lot number from MO
    manufacturing serial number generate
    manufacturing lot number generate
    manufacturing serial tracibility
Generate serial/lot number in Manufacturing order Generate serial/lot number in MO Generate serial number in mo
Generate lot number in mo serial/lot number in Manufacturing order lot number in manufacturing order 
serial number in Manufacturing order auto serial number generation from manufacturing
Manufacturing Auto generation serial number from Manufacturing order Manufacturing Auto generation lot number from Manufacturing order
Manufacturing Automatic generation serial number from Manufacturing order Manufacturing Automatic generation lot number from Manufacturing order


    """,
    'website': 'https://www.browseinfo.com/demo-request?app=bi_mo_serial_no&version=16&edition=Community',
    'depends': ['base','mrp'],
    'data': [
                'security/ir.model.access.csv',
                'views/res_config_setting_views.xml',
                'views/mrp_production_view.xml',
                'wizard/product_produce_view.xml',
            ],
        'assets':{
                'web.assets_backend':[
                    'bi_mo_serial_no/static/src/css/create_batch_css.css',

                ]
            },
    'demo': [],
    'css': [],
    'license':'OPL-1',
    'installable': True,
    'auto_install': False,
    'application': True,
    "price": 19,
    "currency": 'EUR',
    "live_test_url":'https://www.browseinfo.com/demo-request?app=bi_mo_serial_no&version=16&edition=Community',
    "images":['static/description/Banner.gif'],
}
