"""
Adaptador ERP - Capa Anti-Corrupción hacia Odoo 14.
Encapsula toda la comunicación XML-RPC.
El resto de la plataforma JAMÁS importa xmlrpc directamente.
"""

import base64
import logging
import xmlrpc.client
from datetime import datetime

from core.config import settings

logger = logging.getLogger("erp_adapter")


class OdooAdapter:
    """
    Cliente XML-RPC para Odoo 14.
    Provee métodos genéricos (search_read, write, create)
    y métodos de negocio específicos para el flujo SST.
    """

    def __init__(self):
        self.url = settings.ODOO_URL
        self.db = settings.ODOO_DB
        self.user = settings.ODOO_USER
        self.password = settings.ODOO_PASSWORD
        self._uid: int | None = None

    # ─── Autenticación ──────────────────────────────────────────
    def authenticate(self) -> int:
        """Autentica contra Odoo y retorna el UID de la sesión."""
        if self._uid is not None:
            return self._uid

        common = xmlrpc.client.ServerProxy(f"{self.url}/xmlrpc/2/common")
        self._uid = common.authenticate(self.db, self.user, self.password, {})

        if not self._uid:
            raise ConnectionError(
                f"No se pudo autenticar en Odoo ({self.url}). "
                f"Verifica DB='{self.db}', User='{self.user}'."
            )

        logger.info(f"✅ Autenticado en Odoo 14 (uid={self._uid})")
        return self._uid

    # ─── Proxy de modelos ───────────────────────────────────────
    @property
    def _models(self) -> xmlrpc.client.ServerProxy:
        return xmlrpc.client.ServerProxy(f"{self.url}/xmlrpc/2/object")

    def _execute(self, model: str, method: str, *args, **kwargs):
        """Ejecuta un método genérico en un modelo de Odoo."""
        uid = self.authenticate()
        return self._models.execute_kw(
            self.db, uid, self.password, model, method, *args, **kwargs
        )

    # ─── Métodos genéricos ──────────────────────────────────────
    def search_read(
        self, model: str, domain: list, fields: list, limit: int = 0
    ) -> list[dict]:
        """Busca y lee registros de un modelo Odoo."""
        return self._execute(
            model,
            "search_read",
            [domain],
            {"fields": fields, "limit": limit},
        )

    def write(self, model: str, record_id: int, vals: dict) -> bool:
        """Actualiza un registro existente."""
        return self._execute(model, "write", [[record_id], vals])

    def create(self, model: str, vals: dict) -> int:
        """Crea un nuevo registro y retorna su ID."""
        return self._execute(model, "create", [vals])

    # ─── Métodos específicos del flujo SST ──────────────────────

    def get_random_employee(self) -> dict | None:
        """
        Trae 1 empleado al azar de hr.employee para la demo.
        Retorna dict con {id, name, identification_id} o None.
        """
        employees = self.search_read(
            model="hr.employee",
            domain=[],
            fields=["id", "name", "identification_id"],
            limit=5,
        )
        if not employees:
            logger.warning("⚠️ No se encontraron empleados en Odoo.")
            return None

        # Toma el primero disponible
        emp = employees[0]
        logger.info(f"👤 Empleado seleccionado: {emp['name']} (ID: {emp['id']})")
        return {
            "id": emp["id"],
            "name": emp["name"],
            "identification_id": emp.get("identification_id") or "SIN-DOCUMENTO",
        }

    def get_all_employees(self) -> list[dict]:
        """
        Trae todos los empleados activos de Odoo con campos relevantes para SST.
        Retorna lista de dicts con {id, name, identification_id, job_title}.
        """
        employees = self.search_read(
            model="hr.employee",
            domain=[],
            fields=["id", "name", "identification_id", "job_title"],
            limit=0,  # Sin límite — traer todos
        )
        logger.info(f"👥 {len(employees)} empleados obtenidos de Odoo.")
        result = []
        for emp in employees:
            result.append({
                "id": emp["id"],
                "name": emp["name"],
                "identification_id": emp.get("identification_id") or "SIN-DOCUMENTO",
                "job_title": emp.get("job_title") or "Sin cargo",
            })
        return result

    def post_chatter_message(self, employee_id: int, body: str) -> int:
        """
        Publica un mensaje en el chatter (hilo de conversación)
        de un empleado en Odoo 14 usando mail.message.
        """
        message_id = self.create(
            model="mail.message",
            vals={
                "model": "hr.employee",
                "res_id": employee_id,
                "body": f"<p>🤖 <strong>[VitalSync]</strong> {body}</p>",
                "message_type": "comment",
                "subtype_id": 1,  # Discussions subtype
            },
        )
        logger.info(
            f"💬 Mensaje publicado en chatter de empleado #{employee_id} "
            f"(message_id={message_id})"
        )
        return message_id

    def attach_file(
        self, employee_id: int, filename: str, file_bytes: bytes
    ) -> int:
        """
        Sube un archivo adjunto (PDF) al perfil de un empleado
        en Odoo 14 usando ir.attachment.
        """
        file_b64 = base64.b64encode(file_bytes).decode("utf-8")
        attachment_id = self.create(
            model="ir.attachment",
            vals={
                "name": filename,
                "type": "binary",
                "datas": file_b64,
                "res_model": "hr.employee",
                "res_id": employee_id,
                "mimetype": "application/pdf",
            },
        )
        logger.info(
            f"📎 Archivo '{filename}' adjuntado al empleado #{employee_id} "
            f"(attachment_id={attachment_id})"
        )
        return attachment_id

    def find_employee_by_document(self, document: str) -> dict | None:
        """Busca un empleado por su documento (cédula)."""
        domain = [('identification_id', '=', document)]
        fields = ['id', 'name', 'job_title', 'department_id', 'identification_id']
        employees = self.search_read('hr.employee', domain, fields, limit=1)
        return employees[0] if employees else None

    def is_employee_active(self, employee_id: int) -> bool:
        """Verifica explícitamente si un empleado está activo en Odoo."""
        domain = [('id', '=', employee_id), '|', ('active', '=', True), ('active', '=', False)]
        fields = ['active']
        employees = self.search_read('hr.employee', domain, fields, limit=1)
        if employees:
            return employees[0].get('active', False)
        return False

    # ═══════════════════════════════════════════════════════════════
    #   MÉDICOS / SST OPERATIONS
    # ═══════════════════════════════════════════════════════════════

    def create_medical_exam(self, employee_id: int, exam_date: str, exam_type: str, result: str, description: str) -> int:
        """
        Crea un registro de examen médico en el módulo vitalsync_exams de Odoo.
        """
        vals = {
            "employee_id": employee_id,
            "exam_date": exam_date,
            "exam_type": exam_type,
            "result": result,
            "description": description,
            "vitalsync_id": f"VS-{datetime.now().strftime('%Y%m%d%H%M%S')}"
        }
        exam_id = self.create(model="vitalsync.medical.exam", vals=vals)
        logger.info(f"🩺 Examen médico creado para empleado #{employee_id} (exam_id={exam_id})")
        return exam_id

    def get_last_medical_exam(self, employee_id: int) -> dict | None:
        """
        Trae el último examen médico registrado en Odoo para un empleado.
        """
        # Traemos todos y ordenamos en Python
        exams = self.search_read(
            model="vitalsync.medical.exam",
            domain=[["employee_id", "=", employee_id]],
            fields=["id", "exam_date", "exam_type", "result"],
            limit=0,
        )
        if not exams:
            return None
        
        # Ordenar por fecha descendente
        exams.sort(key=lambda x: x.get("exam_date", ""), reverse=True)
        return exams[0]

    def send_scheduling_alert(self, employee_id: int, employee_name: str, employee_document: str, tipo_examen: str, motivo: str) -> bool:
        """
        Envía una alerta al chatter de Odoo para que el área de Programación
        coordine la fecha del examen médico con el cliente y el vigilante.
        """
        try:
            self.post_chatter_message(
                employee_id,
                f"🚨 <b>ALERTA SST — EXAMEN MÉDICO REQUERIDO</b><br/>"
                f"<b>Vigilante:</b> {employee_name}<br/>"
                f"<b>Cédula:</b> {employee_document}<br/>"
                f"<b>Tipo de examen:</b> {tipo_examen}<br/>"
                f"<b>Motivo:</b> {motivo}<br/><br/>"
                f"📅 <b>ACCIÓN REQUERIDA:</b> El área de Programación debe coordinar "
                f"con el cliente y el vigilante una fecha para el examen médico, "
                f"y registrarla en el campo <i>'Fecha Examen Confirmada'</i> "
                f"de este empleado en Odoo.<br/>"
                f"<i>Una vez registrada la fecha, VitalSync generará automáticamente "
                f"el link de citación para el vigilante.</i>"
            )
            logger.info(f"📢 Alerta de programación enviada a Odoo para {employee_name} (#{employee_id})")
            return True
        except Exception as e:
            logger.error(f"Error enviando alerta de programación a Odoo para {employee_name}: {e}")
            return False

    def check_confirmed_exam_date(self, employee_id: int) -> str | None:
        """
        Lee el campo x_exam_confirmed_date del empleado en Odoo.
        Este campo lo llena el área de Programación cuando coordinan la fecha.
        Retorna la fecha como string YYYY-MM-DD o None si no está confirmada.
        """
        try:
            records = self.search_read(
                model="hr.employee",
                domain=[["id", "=", employee_id]],
                fields=["x_exam_confirmed_date"],
                limit=1,
            )
            if records and records[0].get("x_exam_confirmed_date"):
                fecha = records[0]["x_exam_confirmed_date"]
                # Si es False (campo vacío en Odoo), retornar None
                if fecha is False:
                    return None
                return fecha
        except Exception as e:
            logger.warning(f"No se pudo leer fecha confirmada de Odoo para empleado #{employee_id}: {e}")
        return None

    def clear_confirmed_exam_date(self, employee_id: int) -> bool:
        """
        Limpia el campo x_exam_confirmed_date después de procesarlo,
        para evitar que se procese de nuevo en el siguiente polling.
        """
        try:
            self.write("hr.employee", employee_id, {"x_exam_confirmed_date": False})
            logger.info(f"🧹 Campo x_exam_confirmed_date limpiado para empleado #{employee_id}")
            return True
        except Exception as e:
            logger.error(f"Error limpiando campo de fecha confirmada para empleado #{employee_id}: {e}")
            return False

# ─── Instancia global ──────────────────────────────────────────
odoo = OdooAdapter()

