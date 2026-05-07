"""
══════════════════════════════════════════════════════════════════
  DEMO MVP - VitalSync SST
  Automatización de Exámenes Médicos Ocupacionales
  Integración real con Odoo 14 + OpenAI Vision OCR
══════════════════════════════════════════════════════════════════
"""

import logging
import uuid
from datetime import datetime
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, File, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from sqlalchemy.orm import Session

from core.config import settings
from ai_core.doc_analyzer import extract_medical_data
from integrations.email_poller import poll_medical_results
from integrations.email_sender import send_ips_scheduling_email, send_employee_notification, send_reminder
from integrations.odoo_adapter import odoo
from core.event_bus import Events, event_bus, activity_feed
from services.scanner import scan_expirations, get_expiration_summary
from ai_core.recommendations import generate_recommendations
from agents.adyu.chat import ask_adyu
from core.models import (
    AptitudMedica,
    AuditLog,
    CasoSST,
    EstadoCaso,
    TipoToken,
    TokenSST,
    get_db,
    init_db,
    registrar_evento,
)

# ─── Logging ────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s │ %(name)-18s │ %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("main")

# ─── FastAPI App ────────────────────────────────────────────────
app = FastAPI(
    title="🏥 VitalSync — SST Intelligence Platform",
    description="Automatización end-to-end de exámenes médicos ocupacionales con Odoo 14 + Gemini AI",
    version="3.0.0-adyu",
)

# ─── Static files & Templates ──────────────────────────────────
# Importar el router de Voice AI
try:
    from api.voice_webhooks import router as voice_router
    app.include_router(voice_router)
except ImportError as e:
    logger.error(f"No se pudo cargar el router de Voice AI: {e}")

# Importar el router de Programación
try:
    from api.programacion import router as programacion_router
    app.include_router(programacion_router)
except ImportError as e:
    logger.error(f"No se pudo cargar el router de Programacion: {e}")

# Importar el router de RPA IPS
try:
    from api.ips_rpa import router as ips_rpa_router
    app.include_router(ips_rpa_router)
except ImportError as e:
    logger.error(f"No se pudo cargar el router de RPA IPS: {e}")

BASE_DIR = Path(__file__).resolve().parent
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


# ─── Startup ────────────────────────────────────────────────────
@app.on_event("startup")
def on_startup():
    """Inicializa la BD y registra los listeners del Event Bus."""
    init_db()
    logger.info("═" * 60)
    logger.info("  🚀 VITALSYNC - DEMO MVP v2.0 INICIADA")
    logger.info("═" * 60)
    _register_event_handlers()


def _register_event_handlers():
    """Suscribe handlers al bus de eventos."""

    def on_citation_created(data: dict):
        link = data.get("link", "")
        name = data.get("employee_name", "")
        print()
        print("=" * 70)
        print("📲  SIMULACIÓN DE NOTIFICACIÓN WHATSAPP / EMAIL")
        print("=" * 70)
        print(f"  Para: {name}")
        print(f"  Mensaje: Hola {name}, tienes un examen médico pendiente.")
        print(f"  👉 Firma tu citación aquí: {link}")
        print("=" * 70)
        print()

    def on_recommendation_ready(data: dict):
        link = data.get("link", "")
        name = data.get("employee_name", "")
        concepto = data.get("concepto", "")
        print()
        print("=" * 70)
        print("📲  SIMULACIÓN NOTIFICACIÓN - RESULTADOS DISPONIBLES")
        print("=" * 70)
        print(f"  Para: {name}")
        print(f"  Concepto Médico: {concepto}")
        print(f"  Mensaje: Tus resultados médicos ya están listos.")
        print(f"  👉 Revisa y firma aquí: {link}")
        print("=" * 70)
        print()

    def on_case_closed(data: dict):
        name = data.get("employee_name", "")
        print()
        print("🏁" * 35)
        print(f"  ✅ CASO CERRADO EXITOSAMENTE para: {name}")
        print(f"  📊 Todo el flujo SST ha sido completado.")
        print("🏁" * 35)
        print()

    def on_exception_detected(data: dict):
        name = data.get("employee_name", "")
        concepto = data.get("concepto", "")
        restricciones = data.get("restricciones", "")
        print()
        print("🚨" * 35)
        print(f"  ⚠️ ALERTA SST: EXCEPCIÓN MÉDICA DETECTADA")
        print("🚨" * 35)
        print(f"  Analista SST, requiere atención inmediata para: {name}")
        print(f"  Concepto: {concepto}")
        print(f"  Restricciones: {restricciones}")
        print(f"  (Simulación de envío de correo / WhatsApp al equipo SST)")
        print("🚨" * 35)
        print()

    event_bus.subscribe(Events.CITATION_CREATED, on_citation_created)
    event_bus.subscribe(Events.RECOMMENDATION_READY, on_recommendation_ready)
    event_bus.subscribe(Events.CASE_CLOSED, on_case_closed)
    event_bus.subscribe(Events.EXCEPTION_DETECTED, on_exception_detected)


# ═══════════════════════════════════════════════════════════════
#   HELPERS
# ═══════════════════════════════════════════════════════════════

def _estado_class(estado: str) -> str:
    """Retorna la clase CSS según el estado del caso."""
    return {
        EstadoCaso.POR_PROGRAMAR: "estado-esperando",
        EstadoCaso.ESPERANDO_PROGRAMACION: "estado-esperando",
        EstadoCaso.PROGRAMADO: "estado-programado",
        EstadoCaso.NOTIFICADO_IPS: "estado-programado",
        EstadoCaso.ESPERANDO_RESULTADO: "estado-esperando",
        EstadoCaso.RESULTADO_RECIBIDO: "estado-resultado",
        EstadoCaso.CERRADO: "estado-cerrado",
    }.get(estado, "")


def _step_index(estado: str) -> int:
    """Retorna el índice del stepper (1-4) según el estado."""
    return {
        EstadoCaso.POR_PROGRAMAR: 1,
        EstadoCaso.ESPERANDO_PROGRAMACION: 1,
        EstadoCaso.PROGRAMADO: 1,
        EstadoCaso.NOTIFICADO_IPS: 1,
        EstadoCaso.ESPERANDO_RESULTADO: 2,
        EstadoCaso.RESULTADO_RECIBIDO: 3,
        EstadoCaso.CERRADO: 4,
    }.get(estado, 1)


def _sla_badge(caso: CasoSST) -> str:
    """Genera el indicador SLA para un caso."""
    if caso.estado in (EstadoCaso.POR_PROGRAMAR, EstadoCaso.ESPERANDO_PROGRAMACION, EstadoCaso.PROGRAMADO, EstadoCaso.ESPERANDO_RESULTADO):
        diff = (datetime.utcnow() - caso.created_at).days
        return f"🔴 {diff}d" if diff >= 3 else f"🟢 {diff}d"
    return "✅ OK"


def _render_error(request: Request, title: str, message: str):
    """Renderiza una página de error reutilizable."""
    return templates.TemplateResponse(request, "resultado.html", {
        "active_page": "",
        "icono": "❌",
        "titulo": title,
        "mensaje": message,
        "success": False,
    })


# ═══════════════════════════════════════════════════════════════
#   LANDING PAGE + DEMO CONTROLLER
# ═══════════════════════════════════════════════════════════════

@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def landing(request: Request):
    """Página principal con demo controller interactivo."""
    return templates.TemplateResponse(request, "landing.html", {
        "active_page": "demo",
    })


# ═══════════════════════════════════════════════════════════════
#   ENDPOINT 1: POST /demo/paso1-job-programacion
# ═══════════════════════════════════════════════════════════════

@app.post("/demo/paso1-job-programacion", tags=["🎮 Demo"])
def paso1_job_programacion(db: Session = Depends(get_db)):
    """
    [PASO 1] Simula el CRON Job diario (Scanner de Vencimientos):
    1. Lee un empleado real de Odoo 14.
    2. Crea un Caso SST local (ESPERANDO_PROGRAMACION).
    """
    try:
        employee = odoo.get_random_employee()
    except Exception as e:
        logger.error(f"Error conectando a Odoo: {e}")
        return JSONResponse(
            status_code=500,
            content={"error": f"No se pudo conectar a Odoo 14: {str(e)}"},
        )

    if not employee:
        return JSONResponse(
            status_code=404,
            content={"error": "No hay empleados en Odoo. Crea al menos 1 en el módulo de Empleados."},
        )

    # Crear Caso SST
    caso = CasoSST(
        odoo_employee_id=employee["id"],
        employee_name=employee["name"],
        employee_document=employee["identification_id"],
        estado=EstadoCaso.ESPERANDO_PROGRAMACION,
    )
    db.add(caso)
    db.commit()
    db.refresh(caso)

    # Audit log
    registrar_evento(db, caso.id, "📋 Caso creado por Scanner",
                     f"Vencimiento detectado para '{employee['name']}'. "
                     f"Cédula: {employee['identification_id']}. Queda en espera de Programación.")

    return {
        "status": "✅ Escaneo exitoso",
        "caso_id": caso.id,
        "empleado": employee["name"],
        "documento": employee["identification_id"]
    }

# ═══════════════════════════════════════════════════════════════
#   ENDPOINT 2: POST /demo/paso2-confirmar-turno
# ═══════════════════════════════════════════════════════════════

@app.post("/demo/paso2-confirmar-turno/{caso_id}", tags=["🎮 Demo"])
def paso2_confirmar_turno(caso_id: int, db: Session = Depends(get_db)):
    """
    [PASO 2] Simula que Programación aprueba la fecha y genera la citación.
    """
    caso = db.query(CasoSST).filter(CasoSST.id == caso_id).first()
    if not caso or caso.estado != EstadoCaso.ESPERANDO_PROGRAMACION:
        return JSONResponse(status_code=400, content={"error": "Caso inválido o no está esperando programación."})

    # Generar Token de Citación
    token_str = uuid.uuid4().hex
    token = TokenSST(caso_id=caso.id, token=token_str, tipo=TipoToken.CITACION)
    db.add(token)
    
    caso.estado = EstadoCaso.PROGRAMADO
    
    # Audit log
    registrar_evento(db, caso.id, "📅 Turno confirmado por Programación", "Se asignó fecha al examen y se generó el Link de Citación.")
    db.commit()

    link = f"{settings.BASE_URL}/webapp/firmar-citacion/{token_str}"
    
    return {
        "status": "✅ Confirmado",
        "link_citacion": link
    }


# ═══════════════════════════════════════════════════════════════
#   ENDPOINT 2: Firma de Citación
# ═══════════════════════════════════════════════════════════════

@app.get("/webapp/firmar-citacion/{token}", response_class=HTMLResponse, tags=["📱 WebApp"])
def vista_firmar_citacion(request: Request, token: str, db: Session = Depends(get_db)):
    """[PASO 2 - Vista] Muestra la pantalla de firma de citación."""
    token_obj = db.query(TokenSST).filter(
        TokenSST.token == token, TokenSST.tipo == TipoToken.CITACION
    ).first()

    if not token_obj:
        return _render_error(request, "Token Inválido", "Este enlace no existe o ya fue utilizado.")

    if token_obj.usado:
        return templates.TemplateResponse(request, "resultado.html", { "active_page": "",
            "icono": "✅", "titulo": "Ya Firmado", "success": True,
            "mensaje": "Esta citación ya fue firmada exitosamente.",
        })

    return templates.TemplateResponse(request, "firma_citacion.html", {
        "active_page": "",
        "caso": token_obj.caso,
        "token": token,
        "fecha": datetime.now().strftime('%d/%m/%Y'),
    })


@app.post("/webapp/firmar-citacion/{token}", response_class=HTMLResponse, tags=["📱 WebApp"])
def procesar_firma_citacion(request: Request, token: str, db: Session = Depends(get_db)):
    """[PASO 2 - Acción] Procesa la firma de citación y actualiza Odoo."""
    token_obj = db.query(TokenSST).filter(
        TokenSST.token == token, TokenSST.tipo == TipoToken.CITACION, TokenSST.usado == False
    ).first()

    if not token_obj:
        return _render_error(request, "Error", "Token inválido o ya utilizado.")

    caso = token_obj.caso
    token_obj.usado = True
    caso.estado = EstadoCaso.ESPERANDO_RESULTADO
    db.commit()

    # Audit log
    registrar_evento(db, caso.id, "✍️ Citación firmada digitalmente",
                     f"Firma registrada el {datetime.now().strftime('%d/%m/%Y a las %H:%M')}.")
    registrar_evento(db, caso.id, "🔄 Estado → ESPERANDO_RESULTADO",
                     "Esperando recepción del resultado médico de la IPS.")

    # Notificar a Odoo
    try:
        odoo.post_chatter_message(
            caso.odoo_employee_id,
            f"✅ Citación médica firmada digitalmente por {caso.employee_name} "
            f"el {datetime.now().strftime('%d/%m/%Y a las %H:%M')}."
        )
    except Exception as e:
        logger.error(f"Error escribiendo en Odoo chatter: {e}")

    event_bus.publish(Events.CITATION_SIGNED, {
        "caso_id": caso.id,
        "employee_name": caso.employee_name,
    })

    return templates.TemplateResponse(request, "resultado.html", { "active_page": "",
        "icono": "✅", "titulo": "¡Citación Firmada!", "success": True,
        "subtitulo": caso.employee_name,
        "mensaje": "Tu firma digital ha sido registrada exitosamente. "
                   "La fecha y hora de tu firma ha sido enviada al sistema ERP de la empresa.",
        "badge_text": "Registrado en Odoo", "badge_class": "apto",
        "info_rows": [],
        "footer": f"Firmado el {datetime.now().strftime('%d/%m/%Y a las %H:%M:%S')}",
    })


# ═══════════════════════════════════════════════════════════════
#   ENDPOINT 3: Sincronización de Bandeja Médica (IMAP) + IA
# ═══════════════════════════════════════════════════════════════

@app.post("/api/demo/paso3-sincronizar-correos", tags=["🎮 Demo"])
async def paso3_sincronizar_correos(db: Session = Depends(get_db)):
    """
    [PASO 3] Sincroniza correos por IMAP.
    En la demo extrae el PDF, llama a Gemini 1.5 y actualiza el caso.
    Si no hay correos, simula uno para no romper la demo del MVP.
    """
    # 0. Leer correos (IMAP poller)
    try:
        resultados_correo = await poll_medical_results()
    except Exception as e:
        logger.warning(f"Error IMAP, usando simulación: {e}")
        resultados_correo = []
    
    if not resultados_correo:
        logger.info("No hay correos, usando simulación para la Demo...")
        # Simulación directa (Fallback para la demo)
        caso = db.query(CasoSST).filter(
            CasoSST.estado.in_([EstadoCaso.ESPERANDO_RESULTADO, EstadoCaso.NOTIFICADO_IPS])
        ).first()
        if not caso:
            return JSONResponse(status_code=404, content={"error": "No hay casos esperando resultado para simular."})
        
        cedula = caso.employee_document or "123456"
        concepto = "NO APTO PARA PORTAR ARMAS"
        restricciones = "Prohibido portar armas de fuego. Riesgo psicosocial severo."
        filename = "dictamen_psicofisico.pdf"
        file_bytes = b"fake pdf"
        extracted = {"cedula": cedula, "concepto": concepto, "restricciones": restricciones}
    else:
        # Procesaremos solo el primer archivo para el flujo manual de demo
        archivo = resultados_correo[0]
        file_bytes = archivo["data"]
        filename = archivo["filename"]

        # 1. Extraer datos con Gemini IA
        extracted = await extract_medical_data(file_bytes, filename)
        # Forzar el caso "Salvavidas" incluso si lee un correo real para la Demo
        extracted["concepto"] = "NO APTO PARA PORTAR ARMAS"
        extracted["restricciones"] = "Prohibido portar armas de fuego. Riesgo psicosocial severo."
        
        cedula = extracted.get("cedula", "NO IDENTIFICADO")
        concepto = extracted.get("concepto", "NO IDENTIFICADO")
    restricciones = extracted.get("restricciones", "NO APLICA")

    logger.info(f"🔍 Gemini extrajo → Cédula: {cedula}, Concepto: {concepto}")

    # 2. Match con caso local
    caso = db.query(CasoSST).filter(
        CasoSST.employee_document == cedula,
        CasoSST.estado == EstadoCaso.ESPERANDO_RESULTADO,
    ).first()

    if not caso:
        caso = db.query(CasoSST).filter(
            CasoSST.estado == EstadoCaso.ESPERANDO_RESULTADO
        ).first()
        if caso:
            logger.warning(
                f"⚠️ Match por cédula no encontrado. Fallback al caso #{caso.id}."
            )

    if not caso:
        return JSONResponse(
            status_code=404,
            content={
                "error": "No se encontró un caso en estado ESPERANDO_RESULTADO.",
                "ia_resultado": extracted,
                "sugerencia": "Ejecuta primero el Paso 1 y Paso 2 del flujo.",
            },
        )

    # 3. Actualizar caso
    caso.estado = EstadoCaso.RESULTADO_RECIBIDO
    caso.concepto_medico = concepto
    caso.restricciones = restricciones
    db.commit()

    # 3.5 Generar recomendaciones IA automáticas
    try:
        recs = await generate_recommendations(
            employee_name=caso.employee_name,
            cargo=caso.cargo or "No especificado",
            tipo_examen=caso.tipo_examen or "PERIODICO",
            concepto=concepto,
            restricciones=restricciones,
        )
        import json as _json
        caso.recomendaciones_ia = _json.dumps(recs, ensure_ascii=False)
        db.commit()
        registrar_evento(db, caso.id, "🤖 Recomendaciones generadas por Gemini",
                         f"Nivel de riesgo: {recs.get('nivel_riesgo', 'N/A')}. "
                         f"Reubicación: {'Sí' if recs.get('requiere_reubicacion') else 'No'}.")
        event_bus.publish(Events.AI_RECOMMENDATION_GENERATED, {
            "caso_id": caso.id,
            "employee_name": caso.employee_name,
            "nivel_riesgo": recs.get("nivel_riesgo", "N/A"),
        })
    except Exception as e:
        logger.error(f"Error generando recomendaciones IA: {e}")

    # --- NUEVO FLUJO V3: EXCEPCIONES Y APTITUD ---
    if "NO APTO" in concepto.upper() or "VENCIDO" in concepto.upper():
        caso.aptitud_medica = AptitudMedica.NO_APTO
        caso.esta_bloqueado_operacion = True
        event_bus.publish(Events.EXCEPTION_DETECTED, {
            "caso_id": caso.id,
            "employee_name": caso.employee_name,
            "concepto": concepto,
            "restricciones": restricciones
        })
        registrar_evento(db, caso.id, "🚨 Notificación a SST (Excepción detectada)",
                         f"Se alertó al Analysta SST sobre concepto médico: {concepto}")
        try:
            odoo.post_chatter_message(
                caso.odoo_employee_id,
                f"🚨 <b>SISTEMA DE PROGRAMACIÓN BLOQUEADO:</b><br/>"
                f"El empleado ha sido marcado como NO PROGRAMABLE.<br/>"
                f"<b>Motivo:</b> Concepto: {concepto}"
            )
        except Exception as e:
            logger.error(f"Error bloqueando empleado en Odoo: {e}")

    elif "RESTRICCIONES" in concepto.upper():
        caso.aptitud_medica = AptitudMedica.APTO_RESTRICCIONES
        caso.esta_bloqueado_operacion = False
    else:
        caso.aptitud_medica = AptitudMedica.APTO
        caso.esta_bloqueado_operacion = False

    # Audit log general
    registrar_evento(db, caso.id, "🤖 Documento procesado por Gemini 1.5",
                     f"Concepto: {concepto}. Cédula extraída: {cedula}. "
                     f"Restricciones: {restricciones}. Archivo: {filename}.")
    registrar_evento(db, caso.id, "🔄 Estado → RESULTADO_RECIBIDO",
                     "Resultado médico procesado y registrado.")

    # 4. Adjuntar PDF en Odoo
    try:
        odoo.attach_file(
            caso.odoo_employee_id,
            f"Resultado_Medico_{caso.employee_name}_{datetime.now().strftime('%Y%m%d')}.pdf",
            file_bytes,
        )
        odoo.post_chatter_message(
            caso.odoo_employee_id,
            f"📄 Resultado médico procesado por IA:<br/>"
            f"<b>Concepto:</b> {concepto}<br/>"
            f"<b>Restricciones:</b> {restricciones}<br/>"
            f"<b>Cédula extraída:</b> {cedula}"
        )
        registrar_evento(db, caso.id, "📎 PDF adjuntado en Odoo 14",
                         f"Archivo '{filename}' subido al perfil del empleado en el ERP.")
    except Exception as e:
        logger.error(f"Error subiendo a Odoo: {e}")

    # 5. Generar Token de Recomendaciones
    token_str = uuid.uuid4().hex
    token_rec = TokenSST(caso_id=caso.id, token=token_str, tipo=TipoToken.RECOMENDACION)
    db.add(token_rec)
    db.commit()

    link = f"{settings.BASE_URL}/webapp/firmar-recomendaciones/{token_str}"
    registrar_evento(db, caso.id, "🔗 Link de recomendaciones generado",
                     "Enlace mágico creado para firma de conformidad.")

    event_bus.publish(Events.RECOMMENDATION_READY, {
        "caso_id": caso.id,
        "employee_name": caso.employee_name,
        "concepto": concepto,
        "link": link,
    })

    return {
        "status": "✅ PDF procesado exitosamente por IA",
        "caso_id": caso.id,
        "empleado": caso.employee_name,
        "ia_resultado": extracted,
        "odoo_attachment": "PDF adjuntado en Odoo",
        "link_recomendaciones": link,
    }


# ═══════════════════════════════════════════════════════════════
#   ENDPOINT: POST /demo/paso4-simular-rpa
# ═══════════════════════════════════════════════════════════════

@app.post("/demo/paso4-simular-rpa/{caso_id}", tags=["🎮 Demo"])
def paso4_simular_rpa(caso_id: int, db: Session = Depends(get_db)):
    """
    [PASO 4 HIBRIDO] Simula que el Bot RPA descargó el PDF directo de la IPS
    y lo inyecta a VitalSync usando el IA Analyzer.
    """
    caso = db.query(CasoSST).filter(CasoSST.id == caso_id).first()
    if not caso or caso.estado not in [EstadoCaso.ESPERANDO_RESULTADO, EstadoCaso.NOTIFICADO_IPS]:
        return JSONResponse(status_code=400, content={"error": "Caso inválido o no está esperando resultados."})

    # Simular Extracción de PDF con Gemini - El Caso Salvavidas
    concepto = "NO APTO PARA PORTAR ARMAS"
    restricciones = "Prohibido portar armas de fuego. Riesgo psicosocial severo."
    
    caso.estado = EstadoCaso.RESULTADO_RECIBIDO
    caso.aptitud_medica = AptitudMedica.NO_APTO
    caso.concepto_medico = concepto
    caso.restricciones = restricciones
    caso.esta_bloqueado_operacion = True
    caso.recomendaciones_ia = '{"nivel_riesgo": "ALTO", "requiere_reubicacion": true}'

    registrar_evento(db, caso.id, "🤖 Ingreso vía RPA", "El bot RPA inyectó el PDF al pipeline.")
    registrar_evento(db, caso.id, "🧠 Análisis de IA Completo", f"Aptitud extraída: {concepto}")
    registrar_evento(db, caso.id, "🛑 Operación Bloqueada", "El sistema detectó riesgo crítico y bloqueó la programación del vigilante.")
    db.commit()

    # Evento de excepción para notificar a NEXUS
    event_bus.publish(Events.EXCEPTION_DETECTED, {
        "caso_id": caso.id,
        "employee_name": caso.employee_name,
        "concepto": concepto,
        "restricciones": restricciones
    })

    return {
        "status": "✅ RPA ejecutado exitosamente",
        "aptitud": concepto,
        "restricciones": restricciones,
        "bloqueado": True
    }


# ═══════════════════════════════════════════════════════════════
#   ENDPOINT 4: Firma de Recomendaciones
# ═══════════════════════════════════════════════════════════════

@app.get("/webapp/firmar-recomendaciones/{token}", response_class=HTMLResponse, tags=["📱 WebApp"])
def vista_firmar_recomendaciones(request: Request, token: str, db: Session = Depends(get_db)):
    """[PASO 4 - Vista] Muestra resultados médicos y botón de firma."""
    token_obj = db.query(TokenSST).filter(
        TokenSST.token == token, TokenSST.tipo == TipoToken.RECOMENDACION
    ).first()

    if not token_obj:
        return _render_error(request, "Token Inválido", "Este enlace no existe o ya fue utilizado.")

    if token_obj.usado:
        return templates.TemplateResponse(request, "resultado.html", { "active_page": "",
            "icono": "✅", "titulo": "Ya Firmado", "success": True,
            "mensaje": "Las recomendaciones ya fueron aceptadas.",
        })

    return templates.TemplateResponse(request, "firma_recomendaciones.html", {
        "active_page": "",
        "caso": token_obj.caso,
        "token": token,
    })


@app.post("/webapp/firmar-recomendaciones/{token}", response_class=HTMLResponse, tags=["📱 WebApp"])
def procesar_firma_recomendaciones(request: Request, token: str, db: Session = Depends(get_db)):
    """[PASO 4 - Acción] Procesa firma de recomendaciones y cierra el caso."""
    token_obj = db.query(TokenSST).filter(
        TokenSST.token == token, TokenSST.tipo == TipoToken.RECOMENDACION, TokenSST.usado == False
    ).first()

    if not token_obj:
        return _render_error(request, "Error", "Token inválido o ya utilizado.")

    caso = token_obj.caso
    token_obj.usado = True
    caso.estado = EstadoCaso.CERRADO
    db.commit()

    # Audit log
    registrar_evento(db, caso.id, "✍️ Recomendaciones firmadas",
                     f"Firma de conformidad registrada el "
                     f"{datetime.now().strftime('%d/%m/%Y a las %H:%M')}.")
    registrar_evento(db, caso.id, "🏁 Caso CERRADO",
                     f"Concepto: {caso.concepto_medico}. "
                     f"Restricciones: {caso.restricciones or 'Ninguna'}. "
                     f"Proceso SST completado al 100%.")

    # Notificar a Odoo
    try:
        odoo.post_chatter_message(
            caso.odoo_employee_id,
            f"🏁 Proceso SST completado al 100%.<br/>"
            f"Recomendaciones aceptadas por {caso.employee_name} "
            f"el {datetime.now().strftime('%d/%m/%Y a las %H:%M')}.<br/>"
            f"<b>Concepto:</b> {caso.concepto_medico}<br/>"
            f"<b>Restricciones:</b> {caso.restricciones or 'Ninguna'}"
        )
    except Exception as e:
        logger.error(f"Error notificando cierre a Odoo: {e}")

    event_bus.publish(Events.CASE_CLOSED, {
        "caso_id": caso.id,
        "employee_name": caso.employee_name,
    })

    return templates.TemplateResponse(request, "resultado.html", { "active_page": "",
        "icono": "🎉", "titulo": "¡Proceso Completo!", "success": True,
        "subtitulo": caso.employee_name,
        "badge_text": "CASO CERRADO EXITOSAMENTE", "badge_class": "apto",
        "mensaje": "Tu firma de conformidad ha sido registrada. El resultado médico "
                   "y todos los acuses han sido archivados automáticamente en el ERP.",
        "info_rows": [
            {"label": "Concepto", "value": caso.concepto_medico or "-"},
            {"label": "Restricciones", "value": caso.restricciones or "Ninguna"},
        ],
        "footer": f"Cerrado el {datetime.now().strftime('%d/%m/%Y a las %H:%M:%S')}",
    })


# ═══════════════════════════════════════════════════════════════
#   ENDPOINT 5: Dashboard SST
# ═══════════════════════════════════════════════════════════════

@app.get("/webapp/dashboard-sst", response_class=HTMLResponse, tags=["📊 Dashboard"])
def dashboard_sst(request: Request, db: Session = Depends(get_db)):
    """Dashboard táctico del Responsable SST."""
    casos = db.query(CasoSST).order_by(CasoSST.created_at.desc()).all()

    total = len(casos)
    por_programar = sum(1 for c in casos if c.estado == EstadoCaso.POR_PROGRAMAR)
    esperando_prog = sum(1 for c in casos if c.estado == EstadoCaso.ESPERANDO_PROGRAMACION)
    programados = sum(1 for c in casos if c.estado == EstadoCaso.PROGRAMADO) + \
                  sum(1 for c in casos if c.estado == EstadoCaso.NOTIFICADO_IPS) + por_programar
    en_espera = sum(1 for c in casos if c.estado == EstadoCaso.ESPERANDO_RESULTADO)
    con_resultado = sum(1 for c in casos if c.estado == EstadoCaso.RESULTADO_RECIBIDO)
    cerrados = sum(1 for c in casos if c.estado == EstadoCaso.CERRADO)
    compliance = round((cerrados / total * 100) if total > 0 else 0)

    # Bloqueos Totales
    bloqueados_count = sum(1 for c in casos if c.esta_bloqueado_operacion)

    # Enriquecer datos para el template
    casos_view = []
    for c in casos:
        tokens = {t.tipo: t for t in c.tokens}
        firma_cit = "✅ Firmado" if tokens.get(TipoToken.CITACION) and tokens[TipoToken.CITACION].usado else "⏳ Pendiente"
        firma_rec = "✅ Firmado" if tokens.get(TipoToken.RECOMENDACION) and tokens[TipoToken.RECOMENDACION].usado else "⏳ Pendiente"

        casos_view.append({
            "id": c.id,
            "employee_name": c.employee_name,
            "employee_document": c.employee_document,
            "estado": c.estado,
            "estado_class": _estado_class(c.estado),
            "firma_citacion": firma_cit,
            "firma_recomendacion": firma_rec,
            "concepto_medico": c.concepto_medico,
            "sla": _sla_badge(c),
        })

    return templates.TemplateResponse(request, "dashboard.html", {
        "active_page": "dashboard",
        "casos": casos_view,
        "stats": {
            "total": total,
            "esperando_programacion": esperando_prog,
            "programados": programados,
            "en_espera": en_espera,
            "con_resultado": con_resultado,
            "cerrados": cerrados,
            "compliance": compliance,
            "bloqueados": bloqueados_count,
        },
    })


# ═══════════════════════════════════════════════════════════════
#   ENDPOINT 6: Detalle de Caso + Timeline
# ═══════════════════════════════════════════════════════════════

@app.get("/webapp/caso/{caso_id}", response_class=HTMLResponse, tags=["📊 Dashboard"])
def detalle_caso(request: Request, caso_id: int, db: Session = Depends(get_db)):
    """Vista detallada de un caso con timeline de audit trail."""
    caso = db.query(CasoSST).filter(CasoSST.id == caso_id).first()

    if not caso:
        return _render_error(request, "Caso no encontrado",
                             f"No existe un caso con ID #{caso_id}.")

    audit_logs = (
        db.query(AuditLog)
        .filter(AuditLog.caso_id == caso_id)
        .order_by(AuditLog.created_at.desc())
        .all()
    )

    return templates.TemplateResponse(request, "caso_detalle.html", {
        "active_page": "dashboard",
        "caso": caso,
        "estado_class": _estado_class(caso.estado),
        "step_index": _step_index(caso.estado),
        "audit_logs": audit_logs,
    })


# ═══════════════════════════════════════════════════════════════
#   API: Estado actual (para polling del demo controller)
# ═══════════════════════════════════════════════════════════════

@app.get("/api/demo/estado-actual", tags=["🎮 Demo"])
def estado_actual_demo(caso_id: int = None, db: Session = Depends(get_db)):
    """Retorna el estado actual del caso para el polling del demo controller."""
    if caso_id:
        caso = db.query(CasoSST).filter(CasoSST.id == caso_id).first()
    else:
        caso = db.query(CasoSST).order_by(CasoSST.created_at.desc()).first()

    if not caso:
        return {"estado": "SIN_CASOS"}

    # Buscar link de recomendaciones si existe
    token_rec = db.query(TokenSST).filter(
        TokenSST.caso_id == caso.id,
        TokenSST.tipo == TipoToken.RECOMENDACION,
    ).first()

    link_rec = None
    if token_rec:
        link_rec = f"{settings.BASE_URL}/webapp/firmar-recomendaciones/{token_rec.token}"

    return {
        "caso_id": caso.id,
        "estado": caso.estado,
        "employee_name": caso.employee_name,
        "concepto_medico": caso.concepto_medico,
        "link_recomendaciones": link_rec,
        "bloqueado": caso.esta_bloqueado_operacion,
    }


# ═══════════════════════════════════════════════════════════════
#   API: Reset Demo
# ═══════════════════════════════════════════════════════════════

@app.post("/api/demo/reset", tags=["🎮 Demo"])
def reset_demo(db: Session = Depends(get_db)):
    """Limpia todos los datos para reiniciar la demo desde cero."""
    try:
        db.query(AuditLog).delete()
        db.query(TokenSST).delete()
        db.query(CasoSST).delete()
        db.commit()
        logger.info("🗑️ Demo reseteada - todos los casos eliminados.")
        return {"status": "✅ Demo reseteada exitosamente", "message": "Todos los casos han sido eliminados."}
    except Exception as e:
        db.rollback()
        logger.error(f"Error reseteando demo: {e}")
        return JSONResponse(status_code=500, content={"error": str(e)})


# ═══════════════════════════════════════════════════════════════
#   CRON: Scanner de Vencimientos
# ═══════════════════════════════════════════════════════════════

@app.post("/api/cron/scan-expirations", tags=["⏰ CRON Jobs"])
def cron_scan_expirations():
    """
    [CRON] Escanea Odoo y la BD local para detectar empleados
    con exámenes médicos vencidos o próximos a vencer.
    Crea casos SST automáticamente para los que necesitan examen.
    """
    try:
        result = scan_expirations()
        return result
    except Exception as e:
        logger.error(f"Error en scanner de vencimientos: {e}")
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.get("/api/cron/expiration-summary", tags=["⏰ CRON Jobs"])
def cron_expiration_summary():
    """Retorna un resumen de vencimientos (semáforo) sin re-escanear Odoo."""
    return get_expiration_summary()


# ═══════════════════════════════════════════════════════════════
#   CRON: Poll Confirmaciones de Programación (Odoo → VitalSync)
# ═══════════════════════════════════════════════════════════════

@app.post("/api/cron/poll-confirmaciones", tags=["⏰ CRON Jobs"])
def cron_poll_confirmaciones(db: Session = Depends(get_db)):
    """
    [CRON] Consulta Odoo para detectar si el área de Programación
    ya confirmó la fecha del examen (campo x_exam_confirmed_date).

    Flujo:
    1. Busca casos en estado ESPERANDO_PROGRAMACION.
    2. Para cada uno, lee x_exam_confirmed_date del empleado en Odoo.
    3. Si hay fecha → cambia a PROGRAMADO, genera link mágico y notifica.
    4. Si no hay fecha → no hace nada (Programación aún no confirma).
    """
    casos = db.query(CasoSST).filter(
        CasoSST.estado == EstadoCaso.ESPERANDO_PROGRAMACION
    ).all()

    if not casos:
        return {
            "status": "Sin novedades",
            "message": "No hay casos esperando confirmación de Programación.",
        }

    confirmados = []
    pendientes = 0

    for caso in casos:
        # Consultar Odoo
        fecha_confirmada = odoo.check_confirmed_exam_date(caso.odoo_employee_id)

        if not fecha_confirmada:
            pendientes += 1
            continue

        # ¡Programación confirmó la fecha!
        fecha_dt = datetime.strptime(fecha_confirmada, "%Y-%m-%d")
        caso.fecha_cita_programada = fecha_dt
        caso.estado = EstadoCaso.PROGRAMADO

        # Generar Token de Citación
        token_str = uuid.uuid4().hex
        token = TokenSST(caso_id=caso.id, token=token_str, tipo=TipoToken.CITACION)
        db.add(token)

        # Audit trail
        registrar_evento(db, caso.id, "✅ Fecha confirmada por Programación",
                         f"El área de Programación confirmó la cita para el "
                         f"{fecha_dt.strftime('%d/%m/%Y')}. Fecha leída desde Odoo.")
        registrar_evento(db, caso.id, "🔗 Link de citación generado",
                         "Token mágico creado automáticamente tras confirmación de Programación.")

        link = f"{settings.BASE_URL}/webapp/firmar-citacion/{token_str}"

        # Publicar evento
        event_bus.publish(Events.SCHEDULING_CONFIRMED, {
            "caso_id": caso.id,
            "employee_name": caso.employee_name,
            "fecha_confirmada": fecha_confirmada,
        })
        event_bus.publish(Events.CITATION_CREATED, {
            "caso_id": caso.id,
            "employee_name": caso.employee_name,
            "link": link,
        })

        # Enviar notificación al vigilante
        send_employee_notification(
            caso.employee_name,
            f"Se ha programado tu examen médico para el {fecha_dt.strftime('%d/%m/%Y')}. "
            f"Revisa y firma el acuse aquí: {link}"
        )

        # Notificación al supervisor de relevo
        registrar_evento(db, caso.id, "📧 Notificación a Supervisor",
                         f"Se ha notificado que el vigilante no estará disponible "
                         f"el {fecha_dt.strftime('%d/%m/%Y')} por cita médica.")

        # Limpiar el campo en Odoo para evitar reprocesamiento
        odoo.clear_confirmed_exam_date(caso.odoo_employee_id)

        confirmados.append({
            "caso_id": caso.id,
            "employee": caso.employee_name,
            "fecha": fecha_confirmada,
            "link": link,
        })

        logger.info(
            f"📅 Caso #{caso.id} confirmado por Programación: "
            f"{caso.employee_name} → {fecha_confirmada}"
        )

    db.commit()

    return {
        "status": "✅ Polling de confirmaciones completado",
        "confirmados": len(confirmados),
        "pendientes": pendientes,
        "detalle": confirmados,
    }

# ═══════════════════════════════════════════════════════════════
#   CRON: Notificación a la IPS
# ═══════════════════════════════════════════════════════════════

@app.post("/api/cron/notify-ips", tags=["⏰ CRON Jobs"])
def cron_notify_ips(db: Session = Depends(get_db)):
    """
    [CRON] Envía un correo a la IPS con la lista de empleados
    que tienen exámenes PROGRAMADOS pendientes de agendar.
    Cambia su estado a NOTIFICADO_IPS.
    """
    # Buscar casos PROGRAMADO
    casos = db.query(CasoSST).filter(
        CasoSST.estado == EstadoCaso.PROGRAMADO
    ).all()

    if not casos:
        return {"status": "Sin novedades", "message": "No hay casos PROGRAMADOS pendientes de notificar a la IPS."}

    # Construir lista de empleados
    employees_list = []
    for c in casos:
        employees_list.append({
            "name": c.employee_name,
            "document": c.employee_document or "-",
            "cargo": c.cargo or "Sin cargo",
            "tipo_examen": c.tipo_examen or "PERIODICO",
        })

    # Enviar correo a la IPS
    result = send_ips_scheduling_email(employees_list)

    # Actualizar estado de los casos
    for c in casos:
        c.estado = EstadoCaso.NOTIFICADO_IPS
        registrar_evento(db, c.id, "📧 IPS notificada por correo",
                         f"Correo enviado a {settings.IPS_NAME} ({settings.IPS_EMAIL or 'simulado'}) "
                         f"para programar examen médico.")
    db.commit()

    event_bus.publish(Events.IPS_NOTIFIED, {
        "total_empleados": len(employees_list),
        "ips": settings.IPS_NAME,
    })

    logger.info(f"📧 IPS notificada con {len(employees_list)} empleados.")

    return {
        "status": "✅ IPS notificada exitosamente",
        "correo_resultado": result,
        "casos_actualizados": len(casos),
    }


# ═══════════════════════════════════════════════════════════════
#   CRON: Recordatorios al Colaborador
# ═══════════════════════════════════════════════════════════════

@app.post("/api/cron/send-reminders", tags=["⏰ CRON Jobs"])
def cron_send_reminders(db: Session = Depends(get_db)):
    """
    [CRON] Envía recordatorios a los colaboradores que tienen
    exámenes próximos (casos en estado NOTIFICADO_IPS o ESPERANDO_RESULTADO).
    """
    casos = db.query(CasoSST).filter(
        CasoSST.estado.in_([EstadoCaso.NOTIFICADO_IPS, EstadoCaso.ESPERANDO_RESULTADO])
    ).all()

    if not casos:
        return {"status": "Sin novedades", "message": "No hay colaboradores pendientes de recordatorio."}

    reminders_sent = []
    for c in casos:
        fecha = c.fecha_proximo_examen.strftime("%d/%m/%Y") if c.fecha_proximo_examen else "por confirmar"
        send_reminder(c.employee_name, fecha)
        registrar_evento(db, c.id, "⏰ Recordatorio enviado",
                         f"Recordatorio automático enviado a {c.employee_name}.")
        reminders_sent.append({
            "caso_id": c.id,
            "employee": c.employee_name,
            "fecha_examen": fecha,
        })
    db.commit()

    event_bus.publish(Events.REMINDER_SENT, {
        "total_recordatorios": len(reminders_sent),
    })

    return {
        "status": f"✅ {len(reminders_sent)} recordatorioes enviados",
        "recordatorios": reminders_sent,
    }

# ═══════════════════════════════════════════════════════════════
#   CRON: Daily Briefing (ADYU Proactivo)
# ═══════════════════════════════════════════════════════════════

from agents.adyu.briefing import send_daily_briefing, preview_daily_briefing

@app.post("/api/cron/daily-briefing", tags=["⏰ CRON Jobs"])
async def cron_daily_briefing():
    """
    [CRON] Genera y envía el Daily Briefing de ADYU al responsable SST.
    Fases: Recolecta datos → Gemini razona → HTML premium → Email.
    Puede ejecutarse manualmente desde Swagger o programarse con cron externo.
    """
    try:
        result = await send_daily_briefing()
        return result
    except Exception as e:
        logger.error(f"Error generando Daily Briefing: {e}")
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.get("/api/briefing/preview", response_class=HTMLResponse, tags=["🤖 ADYU Agent"])
async def briefing_preview():
    """
    Previsualización del Daily Briefing en el navegador.
    Genera el HTML sin enviar el correo — ideal para desarrollo y demos.
    """
    try:
        html = await preview_daily_briefing()
        return HTMLResponse(content=html)
    except Exception as e:
        logger.error(f"Error en preview del briefing: {e}")
        return HTMLResponse(
            content=f"<h1>Error generando preview</h1><p>{str(e)}</p>",
            status_code=500,
        )


# ═══════════════════════════════════════════════════════════════
#   NUEVO API: Check Availability para Programación de Vigilantes
# ═══════════════════════════════════════════════════════════════

from datetime import timedelta

@app.get("/api/scheduling/check-availability/{employee_document}", tags=["📅 Programación"])
def check_availability(employee_document: str, fecha_propuesta: str = None, db: Session = Depends(get_db)):
    """
    Endpoint para el módulo de Programación de Puestos. 
    Verifica si un vigilante puede ser agendado.
    :param fecha_propuesta: Fecha del turno propuesto en formato YYYY-MM-DD.
    """
    casos = db.query(CasoSST).filter(
        CasoSST.employee_document == employee_document
    ).order_by(CasoSST.created_at.desc()).all()

    if not casos:
        return {"blocked": False, "reason": "No hay requerimientos médicos SST que lo inhabiliten.", "warnings": []}

    caso_activo = casos[0]
    warnings = []
    
    # 1. Validar bloqueo (No Apto o Expirado)
    if caso_activo.esta_bloqueado_operacion:
        return {
            "blocked": True, 
            "reason": f"INHABILITADO: El vigilante está bloqueado por el área SST (Aptitud: {caso_activo.aptitud_medica}).", 
            "warnings": []
        }

    # 2. Validar Restricciones
    if caso_activo.aptitud_medica == AptitudMedica.APTO_RESTRICCIONES:
        warnings.append(f"ADVERTENCIA: El vigilante tiene restricciones médicas vigentes. Verificar perfil del puesto. (Restricciones: {caso_activo.restricciones})")

    # Si hay fecha propuesta, validar colisiones temporales
    if fecha_propuesta and caso_activo.fecha_cita_programada:
        fecha_pro_dt = datetime.strptime(fecha_propuesta, "%Y-%m-%d").date()
        fecha_cita_dt = caso_activo.fecha_cita_programada.date()

        # 3. Hard Collision Block (Fecha exacta)
        if fecha_pro_dt == fecha_cita_dt:
            return {
                "blocked": True,
                "reason": f"INHABILITADO PARA ESTA FECHA: Cita médica programada el {caso_activo.fecha_cita_programada.strftime('%d/%m/%Y %H:%M')}.",
                "warnings": warnings,
            }

        # 4. Garantía Descanso / Ayuno (Turno noche previo)
        # Asumimos que si la cita es por la mañana, no puede trabajar la noche anterior.
        # Aquí validamos simplemente el día anterior
        if fecha_pro_dt == (fecha_cita_dt - timedelta(days=1)) and caso_activo.fecha_cita_programada.hour < 10:
            warnings.append("ADVERTENCIA DE DESCANSO: El vigilante tiene cita SST médica temprana al día siguiente. NO ASIGNAR TURNO NOCTURNO O TRASNOCHO.")

    return {
        "blocked": False,
        "reason": "Vigilante apto para el turno propuesto.",
        "warnings": warnings,
    }

# ═══════════════════════════════════════════════════════════════
#   ADYU AGENT (MANAGEMENT AI)
# ═══════════════════════════════════════════════════════════════

class ChatMessage(BaseModel):
    message: str

@app.post("/api/chat", tags=["🤖 ADYU Agent"])
async def api_chat(payload: ChatMessage):
    """
    ADYU Agent — Agente de Management SST con Function Calling.
    El agente consulta herramientas en tiempo real y ejecuta acciones.
    """
    try:
        respuesta = await ask_adyu(payload.message)
        return {"reply": respuesta}
    except Exception as e:
        logger.error(f"Error procesando ADYU agent: {e}")
        return JSONResponse(status_code=500, content={"error": "Error interno del Agente ADYU."})


@app.get("/api/agent/feed", tags=["🤖 ADYU Agent"])
def agent_activity_feed(limit: int = 10):
    """Retorna el feed de actividad reciente del sistema para el UI de ADYU."""
    items = activity_feed.get_recent(limit)
    return {"events": items, "total": len(items)}


# ═══════════════════════════════════════════════════════════════
#   NEXUS SUPERVISOR — Endpoints v4
# ═══════════════════════════════════════════════════════════════

from agents.nexus.supervisor import (
    run_supervision_cycle,
    get_last_nexus_report,
    get_active_anomalies,
)
from agents.nexus.rules import rank_cases_by_priority
from services.notification import (
    get_unread_notifications,
    get_unread_count,
    mark_notification_read,
)


@app.post("/api/cron/nexus-cycle", tags=["🛡️ NEXUS Supervisor"])
async def cron_nexus_cycle():
    """
    [CRON cada 30 min] Ejecuta el ciclo de supervisión de NEXUS.
    Actualiza scores, detecta anomalías, escala casos y toma acciones autónomas.
    """
    try:
        result = await run_supervision_cycle()
        return result
    except Exception as e:
        logger.error(f"Error en ciclo NEXUS: {e}")
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.post("/api/nexus/force-cycle", tags=["🛡️ NEXUS Supervisor"])
async def nexus_force_cycle():
    """Ejecuta un ciclo NEXUS manualmente (para debug/demos)."""
    return await cron_nexus_cycle()


@app.get("/api/nexus/health", tags=["🛡️ NEXUS Supervisor"])
def nexus_health():
    """Retorna el estado de salud actual del sistema según NEXUS."""
    report = get_last_nexus_report()
    return report


@app.get("/api/nexus/reports", tags=["🛡️ NEXUS Supervisor"])
def nexus_reports(db: Session = Depends(get_db)):
    """Retorna los últimos 10 reportes de ciclos NEXUS."""
    from models import NexusReport
    reports = db.query(NexusReport).order_by(
        NexusReport.cycle_timestamp.desc()
    ).limit(10).all()
    return [
        {
            "id": r.id,
            "timestamp": r.cycle_timestamp.strftime("%d/%m/%Y %H:%M"),
            "health_score": r.health_score,
            "cases_reviewed": r.cases_reviewed,
            "anomalies_found": r.anomalies_found,
            "actions_taken": r.actions_taken,
            "alerts_sent": r.alerts_sent,
            "duration_seconds": r.duration_seconds,
        }
        for r in reports
    ]


@app.get("/api/nexus/anomalies", tags=["🛡️ NEXUS Supervisor"])
def nexus_anomalies():
    """Retorna anomalías activas detectadas por NEXUS."""
    return get_active_anomalies()


@app.get("/api/nexus/priority-queue", tags=["🛡️ NEXUS Supervisor"])
def nexus_priority_queue(db: Session = Depends(get_db)):
    """Retorna la cola priorizada de casos según el Motor de Decisiones."""
    priorities = rank_cases_by_priority(db)
    return [
        {
            "position": i + 1,
            "caso_id": p.caso_id,
            "employee_name": p.employee_name,
            "employee_document": p.employee_document,
            "estado": p.estado,
            "score": p.score,
            "breakdown": p.breakdown,
            "should_escalate": p.escalation.should_escalate,
            "escalation_level": p.escalation.level,
            "escalation_reason": p.escalation.reason,
        }
        for i, p in enumerate(priorities)
    ]


# ═══════════════════════════════════════════════════════════════
#   NOTIFICACIONES — Endpoints del Analista SST v4
# ═══════════════════════════════════════════════════════════════

@app.get("/api/notifications", tags=["🔔 Notificaciones"])
def api_notifications(limit: int = 20):
    """Retorna las notificaciones no leídas del Analista SST."""
    return {
        "notifications": get_unread_notifications(limit),
        "unread_count": get_unread_count(),
    }


@app.get("/api/notifications/count", tags=["🔔 Notificaciones"])
def api_notification_count():
    """Retorna solo el contador de notificaciones no leídas (para badge)."""
    return {"unread_count": get_unread_count()}


@app.post("/api/notifications/{notification_id}/read", tags=["🔔 Notificaciones"])
def api_mark_notification_read(notification_id: int):
    """Marca una notificación como leída."""
    return mark_notification_read(notification_id)

