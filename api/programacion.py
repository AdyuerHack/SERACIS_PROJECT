"""
Endpoints de integración para el equipo de Programación de Turnos.
Permite recibir la confirmación de la fecha de un examen (ya sea manual
desde un portal o mediante un RPA que lee el Excel compartido).
"""

import logging
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from core.models import get_db, CasoSST, EstadoCaso, registrar_evento, TokenSST, TipoToken
from core.event_bus import event_bus, Events
import uuid

logger = logging.getLogger("api_programacion")
router = APIRouter()

class ConfirmacionTurno(BaseModel):
    fecha_cita: datetime
    notas: str | None = None

@router.post("/api/programacion/casos/{caso_id}/confirmar", tags=["📅 Programación"])
def confirmar_turno(caso_id: int, payload: ConfirmacionTurno, db=Depends(get_db)):
    """
    Confirma la fecha de programación para un caso en estado ESPERANDO_PROGRAMACION.
    Avanza el caso a PROGRAMADO y genera el TokenSST (Link Mágico).
    """
    caso = db.query(CasoSST).filter(CasoSST.id == caso_id).first()
    if not caso:
        raise HTTPException(status_code=404, detail="Caso no encontrado")

    if caso.estado != EstadoCaso.ESPERANDO_PROGRAMACION:
        raise HTTPException(
            status_code=400, 
            detail=f"El caso está en estado {caso.estado}, debe estar en ESPERANDO_PROGRAMACION"
        )

    # 1. Actualizar estado y fecha
    caso.estado = EstadoCaso.PROGRAMADO
    caso.fecha_cita_programada = payload.fecha_cita
    caso.updated_at = datetime.utcnow()
    
    # Si estaba bloqueado/escalado por demora, lo desbloqueamos
    caso.auto_escalated = False
    caso.escalation_level = 0
    caso.priority_score = max(0, caso.priority_score - 20) # Reducimos prioridad
    
    # 2. Generar el Token (Link Mágico de Citación)
    token_str = str(uuid.uuid4())
    token = TokenSST(
        caso_id=caso.id,
        token=token_str,
        tipo=TipoToken.CITACION
    )
    db.add(token)

    # 3. Registrar Evento
    notas_str = f" (Notas: {payload.notas})" if payload.notas else ""
    registrar_evento(
        db, caso.id,
        "📅 Fecha de examen confirmada por Programación",
        f"Fecha asignada: {payload.fecha_cita.strftime('%Y-%m-%d %H:%M')}. "
        f"Se generó el link de citación y el caso avanza a PROGRAMADO.{notas_str}"
    )

    db.commit()

    # 4. Publicar evento (Para que el agente o email service envíe el link al empleado)
    event_bus.publish(Events.SCHEDULING_CONFIRMED, {
        "caso_id": caso.id,
        "employee_name": caso.employee_name,
        "fecha_cita": payload.fecha_cita.isoformat(),
        "token": token_str
    })

    logger.info(f"✅ Caso #{caso.id} PROGRAMADO para {payload.fecha_cita}")
    
    return {
        "status": "success",
        "message": "Turno confirmado y citación generada.",
        "caso_id": caso.id,
        "token_citacion": token_str
    }
