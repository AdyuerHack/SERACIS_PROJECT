"""
Endpoints de integración para el RPA de extracción en plataformas IPS.
Permite inyectar PDFs descargados directamente al pipeline de IA.
"""

import logging
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from sqlalchemy.orm import Session

from core.models import get_db, CasoSST, EstadoCaso, registrar_evento
from ai_core.doc_analyzer import DocumentAnalyzer

logger = logging.getLogger("api_ips_rpa")
router = APIRouter()

@router.post("/api/rpa/ips/upload-resultado", tags=["🤖 RPA IPS"])
async def rpa_upload_resultado(
    employee_document: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    """
    El Bot RPA llama a este endpoint cuando descarga un resultado médico
    de la plataforma de la IPS. El archivo se inyecta al pipeline de IA 
    para extraer restricciones e integrarse a VitalSync.
    """
    # 1. Buscar caso activo por documento de empleado
    caso = (
        db.query(CasoSST)
        .filter(
            CasoSST.employee_document == employee_document,
            CasoSST.estado.in_([
                EstadoCaso.PROGRAMADO, 
                EstadoCaso.NOTIFICADO_IPS, 
                EstadoCaso.ESPERANDO_RESULTADO
            ])
        )
        .first()
    )

    if not caso:
        logger.warning(f"RPA subió examen para documento {employee_document} pero no hay caso activo.")
        # Se podría crear un caso nuevo o guardarlo en una bandeja de "Huérfanos",
        # pero por ahora devolvemos error
        raise HTTPException(
            status_code=404, 
            detail="No se encontró un caso SST activo esperando resultados para este documento."
        )

    # 2. Registrar evento de recepción vía RPA
    registrar_evento(
        db, caso.id,
        "📥 PDF de resultado médico recibido vía RPA",
        f"Archivo: {file.filename} descargado automáticamente de la plataforma IPS."
    )
    
    caso.estado = EstadoCaso.RESULTADO_RECIBIDO
    db.commit()

    # 3. Leer archivo y mandar a IA
    pdf_bytes = await file.read()
    
    # Procesar con la capa de abstracción IA
    try:
        analyzer = DocumentAnalyzer()
        resultado_ai = analyzer.analyze_medical_pdf(pdf_bytes, file.filename)
        
        # 4. Actualizar el caso con los hallazgos
        caso.aptitud_medica = resultado_ai.get("aptitud", "PENDIENTE")
        caso.restricciones = resultado_ai.get("restricciones", "")
        caso.recomendaciones_ia = resultado_ai.get("recomendaciones_laborales", "")
        
        registrar_evento(
            db, caso.id,
            "🧠 Análisis Médico con IA completado",
            f"Aptitud: {caso.aptitud_medica}. Restricciones extraídas: {bool(caso.restricciones)}"
        )
        db.commit()
        
        return {
            "status": "success",
            "message": "Archivo analizado e inyectado exitosamente.",
            "caso_id": caso.id,
            "aptitud": caso.aptitud_medica
        }

    except Exception as e:
        logger.error(f"Error procesando PDF de RPA: {e}")
        registrar_evento(
            db, caso.id,
            "❌ Error en análisis de IA",
            f"El documento subido por el RPA no pudo ser procesado: {str(e)}"
        )
        db.commit()
        raise HTTPException(status_code=500, detail=str(e))
