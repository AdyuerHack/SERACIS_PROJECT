"""
══════════════════════════════════════════════════════════════════
  Email Sender — VitalSync SST
  Módulo SMTP para envío de correos salientes:
  - Notificación a la IPS con lista de empleados a programar
  - Notificación al colaborador de su citación
  - Recordatorio 24h antes del examen
══════════════════════════════════════════════════════════════════
"""

import logging
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime

from core.config import settings

logger = logging.getLogger("email_sender")


def _create_smtp_connection():
    """Crea y retorna una conexión SMTP autenticada."""
    if not settings.SMTP_USER or not settings.SMTP_PASSWORD:
        return None

    try:
        server = smtplib.SMTP(settings.SMTP_SERVER, settings.SMTP_PORT)
        server.ehlo()
        server.starttls()
        server.ehlo()
        server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
        return server
    except Exception as e:
        logger.error(f"❌ Error conectando a SMTP: {e}")
        return None


def send_ips_scheduling_email(employees: list[dict]) -> dict:
    """
    Envía un correo a la IPS con la lista de empleados que necesitan
    examen médico ocupacional.

    Args:
        employees: Lista de dicts con {name, document, cargo, tipo_examen}

    Returns:
        dict con status del envío
    """
    if not settings.IPS_EMAIL:
        logger.warning("⚠️ IPS_EMAIL no configurado. Modo simulación.")
        _simulate_ips_email(employees)
        return {
            "status": "simulado",
            "message": f"Simulación: correo con {len(employees)} empleados para la IPS.",
            "empleados": len(employees),
        }

    # Construir tabla HTML de empleados
    rows_html = ""
    for i, emp in enumerate(employees, 1):
        rows_html += f"""
        <tr>
            <td style="padding: 8px; border: 1px solid #334155;">{i}</td>
            <td style="padding: 8px; border: 1px solid #334155;">{emp.get('name', '-')}</td>
            <td style="padding: 8px; border: 1px solid #334155;">{emp.get('document', '-')}</td>
            <td style="padding: 8px; border: 1px solid #334155;">{emp.get('cargo', '-')}</td>
            <td style="padding: 8px; border: 1px solid #334155;">{emp.get('tipo_examen', 'PERIODICO')}</td>
        </tr>"""

    html_body = f"""
    <html>
    <body style="font-family: 'Segoe UI', Tahoma, sans-serif; background: #0f172a; color: #e2e8f0; padding: 20px;">
        <div style="max-width: 700px; margin: 0 auto; background: #1e293b; border-radius: 12px; padding: 30px;">
            <h1 style="color: #38bdf8; margin-top: 0;">🏥 VitalSync — Solicitud de Programación</h1>
            <p>Estimado equipo de <strong>{settings.IPS_NAME}</strong>,</p>
            <p>
                El sistema de gestión SST de <strong>Seracis</strong> ha detectado los siguientes
                colaboradores que requieren examen médico ocupacional.
            </p>
            <p>Solicitamos amablemente programar los exámenes correspondientes:</p>

            <table style="width: 100%; border-collapse: collapse; margin: 20px 0; background: #0f172a; border-radius: 8px;">
                <thead>
                    <tr style="background: #334155;">
                        <th style="padding: 10px; border: 1px solid #475569; color: #38bdf8;">#</th>
                        <th style="padding: 10px; border: 1px solid #475569; color: #38bdf8;">Nombre</th>
                        <th style="padding: 10px; border: 1px solid #475569; color: #38bdf8;">Cédula</th>
                        <th style="padding: 10px; border: 1px solid #475569; color: #38bdf8;">Cargo</th>
                        <th style="padding: 10px; border: 1px solid #475569; color: #38bdf8;">Tipo Examen</th>
                    </tr>
                </thead>
                <tbody>
                    {rows_html}
                </tbody>
            </table>

            <p>
                <strong>Total de colaboradores:</strong> {len(employees)}<br>
                <strong>Fecha de solicitud:</strong> {datetime.now().strftime('%d/%m/%Y %H:%M')}
            </p>

            <p style="margin-top: 20px; color: #94a3b8; font-size: 12px;">
                Este correo fue generado automáticamente por la plataforma VitalSync SST de Seracis.
                Por favor responder a este correo con las fechas asignadas.
            </p>
        </div>
    </body>
    </html>
    """

    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"📋 Programación de Exámenes Médicos — {len(employees)} colaboradores — {datetime.now().strftime('%d/%m/%Y')}"
    msg["From"] = settings.SMTP_USER
    msg["To"] = settings.IPS_EMAIL
    msg.attach(MIMEText(html_body, "html"))

    server = _create_smtp_connection()
    if not server:
        _simulate_ips_email(employees)
        return {
            "status": "simulado",
            "message": "No se pudo conectar a SMTP. Simulación de envío.",
            "empleados": len(employees),
        }

    try:
        server.sendmail(settings.SMTP_USER, settings.IPS_EMAIL, msg.as_string())
        server.quit()
        logger.info(f"✅ Correo enviado a IPS ({settings.IPS_EMAIL}) con {len(employees)} empleados.")
        return {
            "status": "enviado",
            "message": f"Correo enviado exitosamente a {settings.IPS_EMAIL}",
            "empleados": len(employees),
        }
    except Exception as e:
        logger.error(f"❌ Error enviando correo a IPS: {e}")
        return {"status": "error", "message": str(e)}


def send_employee_notification(employee_name: str, exam_info: str) -> dict:
    """
    Notificación al colaborador sobre su examen programado.
    En la demo, simula el envío por consola.
    """
    print()
    print("=" * 70)
    print("📲  NOTIFICACIÓN AL COLABORADOR")
    print("=" * 70)
    print(f"  Para: {employee_name}")
    print(f"  Mensaje: {exam_info}")
    print("=" * 70)
    print()

    logger.info(f"📲 Notificación enviada a {employee_name}")
    return {"status": "notificado", "employee": employee_name}


def send_reminder(employee_name: str, exam_date: str) -> dict:
    """
    Recordatorio 24h antes del examen médico.
    En la demo, simula el envío por consola.
    """
    print()
    print("=" * 70)
    print("⏰  RECORDATORIO 24H — EXAMEN MÉDICO")
    print("=" * 70)
    print(f"  Para: {employee_name}")
    print(f"  Mensaje: Recuerda que mañana {exam_date} tienes tu examen médico ocupacional.")
    print(f"  No olvides llevar tu documento de identidad y estar en ayunas.")
    print("=" * 70)
    print()

    logger.info(f"⏰ Recordatorio enviado a {employee_name} para examen del {exam_date}")
    return {"status": "recordatorio_enviado", "employee": employee_name, "fecha": exam_date}


def send_briefing_email(html_body: str, fecha: str) -> dict:
    """
    Envía el Daily Briefing de ADYU al responsable SST.

    Args:
        html_body: HTML completo del briefing renderizado
        fecha: Fecha del briefing (para el asunto)

    Returns:
        dict con status del envío
    """
    destinatario = settings.SST_MANAGER_EMAIL

    if not destinatario:
        logger.warning("⚠️ SST_MANAGER_EMAIL no configurado. Modo simulación.")
        _simulate_briefing_email(html_body, fecha)
        return {
            "status": "simulado",
            "message": "SST_MANAGER_EMAIL no configurado. Briefing simulado en consola.",
        }

    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"🌅 ADYU Daily Briefing — VitalSync SST — {fecha}"
    msg["From"] = settings.SMTP_USER or "vitalsync@seracis.local"
    msg["To"] = destinatario
    msg.attach(MIMEText(html_body, "html"))

    server = _create_smtp_connection()
    if not server:
        _simulate_briefing_email(html_body, fecha)
        return {
            "status": "simulado",
            "message": "No se pudo conectar a SMTP. Briefing simulado en consola.",
        }

    try:
        server.sendmail(msg["From"], destinatario, msg.as_string())
        server.quit()
        logger.info(f"✅ Daily Briefing enviado a {destinatario}")
        return {
            "status": "enviado",
            "message": f"Daily Briefing enviado exitosamente a {destinatario}",
            "destinatario": destinatario,
        }
    except Exception as e:
        logger.error(f"❌ Error enviando Daily Briefing: {e}")
        return {"status": "error", "message": str(e)}


def _simulate_briefing_email(html_body: str, fecha: str):
    """Simula el envío del Daily Briefing por consola."""
    print()
    print("🌅" * 35)
    print(f"  📧 SIMULACIÓN — ADYU DAILY BRIEFING")
    print("🌅" * 35)
    print(f"  Destinatario: {settings.SST_MANAGER_EMAIL or '(no configurado)'}")
    print(f"  Asunto: 🌅 ADYU Daily Briefing — VitalSync SST — {fecha}")
    print(f"  Fecha: {datetime.now().strftime('%d/%m/%Y %H:%M')}")
    print("-" * 70)
    print("  (Contenido HTML del briefing generado correctamente)")
    print(f"  Tamaño del HTML: {len(html_body)} caracteres")
    print("🌅" * 35)
    print()


def _simulate_ips_email(employees: list[dict]):
    """Simula el envío de correo a la IPS por consola."""
    print()
    print("=" * 70)
    print(f"📧  SIMULACIÓN DE CORREO A LA IPS ({settings.IPS_NAME})")
    print("=" * 70)
    print(f"  Destinatario: {settings.IPS_EMAIL or '(no configurado)'}")
    print(f"  Asunto: Programación de Exámenes Médicos — {len(employees)} colaboradores")
    print(f"  Fecha: {datetime.now().strftime('%d/%m/%Y %H:%M')}")
    print("-" * 70)
    for i, emp in enumerate(employees, 1):
        print(f"  {i}. {emp.get('name', '-')} | Cédula: {emp.get('document', '-')} | "
              f"Cargo: {emp.get('cargo', '-')} | Tipo: {emp.get('tipo_examen', 'PERIODICO')}")
    print("=" * 70)
    print()
