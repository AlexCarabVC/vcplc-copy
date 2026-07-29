# -*- coding: utf-8 -*-
{
    'name': "Velocity Composites",

    'summary': """
        """,

    'description': """
    """,

    'author': "Akarigo",
    'website': "https://www.Akarigo.com",

    # Categories can be used to filter modules in modules listing
    # Check https://github.com/odoo/odoo/blob/15.0/odoo/addons/base/data/ir_module_category_data.xml
    # for the full list
    'category': 'Customizations/Studio',
    'version': '0.1',

    # any module necessary for this one to work correctly
    'depends': ['base', 
                'base_automation',
                'mrp', 
                'purchase', 
                'purchase_stock', 
                'stock', 
                'product', 
                'maintenance',
                'crm',
                'project',
                'mrp_plm',
                'sale',
                'sale_management',
                'mail',
                'sales_team',
                'product_expiry',
                'quality'],

    # always loaded
    'data': [
        'data/mail_template.xml',
        'data/ir_sequence.xml',
        'data/base_automation.xml',
        'data/server_actions.xml',
        'data/ir_crons.xml',
        'data/invoice_print_action.xml',
        
        'security/security_groups.xml',
        'security/ir.model.access.csv',
        'views/platform.xml',
        'views/industry.xml',
        'views/product_categories.xml',
        'views/product_specifications.xml',
        'views/product_types.xml',
        'views/ply.xml',
        'views/product.xml',
        'views/freezer_logs.xml',
        'views/stock_locations.xml',
        'views/maintenance_equipments.xml',
        'views/stock_move_line.xml',
        'views/stock_lots.xml',
        'views/mrp_production.xml',
        'views/stock_picking.xml',
        'views/mrp_nest.xml',
        'views/purchase_orders.xml',
        'views/projects.xml',
        'views/crm.xml',
        'views/sale_order.xml',
        'views/blanket_orders.xml',
        'views/stock_picking_type.xml',
        'views/account_move.xml',
        'views/res_users.xml',
        'views/res_company.xml',
        'views/operation_master.xml',
        'views/mrp_nest_views.xml',
        'views/quality_alert_search.xml', # QA Search for Name functionality
        
        'wizards/views/mrp_order_selection_view.xml',
        'wizards/views/nest_closure.xml',
        'reports/views/report_layout.xml',
        'reports/views/order_sheet_ply_check_report.xml',
        'reports/views/order_sheet_ply_check_report_BLY.xml',
        'reports/views/order_sheet_ply_check_report_consumable.xml',  # 👈 New - Consumbale JS
        'reports/views/order_sheet_ply_check_report_consumable_BLY.xml',
        'reports/views/order_sheet_ply_check_report_replacement_ply.xml', # 👈 New - Replacement Ply JS
        'reports/views/order_sheet_ply_check_report_replacement_ply_BLY.xml',
        'reports/views/ply_report.xml',
        'reports/views/report_roll_passport.xml',
        'reports/views/report_kit_passport.xml',
        'reports/views/report_mo_kit_passport.xml',
        
        'reports/views/delivery_note.xml',
        'reports/views/delivery_note_template.xml',
        'reports/views/delivery_note_report.xml',
        'reports/views/delivery_note_nobarcode.xml',            
        'reports/views/delivery_note_nobarcode_template.xml',  
        'reports/views/delivery_note_nobarcode_report.xml',

        'reports/views/delivery_note_ABA.xml',
        'reports/views/delivery_note_template_ABA.xml',
        'reports/views/delivery_note_report_ABA.xml',
        'reports/views/delivery_note_nobarcode_ABA.xml',
        'reports/views/delivery_note_nobarcode_template_ABA.xml',
        'reports/views/delivery_note_nobarcode_report_ABA.xml',

        'reports/views/delivery_summary_template.xml',
        'reports/views/delivery_summary_report.xml',
        'reports/views/report_purchaseorder.xml',
        'reports/views/invoice_report.xml',
        'reports/views/report_saleorder.xml',
        'reports/views/finished_goods_dymolabel_template.xml',
        'reports/views/finished_goods_dymolabel_report.xml',
        'reports/views/report_40_label_uk.xml',
        'reports/views/report_40_label_uk_action.xml',
        'reports/views/report_40_label_us.xml',
        'reports/views/report_40_label_us_action.xml',
        'views/menu_items.xml',
        'views/res_partner_views.xml',
        'views/res_bank_views.xml',
        'views/monthly_inventory_report_mail_templates.xml',
        'reports/views/mkt_serial_label.xml',
        'reports/views/paperformat_frozen_kit.xml',
        'reports/views/report_frozen_kit_page.xml',
        'reports/views/report_frozen_kit_action.xml',
        "reports/views/rolled_ply_label.xml",
        "reports/views/masterkit_label_sp.xml",
        "reports/views/masterkit_label_en.xml",
        "reports/views/finished_goods_delivery_label.xml",
        "reports/views/subkit_label_bag_count.xml",
    ],
    'application': True
}
