"""
══════════════════════════════════════════════════════════════════
  NEXUS Memory System — VitalSync SST v5.0
  Maneja la memoria episódica y el aprendizaje de NEXUS.
══════════════════════════════════════════════════════════════════
"""

import logging
from datetime import datetime
from sqlalchemy.orm import Session

from core.models import NexusMemory, NexusCycleAction, get_db

logger = logging.getLogger("nexus_memory")


def get_active_memories(db: Session, limit: int = 10) -> list[dict]:
    """Obtiene los patrones de memoria activos con mayor confianza."""
    memories = (
        db.query(NexusMemory)
        .filter(NexusMemory.is_active == True)
        .order_by(NexusMemory.confidence_score.desc())
        .limit(limit)
        .all()
    )
    
    return [
        {
            "id": m.id,
            "pattern": m.pattern_trigger,
            "action_taken": m.action_taken,
            "outcome": m.outcome,
            "confidence": m.confidence_score,
            "notes": m.notes
        }
        for m in memories
    ]


def record_learned_pattern(db: Session, pattern: str, action: str, outcome: str = "pending", notes: str = None) -> NexusMemory:
    """Registra un nuevo patrón o actualiza uno existente si es muy similar."""
    # En una versión avanzada, aquí usaríamos embeddings para buscar similitud.
    # Por ahora, buscamos si hay una memoria con exactamente el mismo patrón.
    existing = db.query(NexusMemory).filter(NexusMemory.pattern_trigger == pattern).first()
    
    if existing:
        existing.times_applied += 1
        existing.last_applied_at = datetime.utcnow()
        existing.outcome = outcome
        if notes:
            existing.notes = notes
        db.commit()
        db.refresh(existing)
        return existing

    new_memory = NexusMemory(
        pattern_trigger=pattern,
        action_taken=action,
        outcome=outcome,
        notes=notes,
        last_applied_at=datetime.utcnow()
    )
    db.add(new_memory)
    db.commit()
    db.refresh(new_memory)
    
    logger.info(f"🧠 NEXUS aprendió un nuevo patrón: {pattern}")
    return new_memory


def update_memory_feedback(db: Session, memory_id: int, confirmed: bool, notes: str = None):
    """Actualiza la confianza de un patrón basado en el feedback del analista."""
    memory = db.query(NexusMemory).filter(NexusMemory.id == memory_id).first()
    if not memory:
        return
    
    if confirmed:
        memory.times_confirmed += 1
        memory.outcome = "confirmed"
        # Sube la confianza, cap a 1.0
        memory.confidence_score = min(1.0, memory.confidence_score + 0.1)
    else:
        memory.times_rejected += 1
        memory.outcome = "rejected"
        # Baja la confianza, min a 0.0
        memory.confidence_score = max(0.0, memory.confidence_score - 0.2)
        
        # Si la confianza es muy baja, desactivar
        if memory.confidence_score < 0.2:
            memory.is_active = False
            logger.warning(f"🧠 NEXUS olvidó un patrón por bajo performance: {memory.pattern_trigger}")

    if notes:
        memory.notes = notes

    db.commit()


def log_cycle_action(db: Session, cycle_id: int, tool_called: str, args: str, result: str, reasoning: str, caso_id: int = None):
    """Registra una acción específica tomada por NEXUS durante su loop agentico."""
    action_log = NexusCycleAction(
        cycle_id=cycle_id,
        caso_id=caso_id,
        tool_called=tool_called,
        tool_args=args,
        tool_result=result,
        nexus_reasoning=reasoning
    )
    db.add(action_log)
    db.commit()
