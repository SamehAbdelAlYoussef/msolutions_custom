{
    'name': 'MS HR',
    'summary': 'Global HR rules: attendance overtime and lateness, leave notice, configurable sanctions engine',
    'version': '19.0.1.0.0',
    'category': 'Human Resources/Attendances',
    'author': 'Msolutions',
    'license': 'LGPL-3',
    'depends': ['hr', 'hr_attendance', 'hr_holidays'],
    'data': [
        'security/ir.model.access.csv',
        'views/res_company_views.xml',
        'views/hr_employee_views.xml',
        'views/hr_attendance_views.xml',
        'views/ms_hr_violation_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
