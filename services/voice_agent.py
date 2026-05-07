"""
Servicio de Integración con Vapi.ai (Voice AI)
Orquesta llamadas telefónicas autónomas con comportamiento "humano"
para destrabar flujos y alertar a diversos roles en VitalSync.
"""

import logging
import requests
import json
from datetime import datetime

from core.config import settings

logger = logging.getLogger("voice_agent")

def generate_system_prompt(role: str, context: dict) -> str:
    """Genera las instrucciones de comportamiento para el agente de voz según a quién llame."""
    
    base_prompt = (
        "Eres ADYU, el agente de inteligencia artificial de Seguridad y Salud en el Trabajo (SST) de la empresa Seracis. "
        "Estás haciendo una llamada telefónica. Habla de manera natural, humana, empática y MUY concisa. "
        "No uses listas con viñetas ni hables como un robot. Tu tono debe ser profesional. "
        "Si te interrumpen, detente y escucha. "
    )

    if role == "programador":
        return base_prompt + (
            f"Estás llamando a {context.get('name', 'el equipo de programación')}. "
            "El objetivo de tu llamada es coordinar la fecha para el examen médico del vigilante "
            f"{context.get('employee_name', 'pendiente')}. Su examen está por vencer o ya venció. "
            "Pregúntale en qué fecha de esta semana podemos agendarlo para que no afecte la operación. "
            "Si te dice una fecha, confírmala y despídete amablemente. Si dice que no puede ahora, "
            "recuérdale que es un requerimiento legal urgente."
        )
    elif role == "analista" or role == "supervisor":
        return base_prompt + (
            f"Estás llamando a {context.get('name', 'un supervisor')}. "
            "El objetivo es alertarle sobre un caso CRÍTICO que requiere su atención inmediata. "
            f"El caso es sobre el empleado {context.get('employee_name', 'N/A')}. "
            f"El motivo de la alerta es: {context.get('reason', 'riesgo legal inminente')}. "
            f"El score de prioridad actual es {context.get('score', 'alto')}. "
            "Pídele que por favor ingrese al sistema VitalSync para revisar el caso, ya que no se ha "
            "podido resolver automáticamente."
        )
    elif role == "vigilante":
        return base_prompt + (
            f"Estás llamando a {context.get('name', 'un colaborador')}. "
            "El objetivo es recordarle amablemente que tiene una cita médica pendiente de firmar "
            "o un examen próximo. Pregúntale si ha tenido algún inconveniente con la plataforma "
            "y recuérdale que es importante para su bienestar y para la empresa."
        )
    
    return base_prompt


def trigger_outbound_call(phone_number: str, role: str, context_data: dict) -> dict:
    """
    Ejecuta una llamada saliente utilizando Vapi.ai.
    """
    if not settings.VAPI_API_KEY:
        logger.warning(f"⚠️ VAPI_API_KEY no configurado. Simulando llamada a {phone_number} (Rol: {role})")
        _simulate_call(phone_number, role, context_data)
        return {"status": "simulado", "call_id": "sim_call_123"}

    url = "https://api.vapi.ai/call/phone"
    headers = {
        "Authorization": f"Bearer {settings.VAPI_API_KEY}",
        "Content-Type": "application/json"
    }

    system_prompt = generate_system_prompt(role, context_data)
    first_message = f"Hola {context_data.get('name', '')}, te hablo desde el sistema SST de Seracis. ¿Tienes un minuto?"

    payload = {
        "phoneNumberId": settings.VAPI_PHONE_NUMBER_ID,
        "customer": {
            "number": phone_number,
            "name": context_data.get("name", "Colaborador")
        },
        "assistant": {
            "firstMessage": first_message,
            "model": {
                "provider": "google",
                "model": "gemini-2.0-flash",
                "systemPrompt": system_prompt
            },
            "voice": {
                "provider": "eleven_labs",
                "voiceId": "bIHbv24MWmeRgasZH58o" # Voz genérica "Will" de ElevenLabs
            }
        }
    }

    try:
        response = requests.post(url, headers=headers, json=payload, timeout=10)
        if response.status_code in (200, 201):
            call_data = response.json()
            logger.info(f"✅ Llamada iniciada exitosamente a {phone_number} (ID: {call_data.get('id')})")
            return {"status": "iniciada", "call_id": call_data.get("id")}
        else:
            logger.error(f"❌ Error al iniciar llamada con Vapi: {response.text}")
            _simulate_call(phone_number, role, context_data)
            return {"status": "error", "message": response.text}
    except Exception as e:
        logger.error(f"❌ Excepción ejecutando llamada Vapi: {e}")
        _simulate_call(phone_number, role, context_data)
        return {"status": "error", "message": str(e)}


def _simulate_call(phone_number: str, role: str, context: dict):
    print()
    print("📞" * 35)
    print(f"  🎙️ SIMULACIÓN — LLAMADA IA (VAPI) A {phone_number}")
    print("📞" * 35)
    print(f"  Rol Destino: {role.upper()}")
    print(f"  Contexto: Empleado {context.get('employee_name')}")
    print(f"  Primer Mensaje: Hola {context.get('name')}, te hablo desde el sistema SST...")
    print("📞" * 35)
    print()
