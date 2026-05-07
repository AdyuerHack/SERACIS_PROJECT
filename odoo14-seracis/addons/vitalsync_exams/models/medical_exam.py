from odoo import models, fields, api

class MedicalExam(models.Model):
    _name = 'vitalsync.medical.exam'
    # Use mail thread features if needed, here keeping it simple
    _description = 'Examen Medico VitalSync'

    employee_id = fields.Many2one('hr.employee', string='Empleado', required=True)
    exam_date = fields.Date(string='Fecha', required=True, default=fields.Date.context_today)
    exam_type = fields.Selection([
        ('ingreso', 'Ingreso'),
        ('periodico', 'Periódico'),
        ('egreso', 'Egreso')
    ], string='Tipo de Examen', required=True)
    
    result = fields.Selection([
        ('apto', 'Apto'),
        ('apto_restriccion', 'Apto con restricciones'),
        ('no_apto', 'No apto')
    ], string='Resultado', required=True)
    
    description = fields.Text(string='Notas / Recomendaciones')
    vitalsync_id = fields.Char(string='VitalSync Reference ID')
