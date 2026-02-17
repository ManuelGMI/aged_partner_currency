# -*- coding: utf-8 -*-
{
    'name': "Global Purchase Discount",
    'summary': """
        Apply a global discount on Purchase Orders""",
    'description': """
        Apply a global discount on Purchase Orders
    """,
    'author': 'G MONTERREY INDUSTRIAL',
    'company': 'G MONTERREY INDUSTRIAL',
    'maintainer': 'G MONTERREY INDUSTRIAL',
    'website': 'https://www.grupomi.com',
    'category': 'Inventory/Purchase',
    'version': '18.0.1.0.0',
    'depends': ['purchase'],
    'data': [
        'views/purchase_views.xml',
        'report/purchase_order_templates.xml',
    ],
    'images': [
        'static/description/banner.jpg',
    ],
    'license': 'LGPL-3',
}
