# -*- coding: utf-8 -*-
{
    'name': "Eval Sheet",
    'version': '19.0.1',
    'category': 'CRM',
    'author': 'TeamUp4Solutions, TaxDotCom',
    'website': 'http://taxdotcom.org/',
    'maintainer': 'Muhammad Umar',

    # any module necessary for this one to work correctly
    'depends': ['base', 'product', 'crm', 'sale_management', 'purchase', 'account', 'stock', 'mail', 'portal', 'sale'],

    # always loaded
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',

        'data/stage_data.xml',
        'data/selection_data.xml',
        'data/ir_sequence.xml',
        'data/ir_action_data.xml',
        'data/temp_data.xml',
        'data/probability_range_data.xml',

        'views/probability_range_views.xml',
        'views/views.xml',
        'views/product_views.xml',
        'views/crm_form.xml',
        'views/integration_views.xml',
        'views/partner.xml',
        'views/stages.xml',
        'views/managers.xml',
        'views/sequence.xml',
        'views/client_industry.xml',

        'wizards/assign_salesperson_to_eval_sheets.xml',
    ],
    'assets': {
        'web.assets_backend': [
            ('append', 'ts_eval_sheet/static/src/css/custom.scss'),
        ],
    },
    # 'qweb': ['static/many2many_checkboxes.xml', ],
    'installable': True,
    'application': True,
    'auto_install': False,
    'price': 30.00,
    'currency': 'EUR',
    'license': 'OPL-1',
}
