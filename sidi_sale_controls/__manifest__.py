{
    'name': "Sale Order Payment and Delivery Controls",
    'summary': "Full payment before confirming a sale order, delivery before invoicing it",
    'description': """
Sale Order Payment and Delivery Controls
========================================
* A sale order can only be confirmed once it is paid up to its "Confirm On (%)"
  (100% by default). Users of the group "Allow to modify SO confirm percent"
  confirm without that check.
* The "Create Invoice" button only shows once the deliveries of the order are
  done and there is something to invoice. It no longer delivers the order by
  itself: it creates a draft invoice and opens it.
* After a return of invoiced goods, the same button creates the draft credit
  note.
    """,
    'author': "Msolutions",
    'category': 'Sales/Sales',
    'version': '19.0.1.1.0',
    'license': 'LGPL-3',
    'depends': ['sales_orders_payment_follow', 'sale_stock'],
    'data': [
        'views/sale_order_views.xml',
    ],
    'installable': True,
}
