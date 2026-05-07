"""
══════════════════════════════════════════════════════════════════
  NEXUS Supervisor Agent — VitalSync SST v4.0
  Agente de nivel superior que supervisa, audita y orquesta
  el sistema de forma autónoma cada 30 minutos.
══════════════════════════════════════════════════════════════════
"""

import json
import logging
import time
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from core.config import settings
from agents.nexus.rules import (
    calculate_priority_score,
    evaluate_escalation,
    update_all_priority_scores,
    should_send_reminder,
    rank_cases_by_priority,
)
from core.event_bus import Events, event_bus
from core.models import (
    AnomalyLog,
    AuditLog,
    CasoSST,
    DecisionLog,
    EstadoCaso,
    NexusReport,
    TipoNotificacion,
    TipoToken,
    TokenSST,
    UrgenciaNotificacion,
    get_db,
    registrar_decision,
    registrar_evento,
    crear_notificacion,
)
from services.notification import (
    execute_escalation,
    notify_analyst_platform,
    reply_to_email_thread,
)
from agents.nexus import brain as nexus_ai
from agents.nexus import memory as nexus_memory

logger = logging.getLogger("nexus_supervisor")


def _get_db_session() -> Session:
    gen = get_db()
    return next(gen)


# ═══════════════════════════════════════════════════════════════
#   MAIN SUPERVISION CYCLE
# ═══════════════════════════════════════════════════════════════

async def run_supervision_cycle() -> dict:
    """
    Ciclo principal de NEXUS. Se ejecuta cada 30 min via CRON.
    1. Recolecta estado del sistema
    2. Actualiza priority scores
    3. Detecta anomalías
    4. Ejecuta acciones autónomas
    5. Registra reporte
    """
    if not settings.NEXUS_ENABLED:
        return {"status": "disabled"}

    start_time = time.time()
    logger.info("🛡️ NEXUS — Iniciando ciclo de supervisión...")

    db = _get_db_session()
    actions_taken = 0
    alerts_sent = 0
    anomalies_found = 0

    try:
        # ─── Fase 1: Health Check ──────────────────────────────
        health = _check_system_health(db)

        # ─── Fase 2: Actualizar Priority Scores ───────────────
        score_result = update_all_priority_scores(db)

        # ─── Fase 3: Detectar Anomalías ───────────────────────
        anomalies = _detect_anomalies(db)
        anomalies_found = len(anomalies)

        # ─── Fase 4: Evaluar Escalamientos ─────────────────────
        escalation_results = _process_escalations(db)
        alerts_sent += escalation_results.get("alerts_sent", 0)
        actions_taken += escalation_results.get("actions_taken", 0)

        # ─── Fase 5: Enviar Recordatorios Inteligentes ─────────
        reminder_results = _process_reminders(db)
        actions_taken += reminder_results.get("reminders_sent", 0)

        # ─── Fase 6: Auditar Tokens Vencidos ───────────────────
        token_results = _audit_expired_tokens(db)
        actions_taken += token_results.get("tokens_invalidated", 0)

        # ─── Fase 7: Detectar Casos Fantasma ───────────────────
        ghost_results = _detect_ghost_cases(db)
        actions_taken += ghost_results.get("cases_flagged", 0)

        # ─── Fase 8: Detectar Empleados Inactivos (Desconexión) 
        inactive_results = _detect_inactive_employees(db)
        actions_taken += inactive_results.get("cases_cancelled", 0)

        # ─── Fase 9: Detectar Contradicciones Médicas (Semántica AI) ─
        contradiction_results = _detect_medical_contradictions(db)
        actions_taken += contradiction_results.get("contradictions_flagged", 0)
        alerts_sent += contradiction_results.get("alerts_sent", 0)

        # ─── Fase 10: Detección de Patrones Sistémicos (AI) ─────
        systemic_results = _detect_systemic_patterns(db)
        anomalies_found += systemic_results.get("patterns_detected", 0)

        # ─── Fase 11: Evaluar Excepciones Raras (Reasoning AI) ──
        rare_results = _evaluate_rare_exceptions(db)
        alerts_sent += rare_results.get("auth_requests_sent", 0)

        # ─── Generar Narrativa ─────────────────────────────────
        narrative = nexus_ai.generate_cycle_narrative(
            metrics={
                "health": health.get("score", 100),
                "cases_reviewed": score_result.get("total_cases", 0),
            },
            anomalies=anomalies + systemic_results.get("raw_patterns", []),
            actions=[f"Escalados: {escalation_results.get('actions_taken', 0)}", f"Recordatorios: {reminder_results.get('reminders_sent', 0)}"]
        )

        # ─── Registrar Reporte ─────────────────────────────────
        duration = round(time.time() - start_time, 2)
        report = NexusReport(
            health_score=health.get("score", 100),
            cases_reviewed=score_result.get("total_cases", 0),
            anomalies_found=anomalies_found,
            actions_taken=actions_taken,
            alerts_sent=alerts_sent,
            duration_seconds=duration,
            narrative=narrative,
            report_json=json.dumps({
                "health": health,
                "scores": score_result,
                "anomalies": anomalies_found,
                "escalations": escalation_results,
                "reminders": reminder_results,
                "tokens": token_results,
                "ghosts": ghost_results,
                "inactive": inactive_results,
                "contradictions": contradiction_results,
            }, ensure_ascii=False, default=str),
        )
        db.add(report)
        db.commit()

        event_bus.publish(Events.NEXUS_CYCLE_COMPLETED, {
            "health_score": health.get("score", 100),
            "anomalies": anomalies_found,
            "actions": actions_taken,
            "alerts": alerts_sent,
            "duration": duration,
        })

        logger.info(
            f"🛡️ NEXUS — Ciclo completado en {duration}s | "
            f"Health: {health.get('score', 100)} | "
            f"Anomalías: {anomalies_found} | "
            f"Acciones: {actions_taken} | "
            f"Alertas: {alerts_sent}"
        )

        return {
            "status": "completed",
            "health_score": health.get("score", 100),
            "cases_reviewed": score_result.get("total_cases", 0),
            "anomalies_found": anomalies_found,
            "actions_taken": actions_taken,
            "alerts_sent": alerts_sent,
            "duration_seconds": duration,
        }

    except Exception as e:
        logger.error(f"❌ NEXUS — Error en ciclo de supervisión: {e}", exc_info=True)
        return {"status": "error", "message": str(e)}
    finally:
        db.close()


# ═══════════════════════════════════════════════════════════════
#   SYSTEM HEALTH CHECK
# ═══════════════════════════════════════════════════════════════

def _check_system_health(db: Session) -> dict:
    """Verifica la salud general del sistema. Score 0-100."""
    score = 100
    issues = []

    # Check: ¿Hay casos activos?
    total_activos = db.query(CasoSST).filter(
        CasoSST.estado.notin_([EstadoCaso.CERRADO])
    ).count()

    # Check: SLA breaches
    sla_breaches = 0
    casos_activos = db.query(CasoSST).filter(
        CasoSST.estado.notin_([EstadoCaso.CERRADO])
    ).all()

    for caso in casos_activos:
        dias = (datetime.utcnow() - caso.created_at).days
        if dias >= 7:
            sla_breaches += 1

    if sla_breaches > 5:
        score -= 30
        issues.append(f"🔴 {sla_breaches} SLA breaches críticos")
    elif sla_breaches > 0:
        score -= sla_breaches * 5
        issues.append(f"🟡 {sla_breaches} SLA breaches")

    # Check: Bloqueos operacionales
    bloqueados = db.query(CasoSST).filter(CasoSST.esta_bloqueado_operacion == True).count()
    if bloqueados > 0:
        score -= bloqueados * 10
        issues.append(f"🔴 {bloqueados} empleado(s) bloqueado(s) operacionalmente")

    # Check: Anomalías no resueltas
    anomalias_abiertas = db.query(AnomalyLog).filter(
        AnomalyLog.resolved_at == None
    ).count()
    if anomalias_abiertas > 3:
        score -= 15
        issues.append(f"⚠️ {anomalias_abiertas} anomalías sin resolver")

    score = max(score, 0)

    return {
        "score": score,
        "total_activos": total_activos,
        "sla_breaches": sla_breaches,
        "bloqueados": bloqueados,
        "anomalias_abiertas": anomalias_abiertas,
        "issues": issues,
    }


# ═══════════════════════════════════════════════════════════════
#   ANOMALY DETECTION
# ═══════════════════════════════════════════════════════════════

def _detect_anomalies(db: Session) -> list[dict]:
    """Detecta anomalías en el sistema."""
    anomalies = []

    # 1. Casos duplicados (mismo empleado, >1 caso activo)
    casos_activos = db.query(CasoSST).filter(
        CasoSST.estado.notin_([EstadoCaso.CERRADO])
    ).all()

    employee_cases = {}
    for caso in casos_activos:
        emp_id = caso.odoo_employee_id
        if emp_id not in employee_cases:
            employee_cases[emp_id] = []
        employee_cases[emp_id].append(caso)

    for emp_id, cases in employee_cases.items():
        if len(cases) > 1:
            desc = f"Empleado {cases[0].employee_name} tiene {len(cases)} casos activos: {[c.id for c in cases]}"
            existing = db.query(AnomalyLog).filter(
                AnomalyLog.anomaly_type == "DUPLICATE_CASE",
                AnomalyLog.caso_id == cases[0].id,
                AnomalyLog.resolved_at == None,
            ).first()
            if not existing:
                anomaly = AnomalyLog(
                    caso_id=cases[0].id,
                    anomaly_type="DUPLICATE_CASE",
                    severity="medium",
                    description=desc,
                )
                db.add(anomaly)
                anomalies.append({"type": "DUPLICATE_CASE", "description": desc})

    # 2. Tokens vencidos (>7 días sin uso)
    cutoff = datetime.utcnow() - timedelta(days=7)
    expired_tokens = db.query(TokenSST).filter(
        TokenSST.usado == False,
        TokenSST.created_at < cutoff,
    ).count()

    if expired_tokens > 0:
        desc = f"{expired_tokens} token(s) mágico(s) sin usar hace >7 días"
        existing = db.query(AnomalyLog).filter(
            AnomalyLog.anomaly_type == "EXPIRED_TOKENS",
            AnomalyLog.resolved_at == None,
        ).first()
        if not existing:
            anomaly = AnomalyLog(
                anomaly_type="EXPIRED_TOKENS",
                severity="low",
                description=desc,
            )
            db.add(anomaly)
            anomalies.append({"type": "EXPIRED_TOKENS", "description": desc})

    # 3. Casos sin concepto médico pero marcados como CERRADO
    inconsistent = db.query(CasoSST).filter(
        CasoSST.estado == EstadoCaso.CERRADO,
        CasoSST.concepto_medico == None,
    ).count()

    if inconsistent > 0:
        desc = f"{inconsistent} caso(s) CERRADO(s) sin concepto médico registrado"
        existing = db.query(AnomalyLog).filter(
            AnomalyLog.anomaly_type == "INCONSISTENT_DATA",
            AnomalyLog.resolved_at == None,
        ).first()
        if not existing:
            anomaly = AnomalyLog(
                anomaly_type="INCONSISTENT_DATA",
                severity="medium",
                description=desc,
            )
            db.add(anomaly)
            anomalies.append({"type": "INCONSISTENT_DATA", "description": desc})

    if anomalies:
        db.commit()
        for a in anomalies:
            event_bus.publish(Events.NEXUS_ANOMALY_DETECTED, a)
            notify_analyst_platform(
                tipo=TipoNotificacion.ANOMALIA,
                titulo=f"🔍 Anomalía detectada: {a['type']}",
                mensaje=a["description"],
                urgencia=UrgenciaNotificacion.ALTA,
            )

    return anomalies


def _detect_medical_contradictions(db: Session) -> dict:
    """
    Skill 1 (IA): Busca contradicciones entre el concepto médico (APTO)
    y las restricciones dadas, cruzado con el cargo del empleado.
    Usa Gemini para análisis semántico + memoria episódica.
    """
    casos = db.query(CasoSST).filter(
        CasoSST.estado.in_([EstadoCaso.RESULTADO_RECIBIDO, EstadoCaso.CERRADO]),
        CasoSST.concepto_medico == "APTO",
        CasoSST.restricciones != None,
    ).all()

    flagged = 0
    alerts_sent = 0

    memoria_activa = nexus_memory.get_active_memories(db)

    for caso in casos:
        # Si ya fue evaluado por NEXUS (o alertado), saltar
        if caso.decision_reason and "CONTRADICCIÓN MÉDICA" in caso.decision_reason:
            continue

        cargo = caso.cargo or "Sin Cargo"
        restricciones = caso.restricciones

        # Llamada a la IA para evaluación semántica
        analisis = nexus_ai.analyze_medical_restrictions(cargo, restricciones, memoria_activa)
        
        if analisis.get("is_contradiction"):
            severidad = analisis.get("severity", "medium")
            razonamiento = analisis.get("reasoning", "Contradicción detectada por IA.")
            
            caso.priority_score = 100 if severidad in ["high", "critical"] else 80
            caso.decision_reason = f"⚠️ CONTRADICCIÓN MÉDICA ({severidad}): {razonamiento}"
            
            # Registrar Anomaly
            desc = f"Contradicción médica IA en caso #{caso.id} | Cargo: {cargo} | Restricciones: {restricciones} | Razón: {razonamiento}"
            anomaly = AnomalyLog(
                caso_id=caso.id,
                anomaly_type="MEDICAL_CONTRADICTION",
                severity=severidad,
                description=desc,
            )
            db.add(anomaly)

            # Alertar
            notify_analyst_platform(
                tipo=TipoNotificacion.ALERTA,
                titulo=f"🛑 Contradicción Médica IA: {caso.employee_name}",
                mensaje=desc,
                caso_id=caso.id,
                urgencia=UrgenciaNotificacion.CRITICA if severidad in ["high", "critical"] else UrgenciaNotificacion.ALTA,
            )
            
            registrar_evento(
                db, caso.id,
                "🛑 NEXUS (IA) detectó contradicción médica",
                desc
            )

            flagged += 1
            alerts_sent += 1

    if flagged > 0:
        db.commit()

    return {"contradictions_flagged": flagged, "alerts_sent": alerts_sent}


def _detect_inactive_employees(db: Session) -> dict:
    """
    Skill 3: Desconexión del Empleado.
    Detecta si un empleado con caso abierto fue inactivado en Odoo.
    """
    from integrations.odoo_adapter import odoo

    # Buscar casos en etapas tempranas donde se pueda cancelar
    casos = db.query(CasoSST).filter(
        CasoSST.estado.in_([EstadoCaso.POR_PROGRAMAR, EstadoCaso.ESPERANDO_PROGRAMACION, EstadoCaso.PROGRAMADO])
    ).all()

    cancelled = 0
    for caso in casos:
        # Verificar en Odoo
        is_active = odoo.is_employee_active(caso.odoo_employee_id)
        if not is_active:
            caso.estado = EstadoCaso.CERRADO
            caso.decision_reason = "Empleado inactivo en Odoo. Caso cancelado por NEXUS."
            
            # Notificar
            notify_analyst_platform(
                tipo=TipoNotificacion.NEXUS,
                titulo=f"🛑 Caso cancelado (Inactivo) — {caso.employee_name}",
                mensaje=f"NEXUS canceló el caso #{caso.id} porque el empleado ya no está activo en Odoo. Ahorro de costos ejecutado.",
                caso_id=caso.id,
                urgencia=UrgenciaNotificacion.NORMAL,
            )

            registrar_evento(
                db, caso.id,
                "🛑 Caso cancelado por NEXUS (Empleado Inactivo)",
                "Se evitó programación/gasto con IPS porque el empleado registra como INACTIVO en el ERP."
            )
            cancelled += 1

    if cancelled > 0:
        db.commit()

    return {"cases_cancelled": cancelled}


# ═══════════════════════════════════════════════════════════════
#   ESCALATION PROCESSING
# ═══════════════════════════════════════════════════════════════

def _process_escalations(db: Session) -> dict:
    """Evalúa y ejecuta escalamientos para todos los casos activos."""
    casos = db.query(CasoSST).filter(
        CasoSST.estado.notin_([EstadoCaso.CERRADO]),
        CasoSST.auto_escalated == False,
    ).all()

    alerts_sent = 0
    actions_taken = 0

    for caso in casos:
        score = caso.priority_score
        escalation = evaluate_escalation(caso, score)

        if not escalation.should_escalate:
            continue

        # Evitar re-escalar el mismo caso
        caso.auto_escalated = True
        caso.escalation_level = escalation.level
        caso.last_decision_at = datetime.utcnow()

        caso_data = {
            "caso_id": caso.id,
            "employee_name": caso.employee_name,
            "employee_document": caso.employee_document,
            "cargo": caso.cargo,
            "estado": caso.estado,
            "concepto_medico": caso.concepto_medico,
        }

        # Ejecutar por los canales definidos
        result = execute_escalation(
            caso_data=caso_data,
            score=score,
            reason=escalation.reason,
            channels=escalation.channels,
        )

        registrar_decision(
            db, caso.id,
            decision_type="ESCALATION",
            reason=escalation.reason,
            action_taken=f"Escalamiento nivel {escalation.level} por canales: {escalation.channels}",
            agent="NEXUS",
            score=score,
            outcome="success",
        )

        registrar_evento(
            db, caso.id,
            f"🚨 NEXUS escaló el caso (nivel {escalation.level})",
            f"Score: {score}/100. Razón: {escalation.reason}. Canales: {', '.join(escalation.channels)}",
        )

        alerts_sent += 1
        actions_taken += 1

        event_bus.publish(Events.NEXUS_ESCALATION_TRIGGERED, {
            "caso_id": caso.id,
            "score": score,
            "level": escalation.level,
            "channels": escalation.channels,
        })

    db.commit()

    return {"alerts_sent": alerts_sent, "actions_taken": actions_taken}


# ═══════════════════════════════════════════════════════════════
#   INTELLIGENT REMINDERS
# ═══════════════════════════════════════════════════════════════

def _process_reminders(db: Session) -> dict:
    """Envía recordatorios inteligentes con tono progresivo."""
    from integrations.email_sender import send_reminder

    casos = db.query(CasoSST).filter(
        CasoSST.estado.in_([EstadoCaso.PROGRAMADO, EstadoCaso.RESULTADO_RECIBIDO])
    ).all()

    reminders_sent = 0

    for caso in casos:
        reminder_decision = should_send_reminder(caso)

        if not reminder_decision.get("should_send"):
            continue

        tone = reminder_decision.get("tone", "amigable")
        attempt = reminder_decision.get("attempt", 1)

        # Registrar el recordatorio
        caso.reminder_count += 1
        caso.last_reminder_at = datetime.utcnow()

        registrar_decision(
            db, caso.id,
            decision_type="REMINDER",
            reason=reminder_decision.get("reason", "Recordatorio automático"),
            action_taken=f"Recordatorio #{attempt} (tono: {tone})",
            agent="NEXUS",
            score=caso.priority_score,
            outcome="success",
        )

        registrar_evento(
            db, caso.id,
            f"⏰ NEXUS envió recordatorio #{attempt} (tono: {tone})",
            reminder_decision.get("reason", ""),
        )

        # Si es el tercer intento, escalar
        if attempt >= 3:
            caso.priority_score = min(caso.priority_score + 15, 100)
            notify_analyst_platform(
                tipo=TipoNotificacion.ALERTA,
                titulo=f"⏰ Firma sin respuesta x3 — {caso.employee_name}",
                mensaje=f"El vigilante lleva 72h+ sin firmar. Recordatorio #{attempt} enviado con tono urgente.",
                caso_id=caso.id,
                urgencia=UrgenciaNotificacion.ALTA,
            )

        reminders_sent += 1

    db.commit()
    return {"reminders_sent": reminders_sent}


def _audit_expired_tokens(db: Session) -> dict:
    """Invalida tokens mágicos vencidos (>7 días sin uso)."""
    cutoff = datetime.utcnow() - timedelta(days=7)
    expired = db.query(TokenSST).filter(
        TokenSST.usado == False,
        TokenSST.created_at < cutoff,
    ).all()

    invalidated = 0
    for token in expired:
        token.usado = True  # Marcar como usado para invalidar
        registrar_evento(
            db, token.caso_id,
            "🔒 Token expirado invalidado por NEXUS",
            f"Token de {token.tipo} creado el {token.created_at.strftime('%d/%m/%Y')} invalidado por inactividad.",
        )
        invalidated += 1

    if invalidated > 0:
        db.commit()
        logger.info(f"🔒 NEXUS invalidó {invalidated} token(s) expirado(s)")

    return {"tokens_invalidated": invalidated}


def _detect_ghost_cases(db: Session) -> dict:
    """Detecta casos sin movimiento >60 días y los marca para revisión."""
    cutoff = datetime.utcnow() - timedelta(days=60)
    ghosts = db.query(CasoSST).filter(
        CasoSST.estado.notin_([EstadoCaso.CERRADO]),
        CasoSST.updated_at < cutoff,
    ).all()

    flagged = 0
    for caso in ghosts:
        dias = (datetime.utcnow() - caso.updated_at).days
        notify_analyst_platform(
            tipo=TipoNotificacion.ANOMALIA,
            titulo=f"👻 Caso fantasma — {caso.employee_name}",
            mensaje=f"Caso #{caso.id} sin movimiento hace {dias} días. Requiere revisión manual.",
            caso_id=caso.id,
            urgencia=UrgenciaNotificacion.ALTA,
        )
        registrar_evento(
            db, caso.id,
            "👻 Caso marcado como fantasma por NEXUS",
            f"Sin movimiento hace {dias} días.",
        )
        flagged += 1

        if flagged > 0:
            db.commit()
    return {"cases_flagged": flagged}


def _detect_systemic_patterns(db: Session) -> dict:
    """Detecta patrones cross-case usando IA."""
    casos = db.query(CasoSST).filter(CasoSST.estado != EstadoCaso.CERRADO).all()
    if len(casos) < 3:
        return {"patterns_detected": 0}
        
    casos_summary = [
        {
            "id": c.id,
            "estado": c.estado,
            "dias_abierto": (datetime.utcnow() - c.created_at).days,
            "zona": c.zona_geografica,
        }
        for c in casos
    ]
    
    analisis = nexus_ai.analyze_system_patterns(casos_summary)
    patrones = analisis.get("patterns_detected", [])
    
    if not patrones:
        return {"patterns_detected": 0}
        
    for p in patrones:
        # Verificar si ya alertamos de este patrón recientemente
        existing = db.query(AnomalyLog).filter(
            AnomalyLog.anomaly_type == "SYSTEMIC_PATTERN",
            AnomalyLog.description == p["description"]
        ).first()
        
        if not existing:
            anomaly = AnomalyLog(
                anomaly_type="SYSTEMIC_PATTERN",
                severity=p.get("severity", "medium"),
                description=p["description"]
            )
            db.add(anomaly)
            
            notify_analyst_platform(
                tipo=TipoNotificacion.ANOMALIA,
                titulo=f"🌐 Patrón Sistémico Detectado (IA): {p.get('pattern_type', 'Anomalía')}",
                mensaje=p["description"],
                urgencia=UrgenciaNotificacion.ALTA,
            )
            
    if patrones:
        db.commit()
        
    return {"patterns_detected": len(patrones), "raw_patterns": patrones}


def _evaluate_rare_exceptions(db: Session) -> dict:
    """Evalúa anomalías abiertas o casos raros usando IA y pide autorización si es necesario."""
    anomalias_abiertas = db.query(AnomalyLog).filter(
        AnomalyLog.resolved_at == None,
        AnomalyLog.anomaly_type.notin_(["EXPIRED_TOKENS", "SYSTEMIC_PATTERN"]) # Omitir las simples
    ).all()
    
    auth_requests = 0
    memoria_activa = nexus_memory.get_active_memories(db)
    
    for anomalia in anomalias_abiertas:
        if anomalia.caso_id:
            caso = db.query(CasoSST).filter(CasoSST.id == anomalia.caso_id).first()
            if caso:
                caso_info = {
                    "anomaly_desc": anomalia.description,
                    "estado": caso.estado,
                    "cargo": caso.cargo,
                    "concepto": caso.concepto_medico,
                    "restricciones": caso.restricciones
                }
                
                evaluacion = nexus_ai.evaluate_rare_exception(caso_info, memoria_activa)
                
                if evaluacion.get("requires_authorization"):
                    notify_analyst_platform(
                        tipo=TipoNotificacion.AUTORIZACION,
                        titulo=f"🛡️ NEXUS solicita autorización: {caso.employee_name}",
                        mensaje=f"Anomalía: {anomalia.description}\n\nPropuesta IA: {evaluacion.get('proposed_action')}\n\nRazonamiento: {evaluacion.get('reasoning')}",
                        caso_id=caso.id,
                        urgencia=UrgenciaNotificacion.ALTA,
                    )
                    auth_requests += 1
                    
                    # Lo marcamos para no volver a pedir
                    anomalia.resolved_at = datetime.utcnow()
                    anomalia.resolved_by = "NEXUS_WAITING_AUTH"
                    db.commit()
                    
    return {"auth_requests_sent": auth_requests}


# ═══════════════════════════════════════════════════════════════
#   OCR FAILURE HANDLER
# ═══════════════════════════════════════════════════════════════

async def handle_ocr_failure(error_type: str, error_detail: str,
                             sender_email: str, original_subject: str,
                             original_message_id: str, caso_id: int = None) -> dict:
    """
    Cuando el OCR de Gemini falla, NEXUS decide la acción:
    - Clasifica el tipo de error
    - Genera respuesta personalizada al remitente
    - Notifica al Analista SST
    """
    # Mensajes personalizados por tipo de error
    error_messages = {
        "NO_ATTACHMENT": (
            "<p>Estimado equipo,</p>"
            "<p>Hemos recibido su correo pero <strong>no encontramos un archivo PDF adjunto</strong>. "
            "Por favor, reenvíe el resultado médico como archivo PDF adjunto.</p>"
        ),
        "CORRUPTED_PDF": (
            "<p>Estimado equipo,</p>"
            "<p>El archivo PDF adjunto <strong>no pudo ser procesado correctamente</strong> (archivo corrupto o dañado). "
            "Por favor, reenvíe el documento en formato PDF estándar.</p>"
        ),
        "IMAGE_FORMAT": (
            "<p>Estimado equipo,</p>"
            "<p>El archivo adjunto es una <strong>imagen escaneada</strong> y no un PDF con texto. "
            "Necesitamos el resultado en <strong>formato PDF original</strong> (no imagen ni foto del documento).</p>"
        ),
        "EMPTY_FILE": (
            "<p>Estimado equipo,</p>"
            "<p>El archivo adjunto <strong>llegó vacío o sin contenido legible</strong>. "
            "Por favor, verifique y reenvíe el resultado médico.</p>"
        ),
        "UNSUPPORTED_FORMAT": (
            "<p>Estimado equipo,</p>"
            "<p>El archivo adjunto está en un <strong>formato no compatible</strong> (se requiere PDF). "
            "Por favor, convierta el documento a PDF y reenvíelo.</p>"
        ),
    }

    reply_body = error_messages.get(error_type, error_messages["CORRUPTED_PDF"])
    reply_body += (
        f"<p><strong>Referencia:</strong> Correo del {datetime.now().strftime('%d/%m/%Y')}</p>"
        f"<p>Gracias por su colaboración.</p>"
        f"<p>— VitalSync SST | Seracis</p>"
    )

    # Enviar respuesta al hilo
    result = reply_to_email_thread(
        sender_email=sender_email,
        original_subject=original_subject,
        original_message_id=original_message_id,
        reply_body=reply_body,
    )

    # Notificar al Analista SST
    notify_analyst_platform(
        tipo=TipoNotificacion.NEXUS,
        titulo=f"📄 NEXUS solicitó reenvío de PDF — {error_type}",
        mensaje=f"Error: {error_detail}. Se respondió al email de {sender_email} solicitando reenvío.",
        caso_id=caso_id,
        urgencia=UrgenciaNotificacion.NORMAL,
    )

    # Registrar decisión
    db = _get_db_session()
    try:
        if caso_id:
            registrar_decision(
                db, caso_id,
                decision_type="OCR_RETRY",
                reason=f"OCR falló: {error_type} — {error_detail}",
                action_taken=f"Email de reenvío enviado a {sender_email}",
                agent="NEXUS",
                outcome=result.get("status", "unknown"),
            )
        db.commit()
    finally:
        db.close()

    event_bus.publish(Events.OCR_RETRY_REQUESTED, {
        "error_type": error_type,
        "sender_email": sender_email,
        "caso_id": caso_id,
    })

    return {
        "status": "handled",
        "error_type": error_type,
        "reply_result": result,
    }


def handle_ocr_identity_mismatch(sender_email: str, original_subject: str,
                                 original_message_id: str, expected_doc: str, 
                                 expected_name: str, read_doc: str, read_name: str, caso_id: int) -> dict:
    """
    Skill 2: Suplantación o Error de Identidad.
    Llamado cuando Gemini detecta que la cédula del PDF no coincide con la del caso.
    """
    logger.warning(f"🚨 NEXUS: Mismatch de identidad en caso #{caso_id}. Esperado: {expected_doc}, Leído: {read_doc}")

    reply_body = (
        "<p>Estimado equipo de la IPS,</p>"
        "<p>Hemos recibido un resultado médico asociado a este caso, pero hemos detectado una <strong>inconsistencia de identidad</strong> que nos impide procesarlo por políticas de confidencialidad.</p>"
        f"<ul>"
        f"<li><strong>Referencia del caso:</strong> {expected_name} (Documento: {expected_doc})</li>"
        f"<li><strong>Datos encontrados en el PDF:</strong> {read_name} (Documento: {read_doc})</li>"
        f"</ul>"
        "<p>Para evitar una brecha de Habeas Data, el documento ha sido descartado de nuestros sistemas. "
        "Por favor verifique el archivo correcto y reenvíelo adjunto a este mismo correo.</p>"
        "<p>Gracias por su colaboración.</p>"
        "<p>— VitalSync SST | Seracis</p>"
    )

    # Enviar respuesta al hilo
    result = reply_to_email_thread(
        sender_email=sender_email,
        original_subject=original_subject,
        original_message_id=original_message_id,
        reply_body=reply_body,
    )

    # Registrar evento y alerta
    db = _get_db_session()
    try:
        desc = f"Mismatch de identidad PDF. Esperado: {expected_doc}, Leído: {read_doc}."
        
        notify_analyst_platform(
            tipo=TipoNotificacion.NEXUS,
            titulo=f"🚨 Confidencialidad Protegida — {expected_name}",
            mensaje=f"La IPS envió el PDF de otra persona ({read_name}). El archivo fue descartado y se solicitó reenvío automático.",
            caso_id=caso_id,
            urgencia=UrgenciaNotificacion.ALTA,
        )

        registrar_decision(
            db, caso_id,
            decision_type="IDENTITY_MISMATCH",
            reason=desc,
            action_taken=f"PDF descartado. Email solicitando corrección enviado a {sender_email}",
            agent="NEXUS",
            outcome=result.get("status", "unknown"),
        )
        
        # Guardar en AnomalyLog
        anomaly = AnomalyLog(
            caso_id=caso_id,
            anomaly_type="IDENTITY_MISMATCH",
            severity="critical",
            description=desc,
        )
        db.add(anomaly)
        db.commit()

    finally:
        db.close()

    return {
        "status": "handled",
        "action": "reply_sent_and_discarded",
        "reply_result": result,
    }


# ═══════════════════════════════════════════════════════════════
#   QUERY HELPERS (para endpoints y tools)
# ═══════════════════════════════════════════════════════════════

def get_last_nexus_report() -> dict:
    """Retorna el último reporte de NEXUS."""
    db = _get_db_session()
    try:
        report = db.query(NexusReport).order_by(
            NexusReport.cycle_timestamp.desc()
        ).first()
        if not report:
            return {"status": "No hay reportes de NEXUS aún."}
        return {
            "id": report.id,
            "timestamp": report.cycle_timestamp.strftime("%d/%m/%Y %H:%M"),
            "health_score": report.health_score,
            "cases_reviewed": report.cases_reviewed,
            "anomalies_found": report.anomalies_found,
            "actions_taken": report.actions_taken,
            "alerts_sent": report.alerts_sent,
            "duration_seconds": report.duration_seconds,
        }
    finally:
        db.close()


def get_active_anomalies() -> list[dict]:
    """Retorna anomalías no resueltas."""
    db = _get_db_session()
    try:
        anomalies = db.query(AnomalyLog).filter(
            AnomalyLog.resolved_at == None
        ).order_by(AnomalyLog.detected_at.desc()).limit(20).all()
        return [
            {
                "id": a.id,
                "type": a.anomaly_type,
                "severity": a.severity,
                "description": a.description,
                "caso_id": a.caso_id,
                "detected_at": a.detected_at.strftime("%d/%m/%Y %H:%M"),
            }
            for a in anomalies
        ]
    finally:
        db.close()
