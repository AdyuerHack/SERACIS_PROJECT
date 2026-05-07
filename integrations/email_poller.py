"""
Email Poller Module
Conecta a una bandeja IMAP para descargar resultados médicos enviados por las IPS.
Si no hay credenciales, usa un modo de simulación para la demo.
"""
import logging
from core.config import settings
from imap_tools import MailBox, AND

logger = logging.getLogger("email_poller")

async def poll_medical_results():
    """
    Se conecta al buzón IMAP, busca correos no leídos y extrae PDFs adjuntos.
    Retorna una lista de diccionarios con el contenido del archivo y nombre.
    """
    if not settings.IMAP_USER or not settings.IMAP_PASSWORD:
        logger.warning("No hay credenciales IMAP (IMAP_USER). Usando modo simulación.")
        # Simulamos que encontramos un PDF en la bandeja de entrada
        dummy_pdf_bytes = b"%PDF-1.4 mock content para que Gemini (o el fallback) lo procese"
        return [{"filename": "resultado_clinica_simulado.pdf", "data": dummy_pdf_bytes}]

    resultados = []
    try:
        with MailBox(settings.IMAP_SERVER).login(settings.IMAP_USER, settings.IMAP_PASSWORD) as mailbox:
            # Buscar correos no leídos que tengan attachments
            for msg in mailbox.fetch(AND(seen=False), mark_seen=True):
                for att in msg.attachments:
                    if att.filename.lower().endswith(('.pdf', '.png', '.jpg', '.jpeg')):
                        logger.info(f"✉️ Archivo médico encontrado en correo de {msg.from_}: {att.filename}")
                        resultados.append({
                            "filename": att.filename,
                            "data": att.payload
                        })
    except Exception as e:
        logger.error(f"Error parseando correo IMAP: {e}")
        
    return resultados
