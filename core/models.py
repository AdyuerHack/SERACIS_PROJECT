"""
══════════════════════════════════════════════════════════════════
  Modelos SQLAlchemy — VitalSync SST v4.0
  Tablas:
    - CasoSST (expedientes médicos con priority scoring)
    - TokenSST (links mágicos temporales)
    - AuditLog (timeline de eventos)
    - DecisionLog (decisiones autónomas del sistema)
    - NexusReport (reportes de ciclos de supervisión)
    - AnomalyLog (anomalías detectadas por NEXUS)
    - NotificacionSST (notificaciones internas del Analista)
══════════════════════════════════════════════════════════════════
"""

from datetime import datetime

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
)
from sqlalchemy.orm import declarative_base, relationship, sessionmaker

from core.config import settings

# ─── Engine & Session ────────────────────────────────────────────
engine = create_engine(
    settings.DATABASE_URL,
    connect_args={"check_same_thread": False},  # SQLite requiere esto
    echo=False,
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


# ─── Dependencia de FastAPI (inyección de sesión) ────────────────
def get_db():
    """Genera una sesión de BD por cada request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ─── Estados del flujo TO-BE ────────────────────────────────────
class EstadoCaso:
    POR_PROGRAMAR = "POR_PROGRAMAR"
    ESPERANDO_PROGRAMACION = "ESPERANDO_PROGRAMACION"  # Esperando que Programación confirme fecha en Odoo
    PROGRAMADO = "PROGRAMADO"
    NOTIFICADO_IPS = "NOTIFICADO_IPS"
    ESPERANDO_RESULTADO = "ESPERANDO_RESULTADO"
    RESULTADO_RECIBIDO = "RESULTADO_RECIBIDO"
    CERRADO = "CERRADO"


class AptitudMedica:
    PENDIENTE = "PENDIENTE"
    APTO = "APTO"
    NO_APTO = "NO_APTO"
    APTO_RESTRICCIONES = "APTO_RESTRICCIONES"


class TipoToken:
    CITACION = "CITACION"
    RECOMENDACION = "RECOMENDACION"


# ─── Tabla: Casos SST ──────────────────────────────────────────
class CasoSST(Base):
    __tablename__ = "casos_sst"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    odoo_employee_id = Column(Integer, nullable=False)
    employee_name = Column(String(200), nullable=False)
    employee_document = Column(String(50), nullable=True)
    cargo = Column(String(200), nullable=True)
    zona_geografica = Column(String(200), nullable=True)  # v4: para agrupación por zona
    tipo_examen = Column(String(50), nullable=True)  # INGRESO / PERIODICO / RETIRO
    estado = Column(String(50), default=EstadoCaso.POR_PROGRAMAR, nullable=False)
    concepto_medico = Column(String(100), nullable=True)
    aptitud_medica = Column(String(50), default=AptitudMedica.PENDIENTE, nullable=False)
    esta_bloqueado_operacion = Column(Boolean, default=False, nullable=False)
    restricciones = Column(Text, nullable=True)
    recomendaciones_ia = Column(Text, nullable=True)  # Borrador generado por Gemini
    recomendaciones_aprobadas = Column(Boolean, default=False)
    fecha_cita_programada = Column(DateTime, nullable=True)  # Fecha del turno
    fecha_proximo_examen = Column(DateTime, nullable=True)  # Calculado: último examen + 365d

    # ─── v4: Priority Scoring & Escalation ──────────────────
    priority_score = Column(Integer, default=0)               # Score calculado (0-100)
    escalation_level = Column(Integer, default=0)             # 0=normal, 1=alert, 2=critical
    last_decision_at = Column(DateTime, nullable=True)        # Última decisión autónoma
    decision_reason = Column(Text, nullable=True)             # Razón de la priorización
    auto_escalated = Column(Boolean, default=False)           # ¿NEXUS ya escaló este caso?
    reminder_count = Column(Integer, default=0)               # Recordatorios enviados
    last_reminder_at = Column(DateTime, nullable=True)        # Último recordatorio

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relación con tokens
    tokens = relationship("TokenSST", back_populates="caso")
    decisions = relationship("DecisionLog", back_populates="caso")

    def __repr__(self):
        return f"<CasoSST #{self.id} | {self.employee_name} | {self.estado}>"


# ─── Tabla: Tokens de Links Mágicos ────────────────────────────
class TokenSST(Base):
    __tablename__ = "tokens_sst"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    caso_id = Column(Integer, ForeignKey("casos_sst.id"), nullable=False)
    token = Column(String(64), unique=True, nullable=False, index=True)
    tipo = Column(String(20), nullable=False)  # CITACION o RECOMENDACION
    usado = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    # Relación inversa
    caso = relationship("CasoSST", back_populates="tokens")

    def __repr__(self):
        return f"<TokenSST {self.tipo} | usado={self.usado}>"


# ─── Tabla: Audit Log (Timeline) ──────────────────────────────
class AuditLog(Base):
    __tablename__ = "audit_log"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    caso_id = Column(Integer, ForeignKey("casos_sst.id"), nullable=False)
    accion = Column(String(200), nullable=False)
    detalle = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    caso = relationship("CasoSST", backref="audit_logs")

    def __repr__(self):
        return f"<AuditLog #{self.id} | {self.accion}>"


# ─── Tabla: Decision Log (Motor de Decisiones) ────────────────
class DecisionLog(Base):
    """Registro inmutable de cada decisión autónoma tomada por el sistema."""
    __tablename__ = "decision_log"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    caso_id = Column(Integer, ForeignKey("casos_sst.id"), nullable=True)
    decision_type = Column(String(100), nullable=False)  # ESCALATION, REMINDER, PRIORITY_UPDATE, OCR_RETRY, etc.
    score_at_decision = Column(Integer, nullable=True)
    reason = Column(Text, nullable=False)
    action_taken = Column(Text, nullable=True)
    agent = Column(String(20), nullable=False)  # "NEXUS" | "ADYU" | "SYSTEM"
    outcome = Column(String(20), default="pending")  # pending | success | failed
    created_at = Column(DateTime, default=datetime.utcnow)

    caso = relationship("CasoSST", back_populates="decisions")

    def __repr__(self):
        return f"<DecisionLog #{self.id} | {self.decision_type} | {self.agent}>"


# ─── Tabla: NEXUS Reports (Ciclos de Supervisión) ─────────────
class NexusReport(Base):
    """Reporte de cada ciclo de supervisión de NEXUS."""
    __tablename__ = "nexus_reports"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    cycle_timestamp = Column(DateTime, default=datetime.utcnow)
    health_score = Column(Integer, default=100)  # 0-100
    cases_reviewed = Column(Integer, default=0)
    anomalies_found = Column(Integer, default=0)
    actions_taken = Column(Integer, default=0)
    adyu_instructions = Column(Text, nullable=True)  # Instrucciones enviadas a ADYU
    alerts_sent = Column(Integer, default=0)
    report_json = Column(Text, nullable=True)  # Reporte completo en JSON
    duration_seconds = Column(Float, nullable=True)
    narrative = Column(Text, nullable=True)  # Resumen ejecutivo generado por IA

    def __repr__(self):
        return f"<NexusReport #{self.id} | health={self.health_score} | anomalies={self.anomalies_found}>"


# ─── Tabla: Anomaly Log (Anomalías detectadas por NEXUS) ──────
class AnomalyLog(Base):
    """Registro de anomalías detectadas por NEXUS."""
    __tablename__ = "anomaly_log"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    caso_id = Column(Integer, ForeignKey("casos_sst.id"), nullable=True)
    anomaly_type = Column(String(100), nullable=False)  # DUPLICATE_CASE, STUCK_CASE, EXPIRED_TOKEN, etc.
    severity = Column(String(20), nullable=False)  # low | medium | high | critical
    description = Column(Text, nullable=False)
    detected_at = Column(DateTime, default=datetime.utcnow)
    resolved_at = Column(DateTime, nullable=True)
    resolved_by = Column(String(50), nullable=True)  # "NEXUS" | "ADYU" | "ANALYST" | "SYSTEM"
    auto_resolved = Column(Boolean, default=False)

    caso = relationship("CasoSST")

    def __repr__(self):
        return f"<AnomalyLog #{self.id} | {self.anomaly_type} | {self.severity}>"


# ─── Tabla: Memoria Episódica (Aprendizaje de NEXUS) ──────────
class NexusMemory(Base):
    """Patrones aprendidos y excepciones autorizadas por el analista."""
    __tablename__ = "nexus_memory"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    pattern_trigger = Column(Text, nullable=False)  # Ej: "Vigilante con restricción de altura"
    action_taken = Column(Text, nullable=False)     # Ej: "Bloquear operación"
    outcome = Column(String(50), default="pending") # pending | confirmed | rejected
    confidence_score = Column(Float, default=0.5)   # 0.0 a 1.0
    times_applied = Column(Integer, default=1)
    times_confirmed = Column(Integer, default=0)
    times_rejected = Column(Integer, default=0)
    source = Column(String(50), default="NEXUS_LEARNED") # NEXUS_LEARNED | ANALYST_SEEDED
    is_active = Column(Boolean, default=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    last_applied_at = Column(DateTime, nullable=True)

    def __repr__(self):
        return f"<NexusMemory #{self.id} | conf={self.confidence_score} | {self.outcome}>"


# ─── Tabla: Acciones de Ciclo NEXUS ───────────────────────────
class NexusCycleAction(Base):
    """Acciones detalladas tomadas en un ciclo por NEXUS."""
    __tablename__ = "nexus_cycle_actions"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    cycle_id = Column(Integer, ForeignKey("nexus_reports.id"), nullable=False)
    caso_id = Column(Integer, ForeignKey("casos_sst.id"), nullable=True)
    tool_called = Column(String(100), nullable=False)
    tool_args = Column(Text, nullable=True)  # JSON
    tool_result = Column(Text, nullable=True) # JSON
    nexus_reasoning = Column(Text, nullable=True) # Razonamiento previo a actuar
    created_at = Column(DateTime, default=datetime.utcnow)

    def __repr__(self):
        return f"<NexusCycleAction #{self.id} | {self.tool_called}>"


# ─── Tabla: Notificaciones SST (para el Analista en plataforma) ─
class TipoNotificacion:
    ALERTA = "alerta"
    INFO = "info"
    ESCALAMIENTO = "escalamiento"
    ANOMALIA = "anomalia"
    NEXUS = "nexus"
    AUTORIZACION = "autorizacion" # Solicitud de confirmación a excepción rara


class UrgenciaNotificacion:
    NORMAL = "normal"
    ALTA = "alta"
    CRITICA = "critica"


class NotificacionSST(Base):
    """Notificaciones internas para el Analista SST en la plataforma."""
    __tablename__ = "notificaciones_sst"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    tipo = Column(String(30), nullable=False)  # alerta | info | escalamiento | anomalia | nexus
    titulo = Column(String(300), nullable=False)
    mensaje = Column(Text, nullable=False)
    caso_id = Column(Integer, ForeignKey("casos_sst.id"), nullable=True)
    leida = Column(Boolean, default=False)
    urgencia = Column(String(20), default=UrgenciaNotificacion.NORMAL)  # normal | alta | critica
    created_at = Column(DateTime, default=datetime.utcnow)
    leida_at = Column(DateTime, nullable=True)

    caso = relationship("CasoSST")

    def __repr__(self):
        return f"<NotificacionSST #{self.id} | {self.tipo} | leida={self.leida}>"


# ═══════════════════════════════════════════════════════════════
#   HELPERS
# ═══════════════════════════════════════════════════════════════

def registrar_evento(db, caso_id: int, accion: str, detalle: str = None):
    """Helper: registra un evento en el audit log de un caso."""
    log = AuditLog(caso_id=caso_id, accion=accion, detalle=detalle)
    db.add(log)
    db.commit()
    return log


def registrar_decision(db, caso_id: int, decision_type: str, reason: str,
                       action_taken: str = None, agent: str = "NEXUS",
                       score: int = None, outcome: str = "pending"):
    """Helper: registra una decisión autónoma en el decision log."""
    log = DecisionLog(
        caso_id=caso_id,
        decision_type=decision_type,
        score_at_decision=score,
        reason=reason,
        action_taken=action_taken,
        agent=agent,
        outcome=outcome,
    )
    db.add(log)
    db.commit()
    return log


def crear_notificacion(db, tipo: str, titulo: str, mensaje: str,
                       caso_id: int = None, urgencia: str = UrgenciaNotificacion.NORMAL):
    """Helper: crea una notificación para el Analista SST."""
    notif = NotificacionSST(
        tipo=tipo,
        titulo=titulo,
        mensaje=mensaje,
        caso_id=caso_id,
        urgencia=urgencia,
    )
    db.add(notif)
    db.commit()
    return notif


# ─── Crear tablas ───────────────────────────────────────────────
def init_db():
    """Crea las tablas en SQLite si no existen."""
    Base.metadata.create_all(bind=engine)
