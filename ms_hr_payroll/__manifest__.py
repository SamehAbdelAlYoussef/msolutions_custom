{
    'name': 'MS HR Payroll',
    'summary': 'Connects attendance overtime, sanctions and unpaid leave to payslips on the Community payroll engine',
    'version': '19.0.1.1.0',
    'category': 'Human Resources/Payroll',
    'author': 'Msolutions',
    'license': 'LGPL-3',
    'depends': ['payroll', 'ms_hr'],
    'data': [
        'views/res_company_views.xml',
        'views/hr_payslip_run_views.xml',
        'views/hr_payslip_views.xml',
        'data/payrun_names_data.xml',
        'data/payroll_structure_data.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
