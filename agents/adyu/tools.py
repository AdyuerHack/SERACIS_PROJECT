"""
══════════════════════════════════════════════════════════════════
  ADYU Agent Tools — VitalSync SST
  Funciones ejecutables por el agente IA para monitorear y
  controlar el flujo de exámenes médicos ocupacionales.
══════════════════════════════════════════════════════════════════
"""

import logging
import uuid
from datetime import datetime

from sqlalchemy.orm import Session

from core.config import settings
from integrations.odoo_adapter import odoo
from core.event_bus import Events, event_bus, activity_feed
from core.models import (
    AptitudMedica,
    AuditLog,
    CasoSST,
    EstadoCaso,
    TipoToken,
    TokenSST,
    get_db,
    registrar_evento,
)

logger = logging.getLogger("agent_tools")


# ═══════════════════════════════════════════════════════════════
#   TOOL DEFINITIONS (para Gemini Function Calling)
# ═══════════════════════════════════════════════════════════════

TOOL_DECLARATIONS = [
    {
        "name": "get_system_status",
        "description": (
            "Obtiene el estado general del sistema SST: total de casos, "
            "cuántos están programados, en espera, con resultado, cerrados, "
            "porcentaje de compliance, y alertas SLA activas. "
            "Usar cuando el usuario pregunta por el estado del sistema, "
            "resumen, KPIs, o cómo van las cosas."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "get_case_detail",
        "description": (
            "Obtiene el detalle completo de un caso SST específico incluyendo "
            "su audit trail (timeline de eventos). Usar cuando preguntan por "
            "un caso en particular, un empleado específico, o el historial de un caso."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "caso_id": {
                    "type": "integer",
                    "description": "ID del caso SST a consultar",
                },
            },
            "required": ["caso_id"],
        },
    },
    {
        "name": "get_alerts",
        "description": (
            "Lista las alertas activas: casos con SLA vencido (>3 días sin avanzar) "
            "y excepciones médicas (NO APTO o con restricciones). "
            "Usar cuando preguntan por alertas, problemas, SLA, peligros, "
            "o casos que requieren atención."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "get_pending_actions",
        "description": (
            "Lista todas las acciones pendientes en el sistema: firmas de "
            "citación pendientes, firmas de recomendaciones pendientes, y "
            "casos esperando resultado médico. "
            "Usar cuando preguntan qué falta por hacer, qué está pendiente, "
            "o qué acciones se requieren."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "trigger_job_programacion",
        "description": (
            "Ejecuta el Job de programación (Paso 1 del flujo): lee un empleado "
            "de Odoo, crea un caso SST y genera el link mágico de citación. "
            "Usar SOLO cuando el usuario explícitamente pide ejecutar el job, "
            "programar un examen, o iniciar un nuevo caso."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "trigger_email_sync",
        "description": (
            "Ejecuta la sincronización de correos (Paso 3 del flujo): lee la "
            "bandeja IMAP, descarga PDFs médicos y los procesa con Gemini IA. "
            "Usar SOLO cuando el usuario pide sincronizar correos, revisar "
            "la bandeja, o procesar resultados médicos."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "generate_compliance_report",
        "description": (
            "Genera un reporte de compliance SST con estadísticas detalladas, "
            "listado de casos por estado, y métricas de rendimiento. "
            "Usar cuando piden un reporte, informe, resumen ejecutivo, "
            "o datos para una presentación."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "get_activity_feed",
        "description": (
            "Obtiene los últimos eventos del sistema (activity feed) para ver "
            "qué ha sucedido recientemente en la plataforma. "
            "Usar cuando preguntan qué pasó recientemente, los últimos movimientos, "
            "o el log de actividad."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "Cantidad máxima de eventos a retornar (default: 10)",
                },
            },
        },
    },
    {
        "name": "search_employee_cases",
        "description": (
            "Busca casos SST por nombre de empleado (búsqueda parcial). "
            "Usar cuando el usuario pregunta por un empleado específico "
            "por nombre, o quiere ver los casos de alguien."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "employee_name": {
                    "type": "string",
                    "description": "Nombre (o parte del nombre) del empleado a buscar",
                },
            },
            "required": ["employee_name"],
        },
    },
    {
        "name": "scan_expirations_tool",
        "description": (
            "Ejecuta un escaneo de vencimientos: lee todos los empleados de Odoo, "
            "compara con el historial local y detecta exámenes vencidos o por vencer. "
            "Crea casos SST automáticamente. Usar cuando piden escanear vencimientos, "
            "detectar exámenes próximos, o revisar quién necesita examen."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "notify_ips_tool",
        "description": (
            "Envía un correo electrónico a la IPS con la lista de empleados "
            "que tienen exámenes PROGRAMADOS pendientes de agendar. "
            "Usar cuando piden notificar a la IPS, enviar correo a la IPS, "
            "o coordinar exámenes con la IPS."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "get_expiration_summary_tool",
        "description": (
            "Obtiene un resumen rápido de vencimientos (semáforo): cuántos "
            "empleados están al día, por vencer, o vencidos. "
            "Usar cuando preguntan por el estado de vencimientos, el semáforo, "
            "o un resumen de compliance de exámenes."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "generate_ai_recommendations_tool",
        "description": (
            "Genera recomendaciones laborales usando IA para un caso SST específico "
            "que ya tiene resultado médico. Usar cuando piden generar recomendaciones "
            "para un caso, o analizar un resultado médico."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "caso_id": {
                    "type": "integer",
                    "description": "ID del caso SST para generar recomendaciones",
                },
            },
            "required": ["caso_id"],
        },
    },
    {
        "name": "validate_guard_scheduling",
        "description": (
            "Valida si un vigilante puede ser programado para un turno "
            "verificando si tiene examenes médicos que choquen, es NO APTO, "
            "o requiere ayuno. Usar cuando preguntan si se puede agendar a alguien."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "employee_document": {
                    "type": "string",
                    "description": "Documento/Cédula del vigilante."
                },
                "proposed_date_time": {
                    "type": "string",
                    "description": "Fecha del turno propuesto en formato YYYY-MM-DD."
                }
            },
            "required": ["employee_document", "proposed_date_time"]
        }
    },
    {
        "name": "trigger_daily_briefing",
        "description": (
            "Genera y envía el Daily Briefing de ADYU al responsable SST por correo. "
            "El briefing incluye un análisis ejecutivo del estado del sistema, alertas, "
            "KPIs y recomendaciones del día generadas por IA. "
            "Usar cuando el usuario pide el briefing, el resumen del día, "
            "enviar el reporte matutino, o 'envíame el briefing'."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
        },
    },
    # ─── v4: Tools del Motor de Decisiones y NEXUS ──────────────
    {
        "name": "get_priority_queue",
        "description": (
            "Obtiene la cola priorizada de casos SST ordenados por score de urgencia (0-100). "
            "Muestra qué caso atender primero y por qué. "
            "Usar cuando preguntan: '¿qué caso es más urgente?', '¿a quién atiendo primero?', "
            "'prioridades', 'cola de trabajo', 'ranking de casos'."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "evaluate_case_urgency",
        "description": (
            "Evalúa la urgencia detallada de un caso específico: su score, "
            "desglose de factores, y si necesita escalamiento. "
            "Usar cuando preguntan: '¿qué tan urgente es el caso X?', "
            "'¿por qué tiene ese score?', 'detalle de prioridad del caso X'."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "caso_id": {
                    "type": "integer",
                    "description": "ID del caso SST a evaluar",
                },
            },
            "required": ["caso_id"],
        },
    },
    {
        "name": "get_nexus_report",
        "description": (
            "Obtiene el último reporte del agente supervisor NEXUS: salud del sistema, "
            "anomalías detectadas, acciones autónomas tomadas, y alertas enviadas. "
            "Usar cuando preguntan: '¿qué encontró NEXUS?', 'estado del supervisor', "
            "'reporte de supervisión', '¿hay anomalías?', 'salud del sistema'."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "get_system_anomalies",
        "description": (
            "Lista las anomalías activas detectadas por NEXUS: casos duplicados, "
            "tokens vencidos, datos inconsistentes, etc. "
            "Usar cuando preguntan: '¿hay problemas?', 'anomalías', "
            "'errores del sistema', '¿qué está mal?'."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
        },
    },
]


# ═══════════════════════════════════════════════════════════════
#   TOOL IMPLEMENTATIONS
# ═══════════════════════════════════════════════════════════════

def _get_db_session() -> Session:
    """Crea una sesión de BD para uso en tools."""
    gen = get_db()
    return next(gen)


def _sla_days(caso: CasoSST) -> int:
    """Días transcurridos desde la creación del caso."""
    return (datetime.utcnow() - caso.created_at).days


def get_system_status() -> dict:
    """Resumen ejecutivo del estado del sistema."""
    db = _get_db_session()
    try:
        casos = db.query(CasoSST).all()
        total = len(casos)
        if total == 0:
            return {
                "status": "SISTEMA VACÍO",
                "message": "No hay casos registrados. El sistema está limpio.",
                "total": 0,
            }

        programados = sum(1 for c in casos if c.estado == EstadoCaso.PROGRAMADO)
        en_espera = sum(1 for c in casos if c.estado == EstadoCaso.ESPERANDO_RESULTADO)
        con_resultado = sum(1 for c in casos if c.estado == EstadoCaso.RESULTADO_RECIBIDO)
        cerrados = sum(1 for c in casos if c.estado == EstadoCaso.CERRADO)
        compliance = round((cerrados / total * 100) if total > 0 else 0)

        # SLA breaches
        sla_breaches = [
            {"id": c.id, "employee": c.employee_name, "days": _sla_days(c), "estado": c.estado}
            for c in casos
            if c.estado in (EstadoCaso.PROGRAMADO, EstadoCaso.ESPERANDO_RESULTADO)
            and _sla_days(c) >= 3
        ]

        # Excepciones médicas activas
        exceptions = [
            {"id": c.id, "employee": c.employee_name, "concepto": c.concepto_medico, "restricciones": c.restricciones}
            for c in casos
            if c.concepto_medico and ("NO APTO" in c.concepto_medico.upper() or "RESTRICCIONES" in c.concepto_medico.upper())
        ]

        return {
            "status": "OPERACIONAL",
            "total_casos": total,
            "programados": programados,
            "esperando_resultado": en_espera,
            "resultado_recibido": con_resultado,
            "cerrados": cerrados,
            "compliance_porcentaje": compliance,
            "alertas_sla": len(sla_breaches),
            "sla_breaches": sla_breaches[:5],
            "excepciones_medicas": len(exceptions),
            "excepciones": exceptions[:5],
        }
    finally:
        db.close()


def get_case_detail(caso_id: int) -> dict:
    """Detalle de un caso + audit trail."""
    db = _get_db_session()
    try:
        caso = db.query(CasoSST).filter(CasoSST.id == caso_id).first()
        if not caso:
            return {"error": f"Caso #{caso_id} no encontrado."}

        logs = (
            db.query(AuditLog)
            .filter(AuditLog.caso_id == caso_id)
            .order_by(AuditLog.created_at.desc())
            .all()
        )

        tokens = {t.tipo: t for t in caso.tokens}

        return {
            "caso_id": caso.id,
            "employee_name": caso.employee_name,
            "employee_document": caso.employee_document,
            "estado": caso.estado,
            "concepto_medico": caso.concepto_medico or "Pendiente",
            "restricciones": caso.restricciones or "Ninguna",
            "created_at": caso.created_at.strftime("%d/%m/%Y %H:%M"),
            "dias_transcurridos": _sla_days(caso),
            "firma_citacion": "✅ Firmado" if tokens.get(TipoToken.CITACION) and tokens[TipoToken.CITACION].usado else "⏳ Pendiente",
            "firma_recomendaciones": "✅ Firmado" if tokens.get(TipoToken.RECOMENDACION) and tokens[TipoToken.RECOMENDACION].usado else "⏳ Pendiente",
            "audit_trail": [
                {
                    "accion": log.accion,
                    "detalle": log.detalle,
                    "fecha": log.created_at.strftime("%d/%m/%Y %H:%M:%S"),
                }
                for log in logs[:15]
            ],
        }
    finally:
        db.close()


def get_alerts() -> dict:
    """Alertas activas: SLA vencido + excepciones médicas."""
    db = _get_db_session()
    try:
        casos = db.query(CasoSST).all()

        sla_alerts = []
        for c in casos:
            if c.estado in (EstadoCaso.PROGRAMADO, EstadoCaso.ESPERANDO_RESULTADO):
                days = _sla_days(c)
                if days >= 3:
                    sla_alerts.append({
                        "tipo": "🔴 SLA VENCIDO",
                        "caso_id": c.id,
                        "employee": c.employee_name,
                        "estado": c.estado,
                        "dias": days,
                        "urgencia": "CRITICO" if days >= 7 else "ALTO",
                    })

        medical_alerts = []
        for c in casos:
            if c.concepto_medico and ("NO APTO" in c.concepto_medico.upper() or "RESTRICCIONES" in c.concepto_medico.upper()):
                medical_alerts.append({
                    "tipo": "⚠️ EXCEPCIÓN MÉDICA",
                    "caso_id": c.id,
                    "employee": c.employee_name,
                    "concepto": c.concepto_medico,
                    "restricciones": c.restricciones,
                })

        total_alerts = len(sla_alerts) + len(medical_alerts)
        return {
            "total_alertas": total_alerts,
            "estado": "🟢 SIN ALERTAS" if total_alerts == 0 else f"🔴 {total_alerts} ALERTA(S) ACTIVA(S)",
            "alertas_sla": sla_alerts,
            "alertas_medicas": medical_alerts,
        }
    finally:
        db.close()


def get_pending_actions() -> dict:
    """Acciones pendientes por tomar."""
    db = _get_db_session()
    try:
        casos = db.query(CasoSST).all()

        pending_citations = []
        pending_recommendations = []
        awaiting_results = []

        for c in casos:
            tokens = {t.tipo: t for t in c.tokens}

            if c.estado == EstadoCaso.PROGRAMADO:
                cit_token = tokens.get(TipoToken.CITACION)
                if cit_token and not cit_token.usado:
                    pending_citations.append({
                        "caso_id": c.id,
                        "employee": c.employee_name,
                        "link": f"{settings.BASE_URL}/webapp/firmar-citacion/{cit_token.token}",
                        "dias_esperando": _sla_days(c),
                    })

            elif c.estado == EstadoCaso.ESPERANDO_RESULTADO:
                awaiting_results.append({
                    "caso_id": c.id,
                    "employee": c.employee_name,
                    "dias_esperando": _sla_days(c),
                })

            elif c.estado == EstadoCaso.RESULTADO_RECIBIDO:
                rec_token = tokens.get(TipoToken.RECOMENDACION)
                if rec_token and not rec_token.usado:
                    pending_recommendations.append({
                        "caso_id": c.id,
                        "employee": c.employee_name,
                        "concepto": c.concepto_medico,
                        "link": f"{settings.BASE_URL}/webapp/firmar-recomendaciones/{rec_token.token}",
                    })

        total = len(pending_citations) + len(pending_recommendations) + len(awaiting_results)
        return {
            "total_pendientes": total,
            "firmas_citacion_pendientes": pending_citations,
            "resultado_medico_pendiente": awaiting_results,
            "firmas_recomendacion_pendientes": pending_recommendations,
        }
    finally:
        db.close()


def trigger_job_programacion() -> dict:
    """Ejecuta el Paso 1: Programa un examen médico."""
    db = _get_db_session()
    try:
        # Leer empleado de Odoo
        try:
            employee = odoo.get_random_employee()
        except Exception as e:
            return {"error": f"No se pudo conectar a Odoo: {str(e)}"}

        if not employee:
            return {"error": "No hay empleados en Odoo. Crea al menos 1 en el módulo de Empleados."}

        # Crear caso
        caso = CasoSST(
            odoo_employee_id=employee["id"],
            employee_name=employee["name"],
            employee_document=employee["identification_id"],
            estado=EstadoCaso.PROGRAMADO,
        )
        db.add(caso)
        db.commit()
        db.refresh(caso)

        # Token de citación
        token_str = uuid.uuid4().hex
        token = TokenSST(caso_id=caso.id, token=token_str, tipo=TipoToken.CITACION)
        db.add(token)
        db.commit()

        registrar_evento(db, caso.id, "📋 Caso creado (PROGRAMADO)",
                         f"Empleado '{employee['name']}' sincronizado desde Odoo 14. "
                         f"Cédula: {employee['identification_id']}.")
        registrar_evento(db, caso.id, "🔗 Link de citación generado",
                         "Token mágico creado para firma de citación.")
        registrar_evento(db, caso.id, "🤖 Ejecutado por ADYU Agent",
                         "El agente IA ejecutó el job de programación por solicitud del analista.")

        link = f"{settings.BASE_URL}/webapp/firmar-citacion/{token_str}"
        event_bus.publish(Events.CITATION_CREATED, {
            "caso_id": caso.id,
            "employee_name": employee["name"],
            "link": link,
        })

        return {
            "status": "✅ Job ejecutado exitosamente por ADYU",
            "caso_id": caso.id,
            "empleado": employee["name"],
            "documento": employee["identification_id"],
            "link_citacion": link,
        }
    finally:
        db.close()


async def trigger_email_sync() -> dict:
    """Ejecuta el Paso 3: Sincroniza correos médicos."""
    from email_poller import poll_medical_results
    from doc_intelligence import extract_medical_data

    db = _get_db_session()
    try:
        resultados_correo = await poll_medical_results()

        if not resultados_correo:
            return {"error": "No se encontraron correos no leídos en la bandeja."}

        archivo = resultados_correo[0]
        file_bytes = archivo["data"]
        filename = archivo["filename"]

        extracted = await extract_medical_data(file_bytes, filename)
        cedula = extracted.get("cedula", "NO IDENTIFICADO")
        concepto = extracted.get("concepto", "NO IDENTIFICADO")
        restricciones = extracted.get("restricciones", "NO APLICA")

        # Match con caso local
        caso = db.query(CasoSST).filter(
            CasoSST.employee_document == cedula,
            CasoSST.estado == EstadoCaso.ESPERANDO_RESULTADO,
        ).first()

        if not caso:
            caso = db.query(CasoSST).filter(
                CasoSST.estado == EstadoCaso.ESPERANDO_RESULTADO
            ).first()

        if not caso:
            return {
                "error": "No se encontró un caso en estado ESPERANDO_RESULTADO.",
                "ia_resultado": extracted,
                "sugerencia": "Ejecuta primero el Paso 1 y Paso 2.",
            }

        caso.estado = EstadoCaso.RESULTADO_RECIBIDO
        caso.concepto_medico = concepto
        caso.restricciones = restricciones
        db.commit()

        registrar_evento(db, caso.id, "🤖 Documento procesado por Gemini IA",
                         f"Concepto: {concepto}. Cédula: {cedula}. Restricciones: {restricciones}.")
        registrar_evento(db, caso.id, "🤖 Sincronización ejecutada por ADYU",
                         "El agente IA ejecutó la sincronización de correos.")

        # Generar token recomendaciones
        token_str = uuid.uuid4().hex
        token_rec = TokenSST(caso_id=caso.id, token=token_str, tipo=TipoToken.RECOMENDACION)
        db.add(token_rec)
        db.commit()

        link = f"{settings.BASE_URL}/webapp/firmar-recomendaciones/{token_str}"

        event_bus.publish(Events.RECOMMENDATION_READY, {
            "caso_id": caso.id,
            "employee_name": caso.employee_name,
            "concepto": concepto,
            "link": link,
        })

        return {
            "status": "✅ Correos sincronizados por ADYU",
            "caso_id": caso.id,
            "empleado": caso.employee_name,
            "concepto": concepto,
            "restricciones": restricciones,
            "link_recomendaciones": link,
        }
    finally:
        db.close()


def generate_compliance_report() -> dict:
    """Genera un reporte de compliance SST."""
    db = _get_db_session()
    try:
        casos = db.query(CasoSST).order_by(CasoSST.created_at.desc()).all()
        total = len(casos)

        if total == 0:
            return {"reporte": "No hay datos para generar el reporte."}

        programados = [c for c in casos if c.estado == EstadoCaso.PROGRAMADO]
        en_espera = [c for c in casos if c.estado == EstadoCaso.ESPERANDO_RESULTADO]
        con_resultado = [c for c in casos if c.estado == EstadoCaso.RESULTADO_RECIBIDO]
        cerrados = [c for c in casos if c.estado == EstadoCaso.CERRADO]
        compliance = round((len(cerrados) / total * 100) if total > 0 else 0)

        # Tiempo promedio de cierre
        tiempos = []
        for c in cerrados:
            diff = (c.updated_at - c.created_at).days
            tiempos.append(diff)
        avg_days = round(sum(tiempos) / len(tiempos), 1) if tiempos else "N/A"

        # Conceptos médicos
        conceptos = {}
        for c in casos:
            if c.concepto_medico:
                conceptos[c.concepto_medico] = conceptos.get(c.concepto_medico, 0) + 1

        return {
            "titulo": "📊 REPORTE DE COMPLIANCE SST",
            "fecha_generacion": datetime.now().strftime("%d/%m/%Y %H:%M"),
            "metricas": {
                "total_casos": total,
                "compliance": f"{compliance}%",
                "programados": len(programados),
                "en_espera": len(en_espera),
                "con_resultado": len(con_resultado),
                "cerrados": len(cerrados),
                "tiempo_promedio_cierre_dias": avg_days,
            },
            "distribucion_conceptos": conceptos,
            "casos_criticos": [
                {"id": c.id, "employee": c.employee_name, "dias": _sla_days(c), "estado": c.estado}
                for c in casos
                if c.estado in (EstadoCaso.PROGRAMADO, EstadoCaso.ESPERANDO_RESULTADO)
                and _sla_days(c) >= 3
            ],
        }
    finally:
        db.close()


def get_activity_feed(limit: int = 10) -> dict:
    """Últimos eventos del activity feed."""
    feed_items = activity_feed.get_recent(limit)

    if not feed_items:
        # Fallback: leer del audit log de la BD
        db = _get_db_session()
        try:
            logs = (
                db.query(AuditLog)
                .order_by(AuditLog.created_at.desc())
                .limit(limit)
                .all()
            )
            return {
                "source": "database",
                "total": len(logs),
                "eventos": [
                    {
                        "accion": log.accion,
                        "detalle": log.detalle,
                        "caso_id": log.caso_id,
                        "fecha": log.created_at.strftime("%d/%m/%Y %H:%M:%S"),
                    }
                    for log in logs
                ],
            }
        finally:
            db.close()

    return {
        "source": "live_feed",
        "total": len(feed_items),
        "eventos": feed_items,
    }


def search_employee_cases(employee_name: str) -> dict:
    """Busca casos por nombre de empleado."""
    db = _get_db_session()
    try:
        casos = (
            db.query(CasoSST)
            .filter(CasoSST.employee_name.ilike(f"%{employee_name}%"))
            .order_by(CasoSST.created_at.desc())
            .all()
        )

        if not casos:
            return {"message": f"No se encontraron casos para '{employee_name}'."}

        return {
            "total": len(casos),
            "busqueda": employee_name,
            "casos": [
                {
                    "id": c.id,
                    "employee_name": c.employee_name,
                    "document": c.employee_document,
                    "estado": c.estado,
                    "concepto": c.concepto_medico or "Pendiente",
                    "created_at": c.created_at.strftime("%d/%m/%Y"),
                }
                for c in casos
            ],
        }
    finally:
        db.close()


# ═══════════════════════════════════════════════════════════════
#   NEW AUTOMATION TOOLS
# ═══════════════════════════════════════════════════════════════

def scan_expirations_tool() -> dict:
    """Ejecuta el scanner de vencimientos."""
    from expiration_scanner import scan_expirations
    return scan_expirations()


def notify_ips_tool() -> dict:
    """Envía correo a la IPS con los casos programados."""
    from email_sender import send_ips_scheduling_email
    db = _get_db_session()
    try:
        casos = db.query(CasoSST).filter(
            CasoSST.estado == EstadoCaso.PROGRAMADO
        ).all()

        if not casos:
            return {"message": "No hay casos PROGRAMADOS pendientes de notificar a la IPS."}

        employees_list = []
        for c in casos:
            employees_list.append({
                "name": c.employee_name,
                "document": c.employee_document or "-",
                "cargo": c.cargo or "Sin cargo",
                "tipo_examen": c.tipo_examen or "PERIODICO",
            })

        result = send_ips_scheduling_email(employees_list)

        for c in casos:
            c.estado = EstadoCaso.NOTIFICADO_IPS
            registrar_evento(db, c.id, "📧 IPS notificada por ADYU",
                             "El agente IA ejecutó la notificación a la IPS.")
        db.commit()

        event_bus.publish(Events.IPS_NOTIFIED, {
            "total_empleados": len(employees_list),
            "ejecutado_por": "ADYU Agent",
        })

        return {
            "status": "✅ IPS notificada por ADYU",
            "correo_resultado": result,
            "casos_actualizados": len(casos),
        }
    finally:
        db.close()


def get_expiration_summary_tool() -> dict:
    """Retorna resumen de vencimientos (semáforo)."""
    from expiration_scanner import get_expiration_summary
    return get_expiration_summary()


async def generate_ai_recommendations_tool(caso_id: int) -> dict:
    """Genera recomendaciones IA para un caso específico."""
    from recommendation_engine import generate_recommendations
    import json as _json

    db = _get_db_session()
    try:
        caso = db.query(CasoSST).filter(CasoSST.id == caso_id).first()
        if not caso:
            return {"error": f"Caso #{caso_id} no encontrado."}

        if not caso.concepto_medico:
            return {"error": f"El caso #{caso_id} aún no tiene resultado médico."}

        recs = await generate_recommendations(
            employee_name=caso.employee_name,
            cargo=caso.cargo or "No especificado",
            tipo_examen=caso.tipo_examen or "PERIODICO",
            concepto=caso.concepto_medico,
            restricciones=caso.restricciones or "Ninguna",
        )

        caso.recomendaciones_ia = _json.dumps(recs, ensure_ascii=False)
        db.commit()

        registrar_evento(db, caso.id, "🤖 Recomendaciones generadas por ADYU",
                         f"El agente IA generó recomendaciones. Nivel: {recs.get('nivel_riesgo', 'N/A')}.")

        return {
            "status": f"✅ Recomendaciones generadas para caso #{caso_id}",
            "employee": caso.employee_name,
            "recomendaciones": recs,
        }
    finally:
        db.close()


def validate_guard_scheduling(employee_document: str, proposed_date_time: str) -> dict:
    """Valida la programación de puestos para un vigilante."""
    from datetime import datetime, timedelta
    db = _get_db_session()
    try:
        casos = db.query(CasoSST).filter(
            CasoSST.employee_document == employee_document
        ).order_by(CasoSST.created_at.desc()).all()

        if not casos:
            return {"blocked": False, "reason": "No hay requerimientos médicos SST que lo inhabiliten.", "warnings": []}

        caso_activo = casos[0]
        warnings = []
        
        if caso_activo.esta_bloqueado_operacion:
            return {
                "blocked": True, 
                "reason": f"INHABILITADO: El vigilante está bloqueado por el área SST (Aptitud: {caso_activo.aptitud_medica}).", 
                "warnings": []
            }

        if caso_activo.aptitud_medica == AptitudMedica.APTO_RESTRICCIONES:
            warnings.append(f"ADVERTENCIA: Tiene restricciones médicas vigentes. (Restricciones: {caso_activo.restricciones})")

        if proposed_date_time and caso_activo.fecha_cita_programada:
            try:
                fecha_pro_dt = datetime.strptime(proposed_date_time, "%Y-%m-%d").date()
                fecha_cita_dt = caso_activo.fecha_cita_programada.date()

                if fecha_pro_dt == fecha_cita_dt:
                    return {
                        "blocked": True,
                        "reason": f"INHABILITADO: Cita médica el {caso_activo.fecha_cita_programada.strftime('%d/%m/%Y %H:%M')}.",
                        "warnings": warnings,
                    }

                if fecha_pro_dt == (fecha_cita_dt - timedelta(days=1)) and caso_activo.fecha_cita_programada.hour < 10:
                    warnings.append("ADVERTENCIA: Cita SST temprana al día siguiente. NO ASIGNAR TURNO NOCTURNO O TRASNOCHO.")
            except ValueError:
                return {"error": "Formato de fecha inválido. Usar YYYY-MM-DD"}

        return {
            "blocked": False,
            "reason": "Vigilante apto para el turno propuesto.",
            "warnings": warnings,
        }
    finally:
        db.close()


async def trigger_daily_briefing() -> dict:
    """Genera y envía el Daily Briefing de ADYU."""
    from daily_briefing import send_daily_briefing
    result = await send_daily_briefing()
    return result


# ═══════════════════════════════════════════════════════════════
#   v4: TOOLS DEL MOTOR DE DECISIONES Y NEXUS
# ═══════════════════════════════════════════════════════════════

def get_priority_queue() -> dict:
    """Obtiene la cola priorizada de casos según el Motor de Decisiones."""
    from decision_engine import rank_cases_by_priority
    db = next(get_db())
    try:
        priorities = rank_cases_by_priority(db)
        if not priorities:
            return {"message": "No hay casos activos en la cola.", "queue": []}
        queue = []
        for i, p in enumerate(priorities[:10]):  # Top 10
            queue.append({
                "posicion": i + 1,
                "caso_id": p.caso_id,
                "empleado": p.employee_name,
                "documento": p.employee_document,
                "estado": p.estado,
                "score": p.score,
                "requiere_escalamiento": p.escalation.should_escalate,
                "razon_escalamiento": p.escalation.reason if p.escalation.should_escalate else None,
            })
        return {
            "total_activos": len(priorities),
            "top_10": queue,
            "caso_mas_urgente": queue[0]["empleado"] if queue else None,
        }
    finally:
        db.close()


def evaluate_case_urgency(caso_id: int) -> dict:
    """Evalúa la urgencia detallada de un caso específico."""
    from decision_engine import calculate_priority_score, evaluate_escalation, _score_breakdown
    db = next(get_db())
    try:
        caso = db.query(CasoSST).filter(CasoSST.id == caso_id).first()
        if not caso:
            return {"error": f"Caso #{caso_id} no encontrado."}
        score = calculate_priority_score(caso)
        escalation = evaluate_escalation(caso, score)
        breakdown = _score_breakdown(caso)
        return {
            "caso_id": caso.id,
            "empleado": caso.employee_name,
            "score": score,
            "desglose": breakdown,
            "escalamiento": {
                "necesario": escalation.should_escalate,
                "nivel": escalation.level,
                "urgencia": escalation.urgency,
                "razon": escalation.reason,
                "accion": escalation.action,
                "canales": escalation.channels,
            },
        }
    finally:
        db.close()


def get_nexus_report() -> dict:
    """Obtiene el último reporte del supervisor NEXUS."""
    from nexus_supervisor import get_last_nexus_report
    return get_last_nexus_report()


def get_system_anomalies() -> dict:
    """Lista anomalías activas detectadas por NEXUS."""
    from nexus_supervisor import get_active_anomalies
    anomalies = get_active_anomalies()
    return {
        "total_anomalias": len(anomalies),
        "anomalias": anomalies,
        "mensaje": f"NEXUS detectó {len(anomalies)} anomalía(s) activa(s)." if anomalies else "Sin anomalías activas. Sistema saludable.",
    }


# ═══════════════════════════════════════════════════════════════
#   TOOL DISPATCHER
# ═══════════════════════════════════════════════════════════════

# Mapa de nombre → función
TOOL_FUNCTIONS = {
    "get_system_status": get_system_status,
    "get_case_detail": get_case_detail,
    "get_alerts": get_alerts,
    "get_pending_actions": get_pending_actions,
    "trigger_job_programacion": trigger_job_programacion,
    "trigger_email_sync": trigger_email_sync,
    "generate_compliance_report": generate_compliance_report,
    "get_activity_feed": get_activity_feed,
    "search_employee_cases": search_employee_cases,
    "scan_expirations_tool": scan_expirations_tool,
    "notify_ips_tool": notify_ips_tool,
    "get_expiration_summary_tool": get_expiration_summary_tool,
    "generate_ai_recommendations_tool": generate_ai_recommendations_tool,
    "validate_guard_scheduling": validate_guard_scheduling,
    "trigger_daily_briefing": trigger_daily_briefing,
    # v4: Motor de Decisiones + NEXUS
    "get_priority_queue": get_priority_queue,
    "evaluate_case_urgency": evaluate_case_urgency,
    "get_nexus_report": get_nexus_report,
    "get_system_anomalies": get_system_anomalies,
}


async def execute_tool(tool_name: str, args: dict) -> dict:
    """Ejecuta una tool por nombre con sus argumentos."""
    func = TOOL_FUNCTIONS.get(tool_name)
    if not func:
        return {"error": f"Tool '{tool_name}' no encontrada."}

    try:
        import asyncio
        if asyncio.iscoroutinefunction(func):
            result = await func(**args)
        else:
            result = func(**args)

        logger.info(f"🔧 Tool '{tool_name}' ejecutada → {list(result.keys()) if isinstance(result, dict) else 'OK'}")
        return result
    except Exception as e:
        logger.error(f"❌ Error ejecutando tool '{tool_name}': {e}")
        return {"error": f"Error ejecutando {tool_name}: {str(e)}"}
