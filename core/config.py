"""
Configuración centralizada del MVP.
Lee variables de entorno desde .env usando pydantic-settings.
"""

import os
from dotenv import load_dotenv

load_dotenv()


class Settings:
    """Configuración global de la aplicación."""

    # Odoo 14
    ODOO_URL: str = os.getenv("ODOO_URL", "http://localhost:8069")
    ODOO_DB: str = os.getenv("ODOO_DB", "odoo14")
    ODOO_USER: str = os.getenv("ODOO_USER", "admin")
    ODOO_PASSWORD: str = os.getenv("ODOO_PASSWORD", "admin")

    # Gemini AI
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")

    # IMAP Email (recepción de correos)
    IMAP_SERVER: str = os.getenv("IMAP_SERVER", "imap.gmail.com")
    IMAP_USER: str = os.getenv("IMAP_USER", "")
    IMAP_PASSWORD: str = os.getenv("IMAP_PASSWORD", "")

    # SMTP Email (envío de correos)
    SMTP_SERVER: str = os.getenv("SMTP_SERVER", "smtp.gmail.com")
    SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USER: str = os.getenv("SMTP_USER", "")
    SMTP_PASSWORD: str = os.getenv("SMTP_PASSWORD", "")

    # IPS Configuration
    IPS_EMAIL: str = os.getenv("IPS_EMAIL", "")
    IPS_NAME: str = os.getenv("IPS_NAME", "IPS Aliada")

    # Daily Briefing (ADYU Proactivo)
    SST_MANAGER_EMAIL: str = os.getenv("SST_MANAGER_EMAIL", "adyuerbetter@gmail.com")
    BRIEFING_HOUR: int = int(os.getenv("BRIEFING_HOUR", "7"))
    BRIEFING_ENABLED: bool = os.getenv("BRIEFING_ENABLED", "true").lower() == "true"

    # v4: Supervisor (solo recibe alertas externas — sin acceso a plataforma)
    SUPERVISOR_EMAIL: str = os.getenv("SUPERVISOR_EMAIL", "")
    SUPERVISOR_WHATSAPP: str = os.getenv("SUPERVISOR_WHATSAPP", "")  # +57300xxxxxxx

    # v4: Twilio WhatsApp API
    TWILIO_ACCOUNT_SID: str = os.getenv("TWILIO_ACCOUNT_SID", "")
    TWILIO_AUTH_TOKEN: str = os.getenv("TWILIO_AUTH_TOKEN", "")
    TWILIO_WHATSAPP_FROM: str = os.getenv("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886")  # Sandbox default

    # v4/v5: Voice AI Integration (Vapi.ai)
    VAPI_API_KEY: str = os.getenv("VAPI_API_KEY", "")
    VAPI_PHONE_NUMBER_ID: str = os.getenv("VAPI_PHONE_NUMBER_ID", "")

    # v4/v5: NEXUS Supervisor Agent
    NEXUS_CYCLE_MINUTES: int = int(os.getenv("NEXUS_CYCLE_MINUTES", "30"))
    NEXUS_ENABLED: bool = os.getenv("NEXUS_ENABLED", "true").lower() == "true"
    NEXUS_AUTONOMY_LEVEL: str = os.getenv("NEXUS_AUTONOMY_LEVEL", "supervised") # advisory | supervised | autonomous
    NEXUS_MAX_ITERATIONS: int = int(os.getenv("NEXUS_MAX_ITERATIONS", "5"))

    # Expiration Detection
    EXAM_EXPIRY_DAYS: int = int(os.getenv("EXAM_EXPIRY_DAYS", "365"))
    ALERT_DAYS_BEFORE: list[int] = [30, 15, 7]

    # SQLite
    DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite:///./sst_demo.db")

    # Server
    BASE_URL: str = os.getenv("BASE_URL", "http://localhost:8000")


settings = Settings()
