from odoo import models, fields


class HrEmployeeVitalSync(models.Model):
    _inherit = 'hr.employee'

    x_exam_confirmed_date = fields.Date(
        string='Fecha Examen Confirmada',
        help='Fecha confirmada por el área de Programación para el examen médico. '
             'Al llenar este campo, VitalSync generará automáticamente el link '
             'de citación para el vigilante.',
    )
