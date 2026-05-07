"""
══════════════════════════════════════════════════════════════════
  NEXUS AI Module — VitalSync SST v5.0
  Capa de inteligencia para razonamiento complejo usando Gemini.
══════════════════════════════════════════════════════════════════
"""

import json
import logging

from core.config import settings
from ai_core.llm_provider import get_llm_provider

logger = logging.getLogger("nexus_ai")

def _call_gemini(prompt: str, json_mode: bool = True) -> dict | str:
    """Helper genérico para llamar al LLM."""
    provider = get_llm_provider()
    
    try:
        raw_response = provider.generate_text(prompt=prompt)
        
        if json_mode:
            clean = raw_response.strip()
            if clean.startswith("```json"):
                clean = clean[7:]
            if clean.startswith("```"):
                clean = clean[3:]
            if clean.endswith("```"):
                clean = clean[:-3]
            return json.loads(clean.strip())
        else:
            return raw_response.strip()
            
    except Exception as e:
        logger.error(f"❌ Error llamando a LLM en NEXUS AI: {e}")
        return {"error": str(e)} if json_mode else f"Error: {str(e)}"


def analyze_medical_restrictions(cargo: str, restricciones: str, memoria: list[dict] = None) -> dict:
    """
    Analiza semánticamente si las restricciones son incompatibles con el cargo.
    """
    memoria_str = json.dumps(memoria, ensure_ascii=False) if memoria else "Sin memoria previa."
    
    prompt = f"""
    Eres el agente de IA de Seguridad y Salud en el Trabajo (SST) para Seracis, empresa de vigilancia.
    Tu tarea es evaluar si las restricciones médicas de un empleado son incompatibles o representan un riesgo grave para su cargo.
    
    CARGO DEL EMPLEADO: {cargo}
    RESTRICCIONES MÉDICAS (Texto libre del médico): {restricciones}
    
    MEMORIA EPISÓDICA (Casos pasados similares y cómo se resolvieron):
    {memoria_str}
    
    Analiza semánticamente. Un "vigilante" no debe portar armas si tiene problemas psiquiátricos, o no debe hacer turnos nocturnos si tiene narcolepsia.
    
    Responde en JSON estricto:
    {{
        "is_contradiction": boolean (true si es grave/incompatible, false si es manejable),
        "severity": string ("low", "medium", "high", "critical"),
        "reasoning": string (explicación breve de por qué)
    }}
    """
    
    return _call_gemini(prompt)


def evaluate_rare_exception(caso_info: dict, memoria: list[dict] = None) -> dict:
    """
    Razona sobre un caso que no encaja en reglas predeterminadas.
    Decide si puede sugerir una acción o debe pedir autorización al humano.
    """
    memoria_str = json.dumps(memoria, ensure_ascii=False) if memoria else "Sin memoria previa."
    
    prompt = f"""
    Eres NEXUS, el Agente Supervisor Autónomo de VitalSync SST.
    Estás evaluando un "Edge Case" (caso excepcional) que no está cubierto por tus reglas estáticas.
    
    INFORMACIÓN DEL CASO:
    {json.dumps(caso_info, ensure_ascii=False, indent=2)}
    
    MEMORIA EPISÓDICA:
    {memoria_str}
    
    PRINCIPIOS:
    1. Ante duda alta o riesgo de despido/bloqueo injustificado, solicita autorización (requires_authorization = true).
    2. Si la memoria te da alta confianza sobre qué hacer, sugiere la acción directamente.
    
    Responde en JSON estricto:
    {{
        "reasoning": "Tu análisis de la situación",
        "proposed_action": "Acción que propones tomar (ej. bloquear en odoo, enviar email, cancelar caso)",
        "requires_authorization": boolean (true si el Analista SST debe aprobar esto antes de ejecutarlo),
        "confidence": float (0.0 a 1.0)
    }}
    """
    
    return _call_gemini(prompt)


def analyze_system_patterns(casos_activos: list[dict]) -> dict:
    """
    Busca patrones sistémicos en todos los casos activos (ej. IPS demorada).
    """
    if not casos_activos:
        return {"patterns": []}
        
    prompt = f"""
    Eres NEXUS, analista de datos de VitalSync SST.
    Busca patrones anómalos o sistémicos en esta lista de casos activos.
    Ejemplos: Muchos casos atorados en el mismo estado, una zona geográfica con muchos vencimientos, etc.
    
    CASOS ACTIVOS:
    {json.dumps(casos_activos, ensure_ascii=False)}
    
    Responde en JSON estricto:
    {{
        "patterns_detected": [
            {{
                "pattern_type": "ej. BOTTLE_NECK_IPS",
                "description": "Descripción clara del patrón",
                "severity": "medium|high|critical",
                "affected_cases": [id1, id2]
            }}
        ]
    }}
    Si no hay patrones relevantes, devuelve una lista vacía.
    """
    
    return _call_gemini(prompt)


def generate_cycle_narrative(metrics: dict, anomalies: list, actions: list) -> str:
    """
    Genera el resumen narrativo en lenguaje natural del ciclo de supervisión.
    """
    prompt = f"""
    Eres NEXUS, el Supervisor Autónomo de VitalSync SST. Has completado un ciclo de supervisión.
    Genera un resumen ejecutivo (narrativa) de 1 o 2 párrafos para el Analista SST, en tono profesional, claro y directo.
    
    MÉTRICAS:
    {json.dumps(metrics, ensure_ascii=False)}
    
    ANOMALÍAS ENCONTRADAS:
    {json.dumps(anomalies, ensure_ascii=False)}
    
    ACCIONES AUTÓNOMAS TOMADAS:
    {json.dumps(actions, ensure_ascii=False)}
    
    El resumen debe destacar lo más crítico (si lo hay) y lo que hiciste. No uses formato JSON, solo texto plano o markdown simple.
    """
    
    return _call_gemini(prompt, json_mode=False)
