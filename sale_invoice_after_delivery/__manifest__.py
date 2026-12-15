{
    'name': "Sale Invoice After Delivery",
    'summary': "Show Create Invoice on a sale order only once its delivery is validated",
    'description': """
Sale Invoice After Delivery
===========================
The "Create Invoice" button of a sale order stays hidden until the delivery of
the order is validated, and it no longer delivers the order by itself.
Orders of services only, which have nothing to deliver, can be invoiced once
they are confirmed.
    """,
    'author': "Msolutions",
    'category': 'Sales/Sales',
    'version': '19.0.1.0.0',
    'license': 'LGPL-3',
    'depends': ['sales_orders_payment_follow', 'sale_stock'],
    'data': [
        'views/sale_order_views.xml',
    ],
    'installable': True,
}
