"""
══════════════════════════════════════════════════════════════════
  Notification Service — VitalSync SST v4.0
  Servicio centralizado de notificaciones multicanal:
  - Plataforma (BD → polling desde frontend)
  - Email (SMTP → Supervisor)
  - WhatsApp (Twilio API → Supervisor)
  - Respuesta inteligente a hilos de email (IPS, etc.)
══════════════════════════════════════════════════════════════════
"""

import logging
import smtplib
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from core.config import settings
from core.models import (
    CasoSST,
    TipoNotificacion,
    UrgenciaNotificacion,
    crear_notificacion,
    get_db,
)
from services.voice_agent import trigger_outbound_call

logger = logging.getLogger("notification_service")


# ═══════════════════════════════════════════════════════════════
#   DB SESSION HELPER
# ═══════════════════════════════════════════════════════════════

def _get_db_session():
    gen = get_db()
    return next(gen)


# ═══════════════════════════════════════════════════════════════
#   1. NOTIFICACIONES EN PLATAFORMA (Analista SST)
# ═══════════════════════════════════════════════════════════════

def notify_analyst_platform(tipo: str, titulo: str, mensaje: str,
                            caso_id: int = None, urgencia: str = UrgenciaNotificacion.NORMAL) -> dict:
    """
    Crea una notificación interna para el Analista SST.
    El frontend la muestra como badge en el navbar + dropdown.
    """
    db = _get_db_session()
    try:
        notif = crear_notificacion(db, tipo, titulo, mensaje, caso_id, urgencia)
        logger.info(f"🔔 Notificación creada: [{urgencia}] {titulo}")
        return {
            "status": "created",
            "id": notif.id,
            "tipo": tipo,
            "urgencia": urgencia,
        }
    finally:
        db.close()


def get_unread_notifications(limit: int = 20) -> list[dict]:
    """Retorna las notificaciones no leídas del Analista SST."""
    db = _get_db_session()
    try:
        notifs = (
            db.query(NotificacionSST)
            .filter(NotificacionSST.leida == False)
            .order_by(NotificacionSST.created_at.desc())
            .limit(limit)
            .all()
        )
        return [
            {
                "id": n.id,
                "tipo": n.tipo,
                "titulo": n.titulo,
                "mensaje": n.mensaje,
                "caso_id": n.caso_id,
                "urgencia": n.urgencia,
                "created_at": n.created_at.strftime("%d/%m/%Y %H:%M"),
            }
            for n in notifs
        ]
    finally:
        db.close()


def get_unread_count() -> int:
    """Retorna la cantidad de notificaciones no leídas."""
    db = _get_db_session()
    try:
        return db.query(NotificacionSST).filter(NotificacionSST.leida == False).count()
    finally:
        db.close()


def mark_notification_read(notification_id: int) -> dict:
    """Marca una notificación como leída."""
    db = _get_db_session()
    try:
        notif = db.query(NotificacionSST).filter(NotificacionSST.id == notification_id).first()
        if not notif:
            return {"status": "not_found"}
        notif.leida = True
        notif.leida_at = datetime.utcnow()
        db.commit()
        return {"status": "marked_read", "id": notification_id}
    finally:
        db.close()


# ═══════════════════════════════════════════════════════════════
#   2. ESCALAMIENTO AL SUPERVISOR (Email)
# ═══════════════════════════════════════════════════════════════

def send_escalation_email(caso_data: dict, score: int, reason: str) -> dict:
    """
    Envía un email de escalamiento al Supervisor.
    El Supervisor NO tiene acceso a la plataforma — todo el contexto
    viaja en el email mismo.
    """
    destinatario = settings.SUPERVISOR_EMAIL
    if not destinatario:
        logger.warning("⚠️ SUPERVISOR_EMAIL no configurado. Simulando escalamiento.")
        _simulate_escalation_email(caso_data, score, reason)
        return {"status": "simulado", "message": "SUPERVISOR_EMAIL no configurado."}

    urgency_color = "#ef4444" if score > 90 else "#f59e0b"
    urgency_label = "🔴 CRÍTICO" if score > 90 else "🟠 ALTO"

    html_body = f"""
    <html>
    <body style="font-family: 'Segoe UI', Tahoma, sans-serif; background: #0f172a; color: #e2e8f0; padding: 20px;">
        <div style="max-width: 600px; margin: 0 auto; background: #1e293b; border-radius: 12px; padding: 30px; border-left: 4px solid {urgency_color};">
            <h1 style="color: {urgency_color}; margin-top: 0; font-size: 20px;">
                ⚠️ Escalamiento VitalSync SST — {urgency_label}
            </h1>

            <div style="background: #0f172a; border-radius: 8px; padding: 16px; margin: 16px 0; border: 1px solid #334155;">
                <p style="margin: 4px 0;"><strong style="color: #38bdf8;">Empleado:</strong> {caso_data.get('employee_name', 'N/A')}</p>
                <p style="margin: 4px 0;"><strong style="color: #38bdf8;">Cédula:</strong> {caso_data.get('employee_document', 'N/A')}</p>
                <p style="margin: 4px 0;"><strong style="color: #38bdf8;">Cargo:</strong> {caso_data.get('cargo', 'N/A')}</p>
                <p style="margin: 4px 0;"><strong style="color: #38bdf8;">Estado:</strong> {caso_data.get('estado', 'N/A')}</p>
                <p style="margin: 4px 0;"><strong style="color: #38bdf8;">Concepto Médico:</strong> {caso_data.get('concepto_medico', 'Pendiente')}</p>
                <p style="margin: 4px 0;"><strong style="color: #38bdf8;">Score de Prioridad:</strong>
                    <span style="color: {urgency_color}; font-weight: 800; font-size: 18px;">{score}/100</span>
                </p>
            </div>

            <div style="background: #1a1a2e; border-radius: 8px; padding: 16px; margin: 16px 0; border: 1px solid #334155;">
                <p style="margin: 0; color: #94a3b8; font-size: 12px; text-transform: uppercase;">Razón del escalamiento</p>
                <p style="margin: 8px 0 0 0; color: #e2e8f0;">{reason}</p>
            </div>

            <p style="color: #94a3b8; font-size: 12px; margin-top: 20px;">
                Este correo fue generado automáticamente por el agente supervisor NEXUS de VitalSync SST.<br>
                El Analista SST ya fue notificado en la plataforma.<br>
                Fecha: {datetime.now().strftime('%d/%m/%Y %H:%M')}
            </p>
        </div>
    </body>
    </html>
    """

    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"⚠️ [{urgency_label}] Escalamiento SST — {caso_data.get('employee_name', 'Caso')} — Score {score}"
    msg["From"] = settings.SMTP_USER or "vitalsync@seracis.local"
    msg["To"] = destinatario
    msg.attach(MIMEText(html_body, "html"))

    try:
        server = smtplib.SMTP(settings.SMTP_SERVER, settings.SMTP_PORT)
        server.ehlo()
        server.starttls()
        server.ehlo()
        server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
        server.sendmail(msg["From"], destinatario, msg.as_string())
        server.quit()
        logger.info(f"✅ Email de escalamiento enviado a {destinatario}")
        return {"status": "enviado", "destinatario": destinatario}
    except Exception as e:
        logger.error(f"❌ Error enviando escalamiento por email: {e}")
        _simulate_escalation_email(caso_data, score, reason)
        return {"status": "error", "message": str(e)}


def _simulate_escalation_email(caso_data: dict, score: int, reason: str):
    """Simula el envío del email de escalamiento por consola."""
    print()
    print("🚨" * 35)
    print(f"  ⚠️ SIMULACIÓN — EMAIL ESCALAMIENTO AL SUPERVISOR")
    print("🚨" * 35)
    print(f"  Destinatario: {settings.SUPERVISOR_EMAIL or '(no configurado)'}")
    print(f"  Empleado: {caso_data.get('employee_name', 'N/A')}")
    print(f"  Score: {score}/100")
    print(f"  Razón: {reason}")
    print(f"  Fecha: {datetime.now().strftime('%d/%m/%Y %H:%M')}")
    print("🚨" * 35)
    print()


# ═══════════════════════════════════════════════════════════════
#   3. ESCALAMIENTO AL SUPERVISOR (WhatsApp via Twilio)
# ═══════════════════════════════════════════════════════════════

def send_whatsapp_escalation(caso_data: dict, score: int, reason: str) -> dict:
    """
    Envía un mensaje de WhatsApp al Supervisor via Twilio.
    Mensaje corto de alerta — NO incluye link a plataforma.
    """
    whatsapp_to = settings.SUPERVISOR_WHATSAPP
    if not whatsapp_to or not settings.TWILIO_ACCOUNT_SID:
        logger.warning("⚠️ Twilio/WhatsApp no configurado. Simulando.")
        _simulate_whatsapp(caso_data, score, reason)
        return {"status": "simulado", "message": "Twilio no configurado."}

    urgency = "🔴 CRÍTICO" if score > 90 else "🟠 ALTO"
    message_body = (
        f"⚠️ *[VitalSync SST]* Escalamiento {urgency}\n\n"
        f"📋 *Empleado:* {caso_data.get('employee_name', 'N/A')}\n"
        f"🆔 *Cédula:* {caso_data.get('employee_document', 'N/A')}\n"
        f"📊 *Score:* {score}/100\n"
        f"📝 *Razón:* {reason}\n\n"
        f"_El Analista SST ya fue notificado. Requiere su atención._\n"
        f"_Generado por NEXUS — {datetime.now().strftime('%d/%m/%Y %H:%M')}_"
    )

    try:
        from twilio.rest import Client
        client = Client(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)
        message = client.messages.create(
            from_=settings.TWILIO_WHATSAPP_FROM,
            body=message_body,
            to=f"whatsapp:{whatsapp_to}",
        )
        logger.info(f"✅ WhatsApp enviado al Supervisor. SID: {message.sid}")
        return {"status": "enviado", "sid": message.sid}
    except ImportError:
        logger.warning("⚠️ Twilio SDK no instalado. Simulando WhatsApp.")
        _simulate_whatsapp(caso_data, score, reason)
        return {"status": "simulado", "message": "twilio no instalado. pip install twilio"}
    except Exception as e:
        logger.error(f"❌ Error enviando WhatsApp: {e}")
        _simulate_whatsapp(caso_data, score, reason)
        return {"status": "error", "message": str(e)}


def _simulate_whatsapp(caso_data: dict, score: int, reason: str):
    """Simula el envío de WhatsApp por consola."""
    print()
    print("💬" * 35)
    print(f"  📲 SIMULACIÓN — WHATSAPP AL SUPERVISOR")
    print("💬" * 35)
    print(f"  Para: {settings.SUPERVISOR_WHATSAPP or '(no configurado)'}")
    print(f"  Empleado: {caso_data.get('employee_name', 'N/A')}")
    print(f"  Score: {score}/100")
    print(f"  Razón: {reason}")
    print("💬" * 35)
    print()


# ═══════════════════════════════════════════════════════════════
#   4. RESPUESTA INTELIGENTE A HILOS DE EMAIL (IPS, etc.)
# ═══════════════════════════════════════════════════════════════

def reply_to_email_thread(sender_email: str, original_subject: str,
                          original_message_id: str, reply_body: str) -> dict:
    """
    Responde a un hilo de email existente (In-Reply-To).
    Usado por NEXUS para pedir reenvío de PDF a la IPS.
    """
    if not settings.SMTP_USER or not settings.SMTP_PASSWORD:
        logger.warning("⚠️ SMTP no configurado. Simulando respuesta a hilo.")
        _simulate_reply(sender_email, original_subject, reply_body)
        return {"status": "simulado"}

    html_body = f"""
    <html>
    <body style="font-family: 'Segoe UI', Tahoma, sans-serif; background: #f8fafc; color: #1e293b; padding: 20px;">
        <div style="max-width: 600px; margin: 0 auto; background: #ffffff; border-radius: 12px; padding: 30px; border: 1px solid #e2e8f0;">
            {reply_body}

            <hr style="border: none; border-top: 1px solid #e2e8f0; margin: 20px 0;">
            <p style="color: #94a3b8; font-size: 11px;">
                Mensaje generado automáticamente por VitalSync SST — Seracis.<br>
                Si tiene preguntas, comuníquese con el área SST.
            </p>
        </div>
    </body>
    </html>
    """

    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"Re: {original_subject}"
    msg["From"] = settings.SMTP_USER
    msg["To"] = sender_email
    if original_message_id:
        msg["In-Reply-To"] = original_message_id
        msg["References"] = original_message_id
    msg.attach(MIMEText(html_body, "html"))

    try:
        server = smtplib.SMTP(settings.SMTP_SERVER, settings.SMTP_PORT)
        server.ehlo()
        server.starttls()
        server.ehlo()
        server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
        server.sendmail(settings.SMTP_USER, sender_email, msg.as_string())
        server.quit()
        logger.info(f"✅ Respuesta enviada a {sender_email} (Re: {original_subject})")
        return {"status": "enviado", "destinatario": sender_email}
    except Exception as e:
        logger.error(f"❌ Error respondiendo al hilo: {e}")
        _simulate_reply(sender_email, original_subject, reply_body)
        return {"status": "error", "message": str(e)}


def _simulate_reply(sender_email: str, subject: str, body: str):
    """Simula respuesta a hilo por consola."""
    print()
    print("📧" * 35)
    print(f"  SIMULACIÓN — RESPUESTA A HILO DE EMAIL")
    print("📧" * 35)
    print(f"  Para: {sender_email}")
    print(f"  Asunto: Re: {subject}")
    print(f"  Cuerpo: {body[:200]}...")
    print("📧" * 35)
    print()


# ═══════════════════════════════════════════════════════════════
#   5. ORQUESTADOR DE ESCALAMIENTO
# ═══════════════════════════════════════════════════════════════

def execute_escalation(caso_data: dict, score: int, reason: str,
                       channels: list[str]) -> dict:
    """
    Ejecuta el escalamiento por todos los canales indicados.
    Consolidador central para evitar duplicar lógica.
    """
    results = {}

    if "platform" in channels:
        urgencia = UrgenciaNotificacion.CRITICA if score > 90 else UrgenciaNotificacion.ALTA
        results["platform"] = notify_analyst_platform(
            tipo=TipoNotificacion.ESCALAMIENTO,
            titulo=f"⚠️ Escalamiento — {caso_data.get('employee_name', 'Caso')} — Score {score}",
            mensaje=reason,
            caso_id=caso_data.get("caso_id"),
            urgencia=urgencia,
        )

    if "email" in channels:
        results["email"] = send_escalation_email(caso_data, score, reason)

    if "whatsapp" in channels:
        results["whatsapp"] = send_whatsapp_escalation(caso_data, score, reason)

    if "push" in channels:
        # Web Push se implementará con Service Worker en el frontend
        # Por ahora se agrupa con platform notification
        results["push"] = {"status": "pending_implementation"}

    if "voice" in channels:
        phone = settings.SUPERVISOR_WHATSAPP  # Asumimos este teléfono por ahora si es supervisor
        # Si el contexto trae un teléfono específico (ej. programador), usarlo
        if "phone_number" in caso_data:
            phone = caso_data["phone_number"]
        
        role = caso_data.get("role_target", "supervisor")
        context_for_voice = {
            "name": caso_data.get("target_name", "Supervisor"),
            "employee_name": caso_data.get("employee_name"),
            "score": score,
            "reason": reason
        }
        results["voice"] = trigger_outbound_call(phone, role, context_for_voice)

    logger.info(f"🔔 Escalamiento ejecutado por {len(channels)} canales: {channels}")
    return results
