"""
══════════════════════════════════════════════════════════════════
  Expiration Scanner — VitalSync SST
  Detecta empleados con exámenes médicos próximos a vencer
  consultando la BD local y Odoo 14.
══════════════════════════════════════════════════════════════════
"""

import logging
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from core.config import settings
from integrations.odoo_adapter import odoo
from core.event_bus import Events, event_bus
from core.models import CasoSST, EstadoCaso, get_db, registrar_evento

logger = logging.getLogger("expiration_scanner")


def _get_db_session() -> Session:
    gen = get_db()
    return next(gen)


def scan_expirations() -> dict:
    """
    Escanea empleados con exámenes próximos a vencer.

    Lógica:
    1. Lee todos los empleados activos de Odoo.
    2. Para cada empleado, busca su último caso CERRADO en la BD local.
    3. Calcula la fecha de vencimiento (último examen + EXAM_EXPIRY_DAYS).
    4. Clasifica: 🔴 Vencido | 🟡 Por vencer | 🟢 Al día | ⚪ Sin historial.
    5. Crea casos PROGRAMADO para los que necesitan examen.

    Retorna un resumen con conteos y detalles.
    """
    db = _get_db_session()
    try:
        # 1. Obtener empleados de Odoo
        try:
            employees = odoo.get_all_employees()
        except Exception as e:
            logger.error(f"Error conectando a Odoo: {e}")
            return {"error": f"No se pudo conectar a Odoo: {str(e)}"}

        if not employees:
            return {"error": "No hay empleados registrados en Odoo."}

        today = datetime.utcnow()
        expiry_days = settings.EXAM_EXPIRY_DAYS
        alert_thresholds = sorted(settings.ALERT_DAYS_BEFORE, reverse=True)

        results = {
            "scanned": len(employees),
            "vencidos": [],      # 🔴 Ya vencieron
            "por_vencer": [],    # 🟡 Vencen pronto (30/15/7 días)
            "al_dia": [],        # 🟢 No necesitan examen aún
            "sin_historial": [], # ⚪ Nunca se han hecho examen
            "casos_creados": 0,
        }

        for emp in employees:
            emp_name = emp["name"]
            emp_doc = emp.get("identification_id") or "SIN-DOCUMENTO"
            emp_id = emp["id"]
            emp_job = emp.get("job_title") or "Sin cargo"

            # 2. Buscar último caso CERRADO para este empleado
            ultimo_caso = (
                db.query(CasoSST)
                .filter(
                    CasoSST.odoo_employee_id == emp_id,
                    CasoSST.estado == EstadoCaso.CERRADO,
                )
                .order_by(CasoSST.updated_at.desc())
                .first()
            )

            # ¿Ya tiene un caso activo (no cerrado)?
            caso_activo = (
                db.query(CasoSST)
                .filter(
                    CasoSST.odoo_employee_id == emp_id,
                    CasoSST.estado.notin_([EstadoCaso.CERRADO]),
                )
                .first()
            )

            if caso_activo:
                # Ya tiene un flujo en curso, no duplicar
                results["al_dia"].append({
                    "employee": emp_name,
                    "motivo": f"Caso activo #{caso_activo.id} ({caso_activo.estado})",
                })
                continue

            # Buscar historial de exámenes en Odoo (Fuente de verdad)
            odoo_last_exam = None
            try:
                odoo_last_exam = odoo.get_last_medical_exam(emp_id)
            except Exception as e:
                logger.warning(f"No se pudo consultar exámenes en Odoo para {emp_name}: {e}")

            if not odoo_last_exam and not ultimo_caso:
                # Sin historial (Ni en Odoo ni en DB local) → necesita examen de ingreso o periódico
                results["sin_historial"].append({
                    "employee": emp_name,
                    "document": emp_doc,
                    "cargo": emp_job,
                })
                # Crear caso automáticamente
                _crear_caso_vencimiento(db, emp_id, emp_name, emp_doc, emp_job, "INGRESO", None)
                results["casos_creados"] += 1
                continue

            # 3. Calcular vencimiento
            # Priorizamos Odoo. Si no hay en Odoo, usamos la DB local.
            if odoo_last_exam and odoo_last_exam.get("exam_date"):
                fecha_ultimo = datetime.strptime(odoo_last_exam["exam_date"], "%Y-%m-%d")
            else:
                fecha_ultimo = ultimo_caso.updated_at or ultimo_caso.created_at

            fecha_vencimiento = fecha_ultimo + timedelta(days=expiry_days)
            dias_restantes = (fecha_vencimiento - today).days

            emp_info = {
                "employee": emp_name,
                "document": emp_doc,
                "cargo": emp_job,
                "ultimo_examen": fecha_ultimo.strftime("%d/%m/%Y"),
                "vencimiento": fecha_vencimiento.strftime("%d/%m/%Y"),
                "dias_restantes": dias_restantes,
            }

            if dias_restantes <= 0:
                # 🔴 VENCIDO
                results["vencidos"].append(emp_info)
                _crear_caso_vencimiento(
                    db, emp_id, emp_name, emp_doc, emp_job,
                    "PERIODICO", fecha_vencimiento,
                )
                results["casos_creados"] += 1

            elif dias_restantes <= max(alert_thresholds):
                # 🟡 POR VENCER
                emp_info["urgencia"] = _classify_urgency(dias_restantes, alert_thresholds)
                results["por_vencer"].append(emp_info)
                _crear_caso_vencimiento(
                    db, emp_id, emp_name, emp_doc, emp_job,
                    "PERIODICO", fecha_vencimiento,
                )
                results["casos_creados"] += 1

            else:
                # 🟢 AL DÍA
                results["al_dia"].append(emp_info)

        # Publicar evento
        event_bus.publish(Events.EXPIRATION_DETECTED, {
            "total_scanned": results["scanned"],
            "vencidos": len(results["vencidos"]),
            "por_vencer": len(results["por_vencer"]),
            "sin_historial": len(results["sin_historial"]),
            "casos_creados": results["casos_creados"],
        })

        logger.info(
            f"🔍 Scan completado: {results['scanned']} empleados | "
            f"🔴 {len(results['vencidos'])} vencidos | "
            f"🟡 {len(results['por_vencer'])} por vencer | "
            f"⚪ {len(results['sin_historial'])} sin historial | "
            f"📋 {results['casos_creados']} casos creados"
        )

        return {
            "status": "✅ Escaneo de vencimientos completado",
            "resumen": {
                "empleados_escaneados": results["scanned"],
                "vencidos": len(results["vencidos"]),
                "por_vencer": len(results["por_vencer"]),
                "al_dia": len(results["al_dia"]),
                "sin_historial": len(results["sin_historial"]),
                "casos_creados": results["casos_creados"],
            },
            "detalle_vencidos": results["vencidos"][:10],
            "detalle_por_vencer": results["por_vencer"][:10],
            "detalle_sin_historial": results["sin_historial"][:10],
        }

    finally:
        db.close()


def _classify_urgency(dias_restantes: int, thresholds: list[int]) -> str:
    """Clasifica la urgencia según los días restantes."""
    if dias_restantes <= 7:
        return "🔴 CRÍTICO (≤7 días)"
    elif dias_restantes <= 15:
        return "🟠 ALTO (≤15 días)"
    elif dias_restantes <= 30:
        return "🟡 MEDIO (≤30 días)"
    return "🟢 BAJO"


def _crear_caso_vencimiento(
    db: Session,
    odoo_employee_id: int,
    employee_name: str,
    employee_document: str,
    cargo: str,
    tipo_examen: str,
    fecha_proximo_examen: datetime | None,
) -> CasoSST:
    """
    Crea un caso SST nuevo para un empleado con examen vencido o por vencer.
    Envía alerta al chatter de Odoo para que Programación coordine la fecha.
    """
    caso = CasoSST(
        odoo_employee_id=odoo_employee_id,
        employee_name=employee_name,
        employee_document=employee_document,
        cargo=cargo,
        tipo_examen=tipo_examen,
        estado=EstadoCaso.ESPERANDO_PROGRAMACION,
        fecha_proximo_examen=fecha_proximo_examen,
    )
    db.add(caso)
    db.commit()
    db.refresh(caso)

    motivo = "vencimiento detectado" if fecha_proximo_examen else "sin historial de exámenes"
    registrar_evento(
        db, caso.id,
        "🔍 Caso creado por Scanner de Vencimientos",
        f"Empleado '{employee_name}' (Cédula: {employee_document}, Cargo: {cargo}). "
        f"Motivo: {motivo}. Tipo: {tipo_examen}."
    )

    # Enviar alerta al chatter de Odoo para el área de Programación
    alerta_enviada = odoo.send_scheduling_alert(
        employee_id=odoo_employee_id,
        employee_name=employee_name,
        employee_document=employee_document,
        tipo_examen=tipo_examen,
        motivo=motivo,
    )

    if alerta_enviada:
        registrar_evento(
            db, caso.id,
            "📢 Alerta enviada a Programación (via Odoo)",
            f"Se notificó al área de Programación en el chatter de Odoo "
            f"para que coordine la fecha del examen con el cliente y el vigilante."
        )
        event_bus.publish(Events.SCHEDULING_ALERT_SENT, {
            "caso_id": caso.id,
            "employee_name": employee_name,
            "odoo_employee_id": odoo_employee_id,
        })
    else:
        registrar_evento(
            db, caso.id,
            "⚠️ No se pudo notificar a Programación",
            "La alerta al chatter de Odoo falló. Verificar conexión con el ERP."
        )

    logger.info(f"📋 Caso #{caso.id} creado para {employee_name} — {motivo} → ESPERANDO_PROGRAMACION")
    return caso


def get_expiration_summary() -> dict:
    """Retorna un resumen de vencimientos desde la BD local (sin re-escanear Odoo)."""
    db = _get_db_session()
    try:
        today = datetime.utcnow()
        expiry_days = settings.EXAM_EXPIRY_DAYS

        # Todos los casos cerrados (último por empleado)
        cerrados = (
            db.query(CasoSST)
            .filter(CasoSST.estado == EstadoCaso.CERRADO)
            .order_by(CasoSST.updated_at.desc())
            .all()
        )

        # Agrupar por empleado (solo el más reciente)
        seen = set()
        vencidos = 0
        por_vencer = 0
        al_dia = 0

        for caso in cerrados:
            if caso.odoo_employee_id in seen:
                continue
            seen.add(caso.odoo_employee_id)

            fecha_ultimo = caso.updated_at or caso.created_at
            fecha_vencimiento = fecha_ultimo + timedelta(days=expiry_days)
            dias_restantes = (fecha_vencimiento - today).days

            if dias_restantes <= 0:
                vencidos += 1
            elif dias_restantes <= 30:
                por_vencer += 1
            else:
                al_dia += 1

        # Casos activos
        activos = db.query(CasoSST).filter(
            CasoSST.estado.notin_([EstadoCaso.CERRADO])
        ).count()

        return {
            "fecha_consulta": today.strftime("%d/%m/%Y %H:%M"),
            "empleados_con_historial": len(seen),
            "semaforo": {
                "al_dia": al_dia,
                "por_vencer": por_vencer,
                "vencidos": vencidos,
            },
            "casos_activos": activos,
        }

    finally:
        db.close()
