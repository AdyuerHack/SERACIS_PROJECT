{
    'name': 'VitalSync Medical Exams',
    'version': '14.0.1.0.0',
    'category': 'Human Resources',
    'summary': 'Integration with VitalSync for Medical Exams',
    'depends': ['hr'],
    'data': [
        'security/ir.model.access.csv',
        'views/medical_exam_views.xml',
        'views/hr_employee_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
