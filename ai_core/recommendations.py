"""
══════════════════════════════════════════════════════════════════
  Recommendation Engine — VitalSync SST
  Usa Gemini para generar borrador de recomendaciones laborales
  basado en concepto médico, restricciones y cargo del empleado.
══════════════════════════════════════════════════════════════════
"""

import json
import logging

from core.config import settings
from ai_core.llm_provider import get_llm_provider

logger = logging.getLogger("recommendation_engine")

RECOMMENDATION_PROMPT = """
Eres un experto en Seguridad y Salud en el Trabajo (SST) de Colombia.
Basándote en el concepto médico ocupacional de un colaborador, genera recomendaciones
laborales profesionales y accionables.

DATOS DEL CASO:
- Nombre del colaborador: {employee_name}
- Cargo: {cargo}
- Tipo de examen: {tipo_examen}
- Concepto médico: {concepto}
- Restricciones médicas: {restricciones}

GENERA UN JSON con esta estructura EXACTA (sin markdown, sin backticks):
{{
    "resumen_ejecutivo": "Resumen breve de 1-2 líneas del caso y su impacto",
    "recomendaciones_laborales": [
        "Recomendación 1 clara y accionable",
        "Recomendación 2 clara y accionable"
    ],
    "ajustes_puesto": [
        "Ajuste de puesto sugerido (si aplica, basado en restricciones)"
    ],
    "seguimiento": "Frecuencia y tipo de seguimiento recomendado",
    "nivel_riesgo": "BAJO | MEDIO | ALTO | CRÍTICO",
    "requiere_reubicacion": true/false
}}

REGLAS:
- Si el concepto es APTO sin restricciones, las recomendaciones son generales de bienestar.
- Si es APTO CON RESTRICCIONES, enfócate en los ajustes de puesto.
- Si es NO APTO, prioriza la reubicación y el seguimiento médico.
- Las recomendaciones deben ser específicas al cargo del colaborador.
- Responde SOLO con el JSON, sin texto adicional.
"""


async def generate_recommendations(
    employee_name: str,
    cargo: str,
    tipo_examen: str,
    concepto: str,
    restricciones: str,
) -> dict:
    """
    Genera borrador de recomendaciones usando Gemini.

    Returns:
        dict con recomendaciones estructuradas o mock en modo demo.
    """
    logger.info(f"🤖 Generando recomendaciones IA para {employee_name} ({concepto})")



    try:
        prompt = RECOMMENDATION_PROMPT.format(
            employee_name=employee_name,
            cargo=cargo or "No especificado",
            tipo_examen=tipo_examen or "PERIODICO",
            concepto=concepto,
            restricciones=restricciones or "Ninguna",
        )

        provider = get_llm_provider()
        raw = provider.generate_text(prompt=prompt)

        # Limpiar backticks si los hay
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[1] if "\n" in raw else raw[3:]
        if raw.endswith("```"):
            raw = raw[:-3]
        raw = raw.strip()

        result = json.loads(raw)
        logger.info(f"✅ Recomendaciones generadas: nivel_riesgo={result.get('nivel_riesgo')}")
        return result

    except json.JSONDecodeError as e:
        logger.error(f"❌ Error parseando JSON de Gemini: {e}")
        return _mock_recommendations(employee_name, cargo, concepto, restricciones)

    except Exception as e:
        logger.error(f"❌ Error en Gemini: {e}")
        return _mock_recommendations(employee_name, cargo, concepto, restricciones)


def _mock_recommendations(
    employee_name: str, cargo: str, concepto: str, restricciones: str
) -> dict:
    """Recomendaciones de fallback para modo demo."""
    is_restricted = "RESTRICCIONES" in (concepto or "").upper() or "NO APTO" in (concepto or "").upper()

    if is_restricted:
        return {
            "resumen_ejecutivo": f"El colaborador {employee_name} ({cargo}) presenta concepto '{concepto}' "
                                 f"que requiere atención del equipo SST.",
            "recomendaciones_laborales": [
                "Realizar seguimiento médico periódico según las restricciones indicadas.",
                "Informar al jefe directo sobre las restricciones para ajustar tareas.",
                "Programar revaluación médica en 3 meses.",
            ],
            "ajustes_puesto": [
                f"Ajustar funciones según restricciones: {restricciones or 'Ver concepto médico'}.",
                "Evaluar si el puesto actual es compatible con las restricciones.",
            ],
            "seguimiento": "Control médico cada 3 meses. Revaluación del cargo en 30 días.",
            "nivel_riesgo": "ALTO",
            "requiere_reubicacion": "NO APTO" in (concepto or "").upper(),
        }

    return {
        "resumen_ejecutivo": f"El colaborador {employee_name} ({cargo}) se encuentra APTO "
                             f"para continuar sus funciones.",
        "recomendaciones_laborales": [
            "Continuar con exámenes médicos periódicos según normativa.",
            "Mantener hábitos de vida saludables y participar en programas de bienestar.",
            "Usar elementos de protección personal según el cargo.",
        ],
        "ajustes_puesto": [],
        "seguimiento": "Examen periódico anual. Sin seguimiento adicional requerido.",
        "nivel_riesgo": "BAJO",
        "requiere_reubicacion": False,
    }
