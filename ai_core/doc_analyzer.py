"""
Módulo de Inteligencia Documental.
Usa Google Gemini 1.5 Flash para extraer datos estructurados
de escáneres médicos (PDFs / Imágenes).
"""

import base64
import json
import logging

from core.config import settings
from ai_core.llm_provider import get_llm_provider

logger = logging.getLogger("doc_intelligence")

# ─── Prompt de extracción médica ────────────────────────────────
EXTRACTION_PROMPT = """
Eres un analista médico experto en documentos de Seguridad y Salud en el Trabajo (SST).

Analiza el documento médico que te proporcionan y extrae la siguiente información.
Si algún campo no se encuentra en el documento, coloca "NO IDENTIFICADO".

Devuelve EXCLUSIVAMENTE un JSON válido con esta estructura exacta (sin texto adicional ni formateo markdown fuera del json):

{
    "cedula": "Número de cédula o documento de identidad del paciente",
    "nombre_paciente": "Nombre completo del paciente",
    "concepto": "APTO | APTO CON RESTRICCIONES | NO APTO | NO IDENTIFICADO",
    "restricciones": "Descripción de restricciones si aplica, o NO APLICA",
    "tipo_examen": "INGRESO | PERIODICO | RETIRO | NO IDENTIFICADO",
    "fecha_examen": "Fecha del examen en formato YYYY-MM-DD o NO IDENTIFICADO"
}
"""


async def extract_medical_data(file_bytes: bytes, filename: str) -> dict:
    """
    Envía una imagen/PDF a Gemini 1.5 y extrae datos médicos estructurados.

    Args:
        file_bytes: Bytes del archivo subido.
        filename: Nombre original del archivo.

    Returns:
        dict con los campos extraídos por la IA.
    """
    logger.info(f"🤖 Procesando documento con Gemini: {filename} ({len(file_bytes)} bytes)")

    provider = get_llm_provider()
    
    if not settings.GEMINI_API_KEY:
        logger.warning("No hay apiKey de Gemini. Se retornará un mock_data para la demo de Seracis.")
        return {
            "cedula": "1019000001",
            "nombre_paciente": "Juan Pérez",
            "concepto": "APTO CON RESTRICCIONES",  # Para que salte la alerta en demo
            "restricciones": "No levantar cargas mayores a 20kg",
            "tipo_examen": "PERIODICO",
            "fecha_examen": "2024-04-10"
        }

    # Detectar MIME type
    if filename.lower().endswith(".pdf"):
        mime = "application/pdf"
    elif filename.lower().endswith(".png"):
        mime = "image/png"
    else:
        mime = "image/jpeg"

    try:
        provider = get_llm_provider()
        raw_response = await provider.analyze_document(
            file_bytes=file_bytes,
            mime_type=mime,
            prompt=EXTRACTION_PROMPT
        )
        
        logger.info(f"📄 Respuesta IA cruda: {raw_response}")

        # Limpiar posibles backticks markdown de la respuesta
        clean = raw_response
        if clean.startswith("```"):
            clean = clean.split("\n", 1)[1] if "\n" in clean else clean[3:]
        if clean.endswith("```"):
            clean = clean[:-3]
        clean = clean.strip()

        result = json.loads(clean)
        logger.info(f"✅ Datos extraídos: Cédula={result.get('cedula')}, "
                     f"Concepto={result.get('concepto')}")
        return result

    except json.JSONDecodeError as e:
        logger.error(f"❌ Error parseando JSON de Gemini: {e}")
        return {
            "cedula": "NO IDENTIFICADO",
            "nombre_paciente": "NO IDENTIFICADO",
            "concepto": "NO DECLARADO",
            "restricciones": "NO APLICA",
            "tipo_examen": "NO IDENTIFICADO",
            "fecha_examen": "NO IDENTIFICADO",
            "error": f"Error de parseo: {str(e)}",
        }

    except Exception as e:
        logger.error(f"❌ Error llamando a Gemini: {e}")
        return {
            "cedula": "NO IDENTIFICADO",
            "nombre_paciente": "NO IDENTIFICADO",
            "concepto": "ERROR IA",
            "restricciones": "NO APLICA",
            "tipo_examen": "NO IDENTIFICADO",
            "fecha_examen": "NO IDENTIFICADO",
            "error": str(e),
        }
