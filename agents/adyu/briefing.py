"""
══════════════════════════════════════════════════════════════════
  ADYU Daily Briefing — VitalSync SST
  Genera y envía un resumen ejecutivo diario al responsable SST.
  Fases: Data Collection → AI Reasoning (Gemini) → HTML Build → Email
══════════════════════════════════════════════════════════════════
"""

import json
import logging
from datetime import datetime, timedelta

from core.config import settings
from ai_core.llm_provider import get_llm_provider
from integrations.email_sender import send_briefing_email
from core.event_bus import event_bus, Events, activity_feed
from core.models import (
    AptitudMedica,
    AuditLog,
    CasoSST,
    EstadoCaso,
    TipoToken,
    TokenSST,
    get_db,
    registrar_evento,
)

logger = logging.getLogger("daily_briefing")


# ═══════════════════════════════════════════════════════════════
#   FASE 1: Recolección de Datos
# ═══════════════════════════════════════════════════════════════

def collect_briefing_data() -> dict:
    """
    Recolecta todos los datos necesarios para el briefing.
    Solo datos reales del sistema — Gemini NO inventa nada.
    """
    gen = get_db()
    db = next(gen)

    try:
        casos = db.query(CasoSST).all()
        total = len(casos)

        if total == 0:
            return {
                "total_casos": 0,
                "hay_datos": False,
                "fecha": datetime.now().strftime("%A %d de %B, %Y"),
                "hora": datetime.now().strftime("%H:%M"),
            }

        # ─── Estadísticas generales ────────────────────────
        por_programar = sum(1 for c in casos if c.estado == EstadoCaso.POR_PROGRAMAR)
        esperando_prog = sum(1 for c in casos if c.estado == EstadoCaso.ESPERANDO_PROGRAMACION)
        programados = sum(1 for c in casos if c.estado == EstadoCaso.PROGRAMADO)
        notificados_ips = sum(1 for c in casos if c.estado == EstadoCaso.NOTIFICADO_IPS)
        en_espera = sum(1 for c in casos if c.estado == EstadoCaso.ESPERANDO_RESULTADO)
        con_resultado = sum(1 for c in casos if c.estado == EstadoCaso.RESULTADO_RECIBIDO)
        cerrados = sum(1 for c in casos if c.estado == EstadoCaso.CERRADO)
        compliance = round((cerrados / total * 100) if total > 0 else 0)

        # ─── SLA Breaches (≥3 días sin avanzar) ───────────
        sla_breaches = []
        for c in casos:
            if c.estado not in (EstadoCaso.CERRADO,):
                days = (datetime.utcnow() - c.created_at).days
                if days >= 3:
                    sla_breaches.append({
                        "caso_id": c.id,
                        "employee_name": c.employee_name,
                        "estado": c.estado,
                        "dias": days,
                        "urgencia": "CRITICO" if days >= 7 else "ALTO",
                    })

        # ─── Excepciones médicas activas ──────────────────
        excepciones = []
        for c in casos:
            if c.aptitud_medica == AptitudMedica.NO_APTO:
                excepciones.append({
                    "caso_id": c.id,
                    "employee_name": c.employee_name,
                    "concepto": c.concepto_medico,
                    "restricciones": c.restricciones,
                    "tipo": "NO_APTO",
                })
            elif c.aptitud_medica == AptitudMedica.APTO_RESTRICCIONES:
                excepciones.append({
                    "caso_id": c.id,
                    "employee_name": c.employee_name,
                    "concepto": c.concepto_medico,
                    "restricciones": c.restricciones,
                    "tipo": "APTO_CON_RESTRICCIONES",
                })

        # ─── Firmas pendientes ────────────────────────────
        firmas_citacion_pendientes = []
        firmas_recomendacion_pendientes = []

        for c in casos:
            tokens = {t.tipo: t for t in c.tokens}

            if c.estado == EstadoCaso.PROGRAMADO:
                cit_token = tokens.get(TipoToken.CITACION)
                if cit_token and not cit_token.usado:
                    days = (datetime.utcnow() - c.created_at).days
                    firmas_citacion_pendientes.append({
                        "caso_id": c.id,
                        "employee_name": c.employee_name,
                        "dias_esperando": days,
                    })

            elif c.estado == EstadoCaso.RESULTADO_RECIBIDO:
                rec_token = tokens.get(TipoToken.RECOMENDACION)
                if rec_token and not rec_token.usado:
                    firmas_recomendacion_pendientes.append({
                        "caso_id": c.id,
                        "employee_name": c.employee_name,
                        "concepto": c.concepto_medico,
                    })

        # ─── Casos esperando programación ─────────────────
        esperando_confirmacion = []
        for c in casos:
            if c.estado == EstadoCaso.ESPERANDO_PROGRAMACION:
                days = (datetime.utcnow() - c.created_at).days
                esperando_confirmacion.append({
                    "caso_id": c.id,
                    "employee_name": c.employee_name,
                    "dias_esperando": days,
                })

        # ─── Actividad reciente (últimas 24h) ────────────
        hace_24h = datetime.utcnow() - timedelta(hours=24)
        logs_recientes = (
            db.query(AuditLog)
            .filter(AuditLog.created_at >= hace_24h)
            .order_by(AuditLog.created_at.desc())
            .limit(10)
            .all()
        )
        actividad_reciente = [
            {
                "accion": log.accion,
                "detalle": log.detalle,
                "caso_id": log.caso_id,
                "fecha": log.created_at.strftime("%H:%M"),
            }
            for log in logs_recientes
        ]

        # ─── Bloqueados operacionalmente ──────────────────
        bloqueados = sum(1 for c in casos if c.esta_bloqueado_operacion)

        return {
            "hay_datos": True,
            "fecha": datetime.now().strftime("%A %d de %B, %Y"),
            "hora": datetime.now().strftime("%H:%M"),
            "total_casos": total,
            "compliance_pct": compliance,
            "stats": {
                "por_programar": por_programar,
                "esperando_programacion": esperando_prog,
                "programados": programados,
                "notificados_ips": notificados_ips,
                "en_espera": en_espera,
                "con_resultado": con_resultado,
                "cerrados": cerrados,
                "bloqueados": bloqueados,
            },
            "sla_breaches": sla_breaches,
            "excepciones_medicas": excepciones,
            "firmas_citacion_pendientes": firmas_citacion_pendientes,
            "firmas_recomendacion_pendientes": firmas_recomendacion_pendientes,
            "esperando_confirmacion_programacion": esperando_confirmacion,
            "actividad_reciente_24h": actividad_reciente,
        }

    finally:
        db.close()


# ═══════════════════════════════════════════════════════════════
#   FASE 2: Razonamiento IA (Gemini)
# ═══════════════════════════════════════════════════════════════

BRIEFING_PROMPT = """Eres ADYU, el agente inteligente de VitalSync SST para la empresa Seracis (seguridad privada).

Estás redactando el **Daily Briefing** matutino para el Responsable SST. Tu objetivo es darle un análisis claro, priorizado y accionable del estado del sistema.

DATOS DEL SISTEMA (reales, no inventar):
{data_json}

REGLAS DE REDACCIÓN:
1. Usa español natural, profesional pero accesible.
2. NO repitas los datos crudos tal cual — interprétalos y dales contexto.
3. Estructura tu análisis en estas secciones (omite las que no apliquen):
   - 🔴 **Prioridad Inmediata** — SLA vencidos, NO APTOS, bloqueos. Lo que necesita atención AHORA.
   - ⚠️ **Seguimiento Requerido** — Firmas pendientes, casos sin avanzar, confirmaciones de Programación.
   - 📊 **Estado General** — Resumen ejecutivo de 2-3 líneas con compliance y tendencia.
   - ✅ **Logros del día anterior** — Qué se cerró, qué avanzó (si hay actividad reciente).
   - 💡 **Recomendación del día** — Una sugerencia accionable específica.
4. Si compliance es 100% y no hay alertas, celebra brevemente y sugiere un foco de mejora.
5. Si no hay datos (sistema vacío), da la bienvenida y sugiere ejecutar el primer escaneo de vencimientos.
6. Usa emojis selectivamente (🔴 ⚠️ ✅ 📊 💡) para las secciones. No abuses de ellos.
7. Máximo 300 palabras. Sé conciso.
8. NO uses formato Markdown de tablas — redacta en párrafos cortos y listas.
"""


async def generate_briefing_narrative(data: dict) -> str:
    """
    Llama a Gemini para que interprete los datos y redacte
    el análisis ejecutivo del día.
    """
    try:
        if not settings.GEMINI_API_KEY:
            return _fallback_narrative(data)

        provider = get_llm_provider()
        data_json = json.dumps(data, ensure_ascii=False, default=str, indent=2)
        prompt = BRIEFING_PROMPT.format(data_json=data_json)

        response_text = provider.generate_text(prompt=prompt)
        
        if response_text:
            return response_text

        return _fallback_narrative(data)

    except Exception as e:
        logger.error(f"Error generando narrativa con Gemini: {e}")
        return _fallback_narrative(data)


def _fallback_narrative(data: dict) -> str:
    """Narrativa de fallback si Gemini no está disponible."""
    if not data.get("hay_datos"):
        return (
            "👋 **¡Buenos días!**\n\n"
            "El sistema está limpio — no hay casos registrados aún. "
            "Para empezar, ejecuta el escaneo de vencimientos desde el Dashboard "
            "o pídeme que lo haga directamente.\n\n"
            "— ADYU 🤖"
        )

    compliance = data.get("compliance_pct", 0)
    total = data.get("total_casos", 0)
    sla = len(data.get("sla_breaches", []))
    exc = len(data.get("excepciones_medicas", []))
    firmas_cit = len(data.get("firmas_citacion_pendientes", []))
    firmas_rec = len(data.get("firmas_recomendacion_pendientes", []))

    lines = [f"📊 **Estado General:** {total} casos activos, compliance al {compliance}%.\n"]

    if sla > 0:
        lines.append(f"🔴 **Prioridad Inmediata:** {sla} caso(s) con SLA vencido.\n")
    if exc > 0:
        lines.append(f"⚠️ {exc} excepción(es) médica(s) activa(s) que requieren atención.\n")
    if firmas_cit > 0:
        lines.append(f"✍️ {firmas_cit} firma(s) de citación pendiente(s).\n")
    if firmas_rec > 0:
        lines.append(f"✍️ {firmas_rec} firma(s) de recomendaciones pendiente(s).\n")

    if sla == 0 and exc == 0:
        lines.append("✅ No hay alertas críticas. ¡Buen día para avanzar!\n")

    lines.append("\n💡 *Gemini no disponible — este es un resumen automático sin análisis IA.*")
    lines.append("\n— ADYU 🤖")

    return "\n".join(lines)


# ═══════════════════════════════════════════════════════════════
#   FASE 3: Construcción del HTML
# ═══════════════════════════════════════════════════════════════

def build_briefing_html(narrative: str, data: dict) -> str:
    """
    Construye el correo HTML premium del Daily Briefing.
    Combina KPI cards visuales + narrativa de Gemini.
    """
    fecha = data.get("fecha", datetime.now().strftime("%A %d de %B, %Y"))
    hora = data.get("hora", datetime.now().strftime("%H:%M"))
    compliance = data.get("compliance_pct", 0)
    total = data.get("total_casos", 0)
    sla_count = len(data.get("sla_breaches", []))
    exc_count = len(data.get("excepciones_medicas", []))
    stats = data.get("stats", {})

    firmas_pend = len(data.get("firmas_citacion_pendientes", [])) + \
                  len(data.get("firmas_recomendacion_pendientes", []))
    esperando_prog = len(data.get("esperando_confirmacion_programacion", []))

    # Compliance color
    if compliance >= 80:
        compliance_color = "#22c55e"  # green
    elif compliance >= 50:
        compliance_color = "#f59e0b"  # amber
    else:
        compliance_color = "#ef4444"  # red

    # Alertas color
    alertas_total = sla_count + exc_count
    alertas_color = "#ef4444" if alertas_total > 0 else "#22c55e"

    # Convertir narrativa Markdown a HTML básico
    narrative_html = _markdown_to_html(narrative)

    dashboard_url = f"{settings.BASE_URL}/webapp/dashboard-sst"
    chat_url = f"{settings.BASE_URL}/webapp/chat-adyu"

    html = f"""
    <!DOCTYPE html>
    <html lang="es">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>ADYU Daily Briefing</title>
    </head>
    <body style="margin: 0; padding: 0; background-color: #0f172a; font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;">
        <table role="presentation" cellpadding="0" cellspacing="0" style="width: 100%; background-color: #0f172a;">
            <tr>
                <td align="center" style="padding: 20px 10px;">
                    <table role="presentation" cellpadding="0" cellspacing="0" style="max-width: 640px; width: 100%; background: #1e293b; border-radius: 16px; overflow: hidden; box-shadow: 0 4px 24px rgba(0,0,0,0.4);">

                        <!-- HEADER -->
                        <tr>
                            <td style="background: linear-gradient(135deg, #1e3a5f 0%, #0f172a 100%); padding: 30px 30px 20px 30px;">
                                <table role="presentation" cellpadding="0" cellspacing="0" style="width: 100%;">
                                    <tr>
                                        <td>
                                            <h1 style="margin: 0; font-size: 24px; color: #38bdf8; font-weight: 700;">
                                                🌅 ADYU Daily Briefing
                                            </h1>
                                            <p style="margin: 6px 0 0 0; font-size: 14px; color: #94a3b8;">
                                                VitalSync SST — Seracis
                                            </p>
                                            <p style="margin: 4px 0 0 0; font-size: 13px; color: #64748b;">
                                                {fecha} · {hora}
                                            </p>
                                        </td>
                                        <td align="right" valign="top">
                                            <span style="font-size: 40px;">🤖</span>
                                        </td>
                                    </tr>
                                </table>
                            </td>
                        </tr>

                        <!-- KPI CARDS -->
                        <tr>
                            <td style="padding: 20px 30px 10px 30px;">
                                <table role="presentation" cellpadding="0" cellspacing="0" style="width: 100%;">
                                    <tr>
                                        <!-- Compliance -->
                                        <td style="width: 33%; padding-right: 8px;">
                                            <div style="background: #0f172a; border-radius: 12px; padding: 16px; text-align: center; border: 1px solid #334155;">
                                                <div style="font-size: 28px; font-weight: 800; color: {compliance_color};">
                                                    {compliance}%
                                                </div>
                                                <div style="font-size: 11px; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.5px; margin-top: 4px;">
                                                    Compliance
                                                </div>
                                            </div>
                                        </td>
                                        <!-- Alertas -->
                                        <td style="width: 33%; padding: 0 4px;">
                                            <div style="background: #0f172a; border-radius: 12px; padding: 16px; text-align: center; border: 1px solid #334155;">
                                                <div style="font-size: 28px; font-weight: 800; color: {alertas_color};">
                                                    {alertas_total}
                                                </div>
                                                <div style="font-size: 11px; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.5px; margin-top: 4px;">
                                                    Alertas
                                                </div>
                                            </div>
                                        </td>
                                        <!-- Pendientes -->
                                        <td style="width: 33%; padding-left: 8px;">
                                            <div style="background: #0f172a; border-radius: 12px; padding: 16px; text-align: center; border: 1px solid #334155;">
                                                <div style="font-size: 28px; font-weight: 800; color: {'#f59e0b' if firmas_pend > 0 else '#22c55e'};">
                                                    {firmas_pend}
                                                </div>
                                                <div style="font-size: 11px; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.5px; margin-top: 4px;">
                                                    Pendientes
                                                </div>
                                            </div>
                                        </td>
                                    </tr>
                                </table>
                            </td>
                        </tr>

                        <!-- MINI STATS BAR -->
                        <tr>
                            <td style="padding: 10px 30px;">
                                <table role="presentation" cellpadding="0" cellspacing="0" style="width: 100%; background: #0f172a; border-radius: 8px; border: 1px solid #334155;">
                                    <tr>
                                        <td style="padding: 10px 16px; font-size: 12px; color: #94a3b8;">
                                            📋 Total: <strong style="color: #e2e8f0;">{total}</strong> &nbsp;|&nbsp;
                                            ⏳ Esperando Prog: <strong style="color: #e2e8f0;">{esperando_prog}</strong> &nbsp;|&nbsp;
                                            📝 Programados: <strong style="color: #e2e8f0;">{stats.get('programados', 0)}</strong> &nbsp;|&nbsp;
                                            🔬 En espera: <strong style="color: #e2e8f0;">{stats.get('en_espera', 0)}</strong> &nbsp;|&nbsp;
                                            ✅ Cerrados: <strong style="color: #e2e8f0;">{stats.get('cerrados', 0)}</strong>
                                        </td>
                                    </tr>
                                </table>
                            </td>
                        </tr>

                        <!-- NARRATIVE (Gemini Analysis) -->
                        <tr>
                            <td style="padding: 10px 30px 20px 30px;">
                                <div style="background: #0f172a; border-radius: 12px; padding: 24px; border: 1px solid #334155;">
                                    <h2 style="margin: 0 0 16px 0; font-size: 16px; color: #38bdf8; font-weight: 600;">
                                        🤖 Análisis de ADYU
                                    </h2>
                                    <div style="font-size: 14px; color: #cbd5e1; line-height: 1.7;">
                                        {narrative_html}
                                    </div>
                                </div>
                            </td>
                        </tr>

                        <!-- ACTION BUTTONS -->
                        <tr>
                            <td style="padding: 0 30px 24px 30px;">
                                <table role="presentation" cellpadding="0" cellspacing="0" style="width: 100%;">
                                    <tr>
                                        <td style="padding-right: 8px; width: 50%;">
                                            <a href="{dashboard_url}" style="display: block; background: linear-gradient(135deg, #0ea5e9, #2563eb); color: #ffffff; text-decoration: none; padding: 14px 20px; border-radius: 10px; text-align: center; font-weight: 600; font-size: 14px;">
                                                📊 Abrir Dashboard
                                            </a>
                                        </td>
                                        <td style="padding-left: 8px; width: 50%;">
                                            <a href="{chat_url}" style="display: block; background: linear-gradient(135deg, #8b5cf6, #6366f1); color: #ffffff; text-decoration: none; padding: 14px 20px; border-radius: 10px; text-align: center; font-weight: 600; font-size: 14px;">
                                                💬 Hablar con ADYU
                                            </a>
                                        </td>
                                    </tr>
                                </table>
                            </td>
                        </tr>

                        <!-- FOOTER -->
                        <tr>
                            <td style="background: #0f172a; padding: 16px 30px; border-top: 1px solid #334155;">
                                <p style="margin: 0; font-size: 11px; color: #475569; text-align: center;">
                                    Generado automáticamente por ADYU · VitalSync SST · Seracis<br>
                                    Este correo se envía diariamente a las {settings.BRIEFING_HOUR}:00 AM
                                </p>
                            </td>
                        </tr>

                    </table>
                </td>
            </tr>
        </table>
    </body>
    </html>
    """

    return html


def _markdown_to_html(text: str) -> str:
    """Convierte Markdown básico a HTML inline para emails."""
    import re

    # Bold: **text** → <strong>text</strong>
    text = re.sub(r'\*\*(.+?)\*\*', r'<strong style="color: #e2e8f0;">\1</strong>', text)

    # Italic: *text* → <em>text</em>
    text = re.sub(r'\*(.+?)\*', r'<em>\1</em>', text)

    # Headers: ## text → styled div
    text = re.sub(
        r'^#{1,3}\s+(.+)$',
        r'<div style="font-size: 15px; font-weight: 600; color: #38bdf8; margin: 16px 0 8px 0;">\1</div>',
        text,
        flags=re.MULTILINE,
    )

    # List items: - text → styled bullet
    text = re.sub(
        r'^[-•]\s+(.+)$',
        r'<div style="padding-left: 16px; margin: 4px 0;">• \1</div>',
        text,
        flags=re.MULTILINE,
    )

    # Paragraphs: double newline → <br><br>
    text = text.replace("\n\n", "<br><br>")
    # Single newline → <br>
    text = text.replace("\n", "<br>")

    return text


# ═══════════════════════════════════════════════════════════════
#   ORQUESTADOR PRINCIPAL
# ═══════════════════════════════════════════════════════════════

async def send_daily_briefing() -> dict:
    """
    Función principal que orquesta todo el Daily Briefing:
    1. Recolecta datos
    2. Genera narrativa con Gemini
    3. Construye HTML
    4. Envía correo
    5. Registra en activity feed
    """
    if not settings.BRIEFING_ENABLED:
        return {
            "status": "deshabilitado",
            "message": "El Daily Briefing está deshabilitado (BRIEFING_ENABLED=false).",
        }

    logger.info("🌅 Iniciando generación del Daily Briefing...")

    # 1. Data collection
    data = collect_briefing_data()
    logger.info(f"📊 Datos recolectados: {data.get('total_casos', 0)} casos")

    # 2. AI reasoning
    narrative = await generate_briefing_narrative(data)
    logger.info("🤖 Narrativa generada por Gemini")

    # 3. Build HTML
    html = build_briefing_html(narrative, data)
    logger.info(f"📧 HTML construido ({len(html)} chars)")

    # 4. Send email
    fecha = data.get("fecha", datetime.now().strftime("%d/%m/%Y"))
    result = send_briefing_email(html, fecha)
    logger.info(f"✉️ Resultado envío: {result.get('status')}")

    # 5. Activity feed
    activity_feed.push(
        "🌅 Daily Briefing enviado",
        {"detalle": f"Briefing del {fecha} enviado a {settings.SST_MANAGER_EMAIL}. Status: {result.get('status')}."}
    )

    return {
        "status": result.get("status", "unknown"),
        "message": result.get("message", ""),
        "briefing_data": {
            "total_casos": data.get("total_casos", 0),
            "compliance": data.get("compliance_pct", 0),
            "alertas": len(data.get("sla_breaches", [])) + len(data.get("excepciones_medicas", [])),
            "pendientes": len(data.get("firmas_citacion_pendientes", [])) + len(data.get("firmas_recomendacion_pendientes", [])),
        },
        "destinatario": settings.SST_MANAGER_EMAIL,
        "html_preview_available": True,
    }


async def preview_daily_briefing() -> str:
    """
    Genera el HTML del briefing sin enviarlo.
    Útil para previsualización en el navegador.
    """
    data = collect_briefing_data()
    narrative = await generate_briefing_narrative(data)
    html = build_briefing_html(narrative, data)
    return html
