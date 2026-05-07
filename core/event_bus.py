"""
Event Bus en memoria (Patrón Observador / Pub-Sub).
Desacopla los dominios sin necesidad de Redis o Kafka.
En producción se reemplazaría por un broker real.

Incluye un ActivityFeed en memoria para que el agente ADYU
tenga visibilidad en tiempo real de lo que ocurre en la plataforma.
"""

from datetime import datetime
from typing import Any, Callable

# Tipo de callback: recibe un dict con datos del evento
EventCallback = Callable[[dict[str, Any]], None]


class ActivityFeed:
    """
    Feed de actividad en memoria. Almacena los últimos N eventos
    del sistema para dar visibilidad al agente ADYU y al UI.
    """

    def __init__(self, max_items: int = 50):
        self._items: list[dict] = []
        self._max_items = max_items

    def push(self, event_name: str, data: dict[str, Any] | None = None):
        """Agrega un evento al feed."""
        item = {
            "event": event_name,
            "timestamp": datetime.now().strftime("%H:%M:%S"),
            "timestamp_full": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            "data": data or {},
        }
        self._items.insert(0, item)
        if len(self._items) > self._max_items:
            self._items = self._items[:self._max_items]

    def get_recent(self, limit: int = 10) -> list[dict]:
        """Retorna los últimos N eventos."""
        return self._items[:limit]

    def clear(self):
        """Limpia el feed."""
        self._items.clear()


class EventBus:
    """
    Bus de eventos singleton en memoria.
    Permite publicar y suscribirse a eventos por nombre.
    Ahora también alimenta el ActivityFeed automáticamente.

    Uso:
        bus = EventBus()
        bus.subscribe("DocExtractedEvent", mi_handler)
        bus.publish("DocExtractedEvent", {"cedula": "123"})
    """

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._subscribers: dict[str, list[EventCallback]] = {}
            cls._instance._feed: ActivityFeed | None = None
        return cls._instance

    def set_feed(self, feed: ActivityFeed):
        """Conecta un ActivityFeed para logging automático."""
        self._feed = feed

    def subscribe(self, event_name: str, callback: EventCallback) -> None:
        """Registra un callback para un evento específico."""
        if event_name not in self._subscribers:
            self._subscribers[event_name] = []
        self._subscribers[event_name].append(callback)

    def publish(self, event_name: str, data: dict[str, Any] | None = None) -> None:
        """Emite un evento, ejecutando todos los callbacks suscritos."""
        if data is None:
            data = {}

        # Auto-log al ActivityFeed
        if self._feed:
            self._feed.push(event_name, data)

        callbacks = self._subscribers.get(event_name, [])
        for callback in callbacks:
            try:
                callback(data)
            except Exception as e:
                print(f"[EVENT BUS ERROR] Evento '{event_name}' falló en callback: {e}")

    def clear(self) -> None:
        """Limpia todas las suscripciones (útil para tests)."""
        self._subscribers.clear()


# ─── Instancias globales ──────────────────────────────────────
activity_feed = ActivityFeed(max_items=50)
event_bus = EventBus()
event_bus.set_feed(activity_feed)


# ─── Nombres de eventos del sistema ────────────────────────────
class Events:
    """Catálogo centralizado de nombres de eventos."""

    # Dominio ERP
    EMPLOYEE_SYNCED = "EmployeeSyncedEvent"

    # Dominio Documental
    DOC_EXTRACTED = "DocExtractedEvent"

    # Dominio Workflow Core
    CITATION_CREATED = "CitationCreatedEvent"
    CITATION_SIGNED = "CitationSignedEvent"
    RECOMMENDATION_READY = "RecommendationReadyEvent"
    RECOMMENDATION_SIGNED = "RecommendationSignedEvent"
    CASE_CLOSED = "CaseClosedEvent"

    # Dominio de Notificaciones
    EXCEPTION_DETECTED = "ExceptionDetectedEvent"
    REMINDER_SENT = "ReminderSentEvent"

    # Dominio de Automatización
    EXPIRATION_DETECTED = "ExpirationDetectedEvent"
    IPS_NOTIFIED = "IPSNotifiedEvent"
    AI_RECOMMENDATION_GENERATED = "AIRecommendationGeneratedEvent"

    # Dominio de Programación (coordinación con área de Programación)
    SCHEDULING_ALERT_SENT = "SchedulingAlertSentEvent"        # SST → Odoo: alerta enviada
    SCHEDULING_CONFIRMED = "SchedulingConfirmedEvent"          # Odoo → SST: fecha confirmada

    # Dominio del Agente
    AGENT_ACTION = "AgentActionEvent"

    # ─── v4: Motor de Decisiones ──────────────────────────────
    PRIORITY_SCORE_UPDATED = "PriorityScoreUpdatedEvent"
    ESCALATION_TRIGGERED = "EscalationTriggeredEvent"

    # ─── v4: NEXUS Supervisor ─────────────────────────────────
    NEXUS_CYCLE_COMPLETED = "NexusCycleCompletedEvent"
    NEXUS_ANOMALY_DETECTED = "NexusAnomalyDetectedEvent"
    NEXUS_ESCALATION_TRIGGERED = "NexusEscalationTriggeredEvent"
    NEXUS_ADYU_INSTRUCTED = "NexusADYUInstructedEvent"

    # ─── v4: Notificaciones ───────────────────────────────────
    NOTIFICATION_CREATED = "NotificationCreatedEvent"
    OCR_RETRY_REQUESTED = "OCRRetryRequestedEvent"

