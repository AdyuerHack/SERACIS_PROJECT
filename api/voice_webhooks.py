"""
Webhooks para el servicio de Voice AI (Vapi.ai).
Recibe el resumen y la transcripción de la llamada una vez finalizada.
"""

import logging
from fastapi import APIRouter, Request, BackgroundTasks
from pydantic import BaseModel
from typing import Any

from core.event_bus import event_bus
from core.models import get_db, CasoSST, registrar_evento

logger = logging.getLogger("voice_webhooks")
router = APIRouter()

@router.post("/api/voice/callback", tags=["🎙️ Voice AI"])
async def vapi_call_webhook(request: Request, background_tasks: BackgroundTasks):
    """
    Recibe el payload final de la llamada desde Vapi.
    Extrae el sumario y actualiza el caso.
    """
    try:
        payload = await request.json()
    except Exception:
        return {"status": "ignored", "message": "Invalid JSON"}

    message_type = payload.get("message", {}).get("type")
    
    # Solo nos interesa cuando el reporte final de la llamada está listo
    if message_type == "end-of-call-report":
        call_report = payload.get("message", {})
        summary = call_report.get("summary", "Sin resumen.")
        transcript = call_report.get("transcript", "")
        call_id = call_report.get("callId", "unknown")
        
        logger.info(f"🎙️ Llamada {call_id} finalizada. Resumen: {summary}")
        
        # Enviar al ActivityFeed vía event bus
        background_tasks.add_task(
            event_bus.publish, 
            "AGENT_ACTION", 
            {
                "action": "Llamada Finalizada", 
                "detalle": f"NEXUS realizó llamada. Resumen: {summary}"
            }
        )
        
        # Opcional: si logramos pasar el caso_id en los custom data de Vapi,
        # podríamos actualizar el caso directamente aquí en background.

    return {"status": "received"}
