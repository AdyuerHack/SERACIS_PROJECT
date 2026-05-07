"""
══════════════════════════════════════════════════════════════════
  Decision Engine — VitalSync SST v4.0
  Motor de decisiones autónomas:
  - Priority Score (0-100) para cada caso
  - Reglas de escalamiento automático
  - Ranking de cola de trabajo
  - Detección de conflictos y sugerencias de programación
══════════════════════════════════════════════════════════════════
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from core.config import settings
from core.models import (
    CasoSST,
    DecisionLog,
    EstadoCaso,
    AptitudMedica,
    TipoToken,
    TokenSST,
    get_db,
    registrar_decision,
    crear_notificacion,
    TipoNotificacion,
    UrgenciaNotificacion,
)

logger = logging.getLogger("decision_engine")


# ═══════════════════════════════════════════════════════════════
#   DATA CLASSES
# ═══════════════════════════════════════════════════════════════

@dataclass
class EscalationDecision:
    """Resultado de la evaluación de escalamiento."""
    should_escalate: bool = False
    level: int = 0                    # 0=none, 1=analyst, 2=supervisor
    reason: str = ""
    action: str = ""                  # Acción recomendada
    urgency: str = "normal"           # normal | alta | critica
    channels: list = field(default_factory=list)  # ["platform", "push", "email", "whatsapp"]


@dataclass
class CasoPriority:
    """Caso con su score de prioridad calculado."""
    caso_id: int
    employee_name: str
    employee_document: str
    estado: str
    score: int
    breakdown: dict
    escalation: EscalationDecision


# ═══════════════════════════════════════════════════════════════
#   PRIORITY SCORE CALCULATOR
# ═══════════════════════════════════════════════════════════════

# Pesos del algoritmo de priorización
WEIGHTS = {
    "dias_vencido": 15,         # x días = peso mayor por urgencia temporal
    "tipo_examen": 20,          # INGRESO=20, PERIODICO=10, RETIRO=5
    "cargo_riesgo": 15,         # Vigilante campo=15, administrativo=5
    "sla_riesgo": 10,           # SLA >7d = 10, 3-7d = 5
    "sin_historial": 25,        # Sin examen previo = máxima prioridad
    "bloqueado_operacion": 15,  # NO APTO activo
}

# Cargos de alto riesgo operativo (normalizados a minúsculas para comparación)
CARGOS_ALTO_RIESGO = [
    "vigilante", "escolta", "supervisor de seguridad", "conductor",
    "guarda", "operador", "patrullero", "agente",
]


def calculate_priority_score(caso: CasoSST) -> int:
    """
    Calcula el Score de Prioridad (0-100) para un caso SST.

    Fórmula:
        score = (
            dias_factor + tipo_factor + cargo_factor +
            sla_factor + historial_factor + bloqueo_factor
        ) → Normalizado a [0-100]
    """
    score = 0
    now = datetime.utcnow()

    # 1. Factor: Días vencido / antigüedad del caso
    dias_abierto = (now - caso.created_at).days
    if caso.fecha_proximo_examen:
        dias_vencido = (now - caso.fecha_proximo_examen).days
        if dias_vencido > 0:
            score += min(dias_vencido * 2, WEIGHTS["dias_vencido"])  # Cap at weight
        else:
            # Por vencer: más cerca = más score
            dias_para_vencer = abs(dias_vencido)
            if dias_para_vencer <= 7:
                score += WEIGHTS["dias_vencido"]
            elif dias_para_vencer <= 15:
                score += WEIGHTS["dias_vencido"] * 0.7
            elif dias_para_vencer <= 30:
                score += WEIGHTS["dias_vencido"] * 0.4
    else:
        # Sin fecha de vencimiento: usar antigüedad del caso
        score += min(dias_abierto * 1.5, WEIGHTS["dias_vencido"])

    # 2. Factor: Tipo de examen
    tipo = (caso.tipo_examen or "").upper()
    if tipo == "INGRESO":
        score += WEIGHTS["tipo_examen"]          # 20 — máxima prioridad
    elif tipo == "PERIODICO":
        score += WEIGHTS["tipo_examen"] * 0.5    # 10
    elif tipo == "RETIRO":
        score += WEIGHTS["tipo_examen"] * 0.25   # 5
    else:
        score += WEIGHTS["tipo_examen"] * 0.3    # 6 — desconocido

    # 3. Factor: Cargo de riesgo
    cargo = (caso.cargo or "").lower()
    is_alto_riesgo = any(r in cargo for r in CARGOS_ALTO_RIESGO)
    if is_alto_riesgo:
        score += WEIGHTS["cargo_riesgo"]          # 15
    else:
        score += WEIGHTS["cargo_riesgo"] * 0.33   # 5

    # 4. Factor: Riesgo SLA
    if caso.estado in (EstadoCaso.PROGRAMADO, EstadoCaso.ESPERANDO_RESULTADO,
                       EstadoCaso.ESPERANDO_PROGRAMACION):
        if dias_abierto >= 7:
            score += WEIGHTS["sla_riesgo"]        # 10 — crítico
        elif dias_abierto >= 3:
            score += WEIGHTS["sla_riesgo"] * 0.5  # 5 — alto

    # 5. Factor: Sin historial de exámenes
    if tipo == "INGRESO" or (not caso.fecha_proximo_examen and caso.estado == EstadoCaso.ESPERANDO_PROGRAMACION):
        score += WEIGHTS["sin_historial"]         # 25

    # 6. Factor: Bloqueo operacional
    if caso.esta_bloqueado_operacion:
        score += WEIGHTS["bloqueado_operacion"]   # 15
    elif caso.aptitud_medica == AptitudMedica.APTO_RESTRICCIONES:
        score += WEIGHTS["bloqueado_operacion"] * 0.5  # 7.5

    # Normalizar a 0-100
    max_possible = sum(WEIGHTS.values())  # 100
    normalized = int(min(score / max_possible * 100, 100))

    return normalized


def _score_breakdown(caso: CasoSST) -> dict:
    """Retorna el desglose del score para transparencia."""
    now = datetime.utcnow()
    dias_abierto = (now - caso.created_at).days

    return {
        "dias_abierto": dias_abierto,
        "tipo_examen": caso.tipo_examen or "N/A",
        "cargo": caso.cargo or "N/A",
        "bloqueado": caso.esta_bloqueado_operacion,
        "aptitud": caso.aptitud_medica,
        "tiene_fecha_vencimiento": caso.fecha_proximo_examen is not None,
    }


# ═══════════════════════════════════════════════════════════════
#   ESCALATION RULES
# ═══════════════════════════════════════════════════════════════

def evaluate_escalation(caso: CasoSST, score: int) -> EscalationDecision:
    """
    Evalúa las reglas de escalamiento para un caso.
    Retorna la decisión con canales, nivel y razón.
    """
    decision = EscalationDecision()
    now = datetime.utcnow()
    dias_abierto = (now - caso.created_at).days

    # ─── Regla 1: Score > 90 → Escalar al Supervisor ───────────
    if score > 90:
        decision.should_escalate = True
        decision.level = 2  # supervisor
        decision.urgency = "critica"
        decision.reason = f"Score crítico ({score}/100). Requiere atención inmediata del Supervisor."
        decision.action = "Notificar al Supervisor via Email + WhatsApp"
        decision.channels = ["platform", "push", "email", "whatsapp", "voice"]
        return decision

    # ─── Regla 2: Score > 75 → Alertar al Analista SST ─────────
    if score > 75:
        decision.should_escalate = True
        decision.level = 1  # analyst
        decision.urgency = "alta"
        decision.reason = f"Score alto ({score}/100). Requiere seguimiento prioritario."
        decision.action = "Notificar al Analista SST en plataforma + push"
        decision.channels = ["platform", "push"]
        return decision

    # ─── Regla 3: NO_APTO + empleado activo → Supervisor ───────
    if caso.aptitud_medica == AptitudMedica.NO_APTO and not caso.esta_bloqueado_operacion:
        decision.should_escalate = True
        decision.level = 2
        decision.urgency = "critica"
        decision.reason = "Empleado NO APTO sin bloqueo operacional. Riesgo SST activo."
        decision.action = "Bloquear en Odoo + Notificar Supervisor"
        decision.channels = ["platform", "push", "email", "whatsapp", "voice"]
        return decision

    # ─── Regla 4: Firma pendiente > 48h → Escalamiento gradual ─
    if caso.estado == EstadoCaso.PROGRAMADO:
        firma_token = None
        for t in caso.tokens:
            if t.tipo == TipoToken.CITACION and not t.usado:
                firma_token = t
                break
        if firma_token:
            horas_pendiente = (now - firma_token.created_at).total_seconds() / 3600
            if horas_pendiente > 72:
                decision.should_escalate = True
                decision.level = 2
                decision.urgency = "critica"
                decision.reason = f"Firma de citación pendiente hace {int(horas_pendiente)}h. Sin respuesta."
                decision.action = "Escalar al Supervisor + bloqueo preventivo"
                decision.channels = ["platform", "push", "email", "whatsapp", "voice"]
                return decision
            elif horas_pendiente > 48:
                decision.should_escalate = True
                decision.level = 1
                decision.urgency = "alta"
                decision.reason = f"Firma de citación pendiente hace {int(horas_pendiente)}h."
                decision.action = "Notificar al Analista SST"
                decision.channels = ["platform", "push"]
                return decision

    # ─── Regla 4.1: Esperando Programación > 24h, 48h, 72h ────
    if caso.estado == EstadoCaso.ESPERANDO_PROGRAMACION:
        horas_pendiente = (now - caso.created_at).total_seconds() / 3600
        if horas_pendiente > 72:
            decision.should_escalate = True
            decision.level = 1
            decision.urgency = "critica"
            decision.reason = f"Programación demorada por {int(horas_pendiente)}h. Posible bloqueo operativo."
            decision.action = "Escalar al Analista SST"
            decision.channels = ["platform", "email"]
            return decision
        elif horas_pendiente > 48:
            decision.should_escalate = True
            decision.level = 0
            decision.urgency = "alta"
            decision.reason = f"Programación demorada por {int(horas_pendiente)}h."
            decision.action = "Llamar al Programador (Voice AI)"
            decision.channels = ["voice"]
            return decision
        elif horas_pendiente > 24:
            decision.should_escalate = True
            decision.level = 0
            decision.urgency = "normal"
            decision.reason = f"Programación demorada por {int(horas_pendiente)}h."
            decision.action = "WhatsApp al Programador"
            decision.channels = ["whatsapp"]
            return decision

    # ─── Regla 5: SLA >3 días sin avanzar → Analista ───────────
    if dias_abierto >= 3 and caso.estado not in (EstadoCaso.CERRADO, EstadoCaso.RESULTADO_RECIBIDO):
        decision.should_escalate = True
        decision.level = 1
        decision.urgency = "alta" if dias_abierto >= 7 else "normal"
        decision.reason = f"Caso sin avanzar hace {dias_abierto} días."
        decision.action = "Alertar al Analista SST"
        decision.channels = ["platform"]
        if dias_abierto >= 7:
            decision.channels.append("push")
        return decision

    return decision


# ═══════════════════════════════════════════════════════════════
#   RANKING & SCHEDULING
# ═══════════════════════════════════════════════════════════════

def rank_cases_by_priority(db: Session) -> list[CasoPriority]:
    """
    Ordena todos los casos activos por priority score descendente.
    Retorna la cola priorizada de trabajo del Analista SST.
    """
    casos = db.query(CasoSST).filter(
        CasoSST.estado.notin_([EstadoCaso.CERRADO])
    ).all()

    priorities = []
    for caso in casos:
        score = calculate_priority_score(caso)
        escalation = evaluate_escalation(caso, score)
        breakdown = _score_breakdown(caso)

        priorities.append(CasoPriority(
            caso_id=caso.id,
            employee_name=caso.employee_name,
            employee_document=caso.employee_document or "-",
            estado=caso.estado,
            score=score,
            breakdown=breakdown,
            escalation=escalation,
        ))

    # Ordenar por score descendente
    priorities.sort(key=lambda p: p.score, reverse=True)
    return priorities


def update_all_priority_scores(db: Session) -> dict:
    """
    Recalcula los scores de todos los casos activos.
    Llamado por NEXUS cada 30 min.
    Retorna resumen de la actualización.
    """
    casos = db.query(CasoSST).filter(
        CasoSST.estado.notin_([EstadoCaso.CERRADO])
    ).all()

    updated = 0
    escalations_needed = 0

    for caso in casos:
        old_score = caso.priority_score
        new_score = calculate_priority_score(caso)
        escalation = evaluate_escalation(caso, new_score)

        caso.priority_score = new_score
        caso.decision_reason = escalation.reason if escalation.should_escalate else None
        caso.last_decision_at = datetime.utcnow()

        if escalation.should_escalate:
            caso.escalation_level = escalation.level
            escalations_needed += 1

        if old_score != new_score:
            updated += 1

    db.commit()

    logger.info(
        f"⚖️ Priority scores actualizados: {updated}/{len(casos)} cambiaron | "
        f"{escalations_needed} requieren escalamiento"
    )

    return {
        "total_cases": len(casos),
        "scores_updated": updated,
        "escalations_needed": escalations_needed,
    }


def auto_decide_scheduling_order(db: Session) -> list[dict]:
    """
    Propone el orden óptimo de programación basado en scores,
    agrupando por zona geográfica cuando es posible.
    """
    casos = db.query(CasoSST).filter(
        CasoSST.estado.in_([EstadoCaso.ESPERANDO_PROGRAMACION, EstadoCaso.POR_PROGRAMAR])
    ).all()

    if not casos:
        return []

    # Calcular scores
    scored_cases = []
    for caso in casos:
        score = calculate_priority_score(caso)
        scored_cases.append({
            "caso_id": caso.id,
            "employee_name": caso.employee_name,
            "employee_document": caso.employee_document or "-",
            "cargo": caso.cargo or "Sin cargo",
            "tipo_examen": caso.tipo_examen or "N/A",
            "zona": caso.zona_geografica or "Sin zona",
            "score": score,
            "dias_abierto": (datetime.utcnow() - caso.created_at).days,
        })

    # Ordenar por score descendente, luego agrupar por zona
    scored_cases.sort(key=lambda c: c["score"], reverse=True)

    return scored_cases


def should_send_reminder(caso: CasoSST) -> dict:
    """
    Evalúa si un caso necesita un recordatorio y determina el tono.
    Retorna dict con should_send, tone, y reason.
    """
    now = datetime.utcnow()

    # Verificar si hay firma pendiente
    firma_pendiente = False
    horas_desde_creacion = 0

    for token in caso.tokens:
        if not token.usado:
            horas_desde_creacion = (now - token.created_at).total_seconds() / 3600
            firma_pendiente = True
            break

    if not firma_pendiente:
        return {"should_send": False}

    # No enviar fuera de horario laboral (7 AM - 8 PM)
    hora_actual = now.hour
    if hora_actual < 7 or hora_actual >= 20:
        return {
            "should_send": False,
            "reason": "Fuera de horario laboral. Se pospondrá al próximo ciclo.",
        }

    # No enviar si ya se envió recordatorio en las últimas 12h
    if caso.last_reminder_at:
        horas_desde_ultimo = (now - caso.last_reminder_at).total_seconds() / 3600
        if horas_desde_ultimo < 12:
            return {
                "should_send": False,
                "reason": f"Último recordatorio hace {int(horas_desde_ultimo)}h. Esperar.",
            }

    # Determinar tono según historial
    if caso.reminder_count == 0 and horas_desde_creacion >= 24:
        return {
            "should_send": True,
            "tone": "amigable",
            "reason": "Primer recordatorio (24h sin firma).",
            "attempt": 1,
        }
    elif caso.reminder_count == 1 and horas_desde_creacion >= 48:
        return {
            "should_send": True,
            "tone": "directo",
            "reason": "Segundo recordatorio (48h). Tono más directo.",
            "attempt": 2,
        }
    elif caso.reminder_count >= 2 and horas_desde_creacion >= 72:
        return {
            "should_send": True,
            "tone": "urgente",
            "reason": "Tercer recordatorio (72h). Tono urgente + escalamiento.",
            "attempt": 3,
        }

    return {"should_send": False}
