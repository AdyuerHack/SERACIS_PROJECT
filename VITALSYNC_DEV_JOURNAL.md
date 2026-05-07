# 📓 VitalSync SST — Diario de Desarrollo del MVP

> **Proyecto:** VitalSync — Plataforma de Automatización SST para Seracis  
> **Stack:** FastAPI · SQLite · Odoo 14 · Gemini AI · SMTP · Docker  
> **Inicio:** Abril 2026  
> **Estado:** 🟡 En desarrollo activo

---

## 🧭 Resumen Ejecutivo (MVP vs. Versión Final)

VitalSync nace para resolver un problema crítico en Seracis (empresa de vigilancia y seguridad privada): **la gestión manual, lenta y propensa a errores de los exámenes médicos ocupacionales**. 

### 🟢 ¿Qué hace el MVP actual (Lo que ya está construido)?
El MVP es un puente inteligente entre Odoo 14 y el equipo SST. Se encarga de:
1. **Detectar** automáticamente cuándo se vencen los exámenes médicos en Odoo.
2. **Coordinar** con el área de programación para confirmar fechas de citas sin sacarlos de Odoo.
3. **Automatizar** la recolección de firmas digitales (Citaciones y Recomendaciones) vía SMS/Email ("Links Mágicos").
4. **Leer Resultados con IA:** Usa Google Gemini para abrir PDFs enviados por las clínicas (IPS), extraer si el vigilante es "APTO" o no, y detectar restricciones.
5. **Supervisión Autónoma (NEXUS):** Un agente de IA proactivo que opera en segundo plano para proteger a la empresa. Escala casos urgentes, bloquea el procesamiento si hay errores de confidencialidad, detecta empleados inactivos para ahorrar dinero con las IPS y avisa si hay restricciones médicas peligrosas (ej. un vigilante armado que no es apto para portar armas).
6. **Agente Conversacional (ADYU):** Un asistente tipo ChatGPT integrado al sistema al que el equipo SST puede preguntarle por el estado de cualquier caso, pedirle que envíe reportes o que procese colas de trabajo urgentes.

### 🚀 ¿Hacia dónde va la Versión Final?
La versión final de VitalSync dejará de ser una herramienta de "soporte" para convertirse en el **orquestador central y autónomo** de toda la vertical SST y Bienestar de Seracis:
*   **Orquestación Omnicanal Total:** En lugar de enviar solo correos, ADYU/NEXUS realizarán **llamadas telefónicas autónomas con voz realista** (VAPI/Twilio) a los vigilantes que no respondan a las citas, gestionando excusas e inasistencias en tiempo real.
*   **Gestión Documental Completa (RPA):** Un ejército de robots (Web Scrapers) que entrarán solos a los portales de las más de 50 clínicas aliadas a descargar los resultados PDF, eliminando por completo la necesidad de que la IPS envíe correos.
*   **Prevención Predictiva:** Modelos de Machine Learning que predecirán ausentismos, rotación o problemas de salud graves en la plantilla operativa basándose en el historial de restricciones y datos biométricos.
*   **Integración Odoo Avancis:** Conexión nativa y robusta con el servidor de producción de Seracis, centralizando absolutamente todos los flujos de HR sin salir del ecosistema Odoo.

---

## 🏗️ Arquitectura General

```
┌─────────────────────────────────────────────────────────┐
│                    VitalSync SST                        │
│                                                         │
│  FastAPI Backend (main.py)                             │
│  ├── REST API + WebApp (Jinja2 + HTML)                 │
│  ├── Agente ADYU (chat_service.py + agent_tools.py)    │
│  ├── Event Bus (event_bus.py)                          │
│  └── CRON Jobs (/api/cron/*)                           │
│                                                         │
│  Integraciones:                                         │
│  ├── Odoo 14 via XML-RPC (erp_adapter.py)             │
│  ├── Gemini AI - IA (doc_intelligence.py)              │
│  ├── IMAP poller (email_poller.py)                     │
│  └── SMTP sender (email_sender.py)                     │
│                                                         │
│  Datos: SQLite local (casos_sst, tokens_sst, audit_log)│
└─────────────────────────────────────────────────────────┘
```

---

## 📦 Módulos del Sistema

| Archivo | Propósito | Estado |
|---------|-----------|--------|
| `main.py` | FastAPI app, endpoints, CRON triggers | ✅ Funcional |
| `models.py` | SQLAlchemy models (CasoSST, TokenSST, AuditLog) | ✅ Funcional |
| `config.py` | Variables de entorno centralizadas | ✅ Funcional |
| `erp_adapter.py` | Integración Odoo 14 via XML-RPC | ✅ Funcional |
| `expiration_scanner.py` | Detecta vencimientos + crea casos | ✅ Funcional |
| `email_sender.py` | Envío de correos SMTP | ✅ Funcional |
| `email_poller.py` | Lectura de bandeja IMAP | ✅ Funcional |
| `doc_intelligence.py` | OCR + extracción de PDFs médicos con Gemini | ✅ Funcional |
| `recommendation_engine.py` | Generación de recomendaciones laborales con IA | ✅ Funcional |
| `chat_service.py` | Agente ADYU (Gemini Function Calling) | ✅ Funcional |
| `agent_tools.py` | Tools ejecutables por ADYU | ✅ Funcional |
| `event_bus.py` | Sistema de eventos interno | ✅ Funcional |
| `daily_briefing.py` | Briefing diario proactivo de ADYU | 🔨 En construcción |

---

## 🔄 Flujo Principal (Actual)

```
1. Scanner detecta vencimiento de examen (Caso nace en ESPERANDO_PROGRAMACION)
        ↓
2. Equipo de Programación es notificado para asignar turno
   *(Si demoran: WhatsApp a las 24h → Voice Call a las 48h → Escalamiento a las 72h)*
        ↓
3. Programación confirma fecha en Excel/Portal (o RPA lo detecta) → endpoint /api/programacion/confirmar-turno
        ↓
4. Se genera link mágico → vigilante firma citación (Caso en PROGRAMADO)
        ↓
5. IPS realiza el examen
        ↓
6. Ingreso Híbrido: IPS envía correo OR Bot RPA descarga el PDF (endpoint /api/rpa/ips/upload-resultado)
        ↓
7. VitalSync lee el PDF con Gemini IA
        ↓
8. Gemini extrae concepto médico + restricciones
        ↓
9. Se generan recomendaciones laborales con IA
        ↓
10. Vigilante firma recomendaciones via link mágico
        ↓
11. CASO CERRADO — Todo archivado en Odoo
```

**Estados del caso:**
```
ESPERANDO_PROGRAMACION → PROGRAMADO → NOTIFICADO_IPS
     → ESPERANDO_RESULTADO → RESULTADO_RECIBIDO → CERRADO
```

---

## 📅 Historial de Desarrollo

### Sprint 0 — Fundación del MVP
**Fecha:** Abril 2026

**Lo que se construyó:**
- Estructura base de FastAPI con Jinja2 templates
- Integración Odoo 14 via XML-RPC (`erp_adapter.py`)
- Modelos SQLAlchemy: `CasoSST`, `TokenSST`, `AuditLog`
- Flujo básico de 4 pasos: Job → Firma → Correos IA → Firma Recomendaciones
- Dashboard SST con estadísticas y audit trail
- Event Bus para notificaciones internas
- Agente ADYU con Gemini Function Calling
- Motor de programación CRON

---

### Sprint 1 — Rediseño del Flujo de Programación
**Fecha:** 30 Abril 2026

**Problema identificado:**
El motor de programación asignaba fechas **automáticamente** (3 días adelante), pero en Seracis la programación la maneja **un área diferente** que coordina con clientes y vigilantes. La automatización rompía el proceso real del negocio.

**Solución implementada:**
Se rediseñó el flujo para que cada área mantenga su rol:

```
SST detecta vencimiento → VitalSync alerta en Odoo
Programación confirma fecha en Odoo (su herramienta natural)
VitalSync detecta confirmación via polling → genera link mágico
```

**Archivos modificados:**
- `models.py` — Nuevo estado `ESPERANDO_PROGRAMACION`
- `event_bus.py` — Nuevos eventos: `SCHEDULING_ALERT_SENT`, `SCHEDULING_CONFIRMED`
- `erp_adapter.py` — `send_scheduling_alert()`, `check_confirmed_exam_date()`, `clear_confirmed_exam_date()`
- `expiration_scanner.py` — Ahora envía alerta a Odoo y pone estado `ESPERANDO_PROGRAMACION`
- `main.py` — Nuevo CRON `poll-confirmaciones` reemplaza motor automático

**Archivos nuevos (módulo Odoo):**
- `odoo14-seracis/addons/vitalsync_exams/models/hr_employee_extend.py`
  - Campo `x_exam_confirmed_date` en `hr.employee`
- `odoo14-seracis/addons/vitalsync_exams/views/hr_employee_views.xml`
  - Vista del campo en formulario de empleado Odoo

**Decisiones de diseño:**
> Solo el área SST usa VitalSync. El área de Programación trabaja en su herramienta natural (Odoo) y VitalSync sincroniza con ellos via polling.

---

### Sprint 2 — Daily Briefing (ADYU Proactivo)
**Fecha:** 5 Mayo 2026

**Objetivo:**
Convertir a ADYU de agente reactivo a proactivo. Cada mañana envía un correo ejecutivo al responsable SST con el análisis del día generado por IA.

**Configuración:**
- Hora de envío: `7:00 AM`
- Destinatario de prueba: `adyuerbetter@gmail.com`
- Canal: Email (SMTP)

**Arquitectura del briefing:**
```
CRON 7AM → collect_briefing_data() → Gemini razona → HTML premium → Email SST
```

**Estructura del correo:**
1. Header con fecha y hora
2. KPI Cards: Compliance %, alertas activas, pendientes
3. Narrativa de ADYU (texto generado por Gemini con prioridades del día)
4. Botones de acceso rápido al Dashboard y al chat de ADYU

**Archivos creados/modificados:**
- `daily_briefing.py` — Módulo nuevo (orquestador del briefing)
- `email_sender.py` — Nueva función `send_briefing_email()`
- `config.py` — Variables: `SST_MANAGER_EMAIL`, `BRIEFING_HOUR`, `BRIEFING_ENABLED`
- `main.py` — Endpoints: `POST /api/cron/daily-briefing`, `GET /api/briefing/preview`
- `agent_tools.py` — Nueva tool: `trigger_daily_briefing_tool`

**Decisiones de diseño:**
> WhatsApp se deja para la siguiente fase (escalamiento por llamadas). En esta iteración solo email para mantener el scope controlado.

---

### Sprint 2.5 — NEXUS Supervisor Edge Cases (Skills Autónomas)
**Fecha:** 5 Mayo 2026

**Objetivo:**
Dotar al Agente Supervisor NEXUS de habilidades avanzadas para manejar casos de borde críticos (Edge Cases) que representan riesgo legal o financiero para Seracis, actuando como un verdadero patrón *OpenClaw*.

**Habilidades implementadas:**
1. **Contradicción Médica Crítica:** Detecta si un empleado recibe un dictamen "APTO" pero tiene restricciones incompatibles con su cargo (ej. "Vigilante" con restricción de "armas"). Frena el caso y escala de inmediato.
2. **Desconexión del Empleado (Ahorro de Costos):** Antes de programar con la IPS, NEXUS verifica silenciosamente con Odoo si el empleado fue despedido o renunció. Si es así, cancela el caso para evitar pagos a la IPS por exámenes innecesarios.
3. **Mismatch de Identidad OCR (Habeas Data):** Si Gemini lee un PDF y detecta que la cédula/nombre no coincide con el caso esperado (error de envío de la IPS), NEXUS descarta el archivo para evitar brechas de confidencialidad y envía un correo In-Reply-To a la IPS exigiendo corrección.

**Archivos modificados:**
- `nexus_supervisor.py` — Se agregaron las fases de detección al ciclo principal.
- `erp_adapter.py` — Nueva función `is_employee_active()` para validación cruzada.

---

## 🔮 Lo Que Sigue (Roadmap)

### Sprint 3 — NEXUS v5 (Agente Híbrido con Memoria)
**Fecha:** 7 Mayo 2026

**Objetivo:**
Evolucionar a NEXUS de un motor de reglas estático a un Agente Híbrido. Las reglas determinísticas manejan lo rutinario (SLA, Inactivos), mientras que Gemini entra en juego para razonamiento complejo y semántico, respaldado por una Memoria Episódica para aprender del Analista.

**Habilidades implementadas (Capa IA):**
1. **Inteligencia Documental (OCR Médico):** Lectura robusta de PDFs médicos enviados por IPS o descargados vía RPA.
2. **Análisis Semántico de Restricciones:** Evalúa si las "restricciones" médicas (ej. "no levantar más de 20kg") chocan con el "cargo" (ej. "operador logístico"), más allá de keywords simples.
3. **Detección de Patrones Sistémicos:** Observa todos los casos activos para detectar anomalías globales (ej. cuellos de botella geográficos o demoras repetidas de una IPS específica).
4. **Evaluación de Excepciones (Reasoning):** Ante anomalías raras, NEXUS razona una solución y solicita "Autorización" al Analista SST antes de actuar.
5. **Memoria Episódica:** Guarda el resultado de sus acciones y el feedback del humano para ajustar su nivel de confianza y no repetir errores.

**Archivos creados/modificados:**
- `nexus_ai.py` — [NUEVO] Módulo dedicado a prompts y llamadas a Gemini 1.5 Flash.
- `nexus_memory.py` — [NUEVO] Gestión de la base de datos de patrones aprendidos.
- `nexus_supervisor.py` — Integración de las fases de IA (semántica, patrones sistémicos, excepciones).
- `models.py` — Nuevas tablas `NexusMemory`, `NexusCycleAction` y nuevo tipo de alerta `AUTORIZACION`.

---

## 🔮 Lo Que Sigue (Roadmap)

### Sprint 4 — Programación Híbrida y Agente de Voz (DAPTA Style)
**Fecha:** 7 Mayo 2026

**Objetivo:**
Integrar un canal universal de llamadas telefónicas inteligentes al motor de decisiones (usando Vapi.ai) y adaptar el flujo para una arquitectura híbrida donde Programación aprueba los turnos de forma asíncrona y los resultados pueden llegar tanto por Email como por un RPA.

**Lo que se construyó:**
- **Agente de Voz (`services/voice_agent.py`):** Un orquestador que usa ElevenLabs + Gemini-2.0-flash para realizar llamadas telefónicas realistas a programadores demorados, vigilantes que no asisten o supervisores para alertas críticas.
- **Flujo de Programación Asíncrono (`api/programacion.py`):** Endpoint para recibir la fecha del equipo de turnos, eliminando el polling y haciendo el sistema event-driven. SLA configurados: WhatsApp (24h) -> Voice Call (48h) -> Alerta (72h).
- **Ingreso de Resultados Agnóstico (`api/ips_rpa.py`):** Endpoint preparado para que un bot RPA envíe PDFs directamente al motor de `doc_analyzer.py` saltándose la bandeja de correo.

---

## 🔮 Lo Que Sigue (Roadmap)

### Sprint 5: Script de RPA (Extracción en IPS)
**Objetivo:** Construir el bot en Python (Playwright/Selenium) o framework RPA para entrar a la IPS, descargar el PDF y enviarlo por POST a la nueva API construida.

### Sprint 6: Capa de Producción Odoo Avancis
**Objetivo:** Adaptar la integración al Odoo real de producción de Seracis (no el Docker local).

---

## 🔑 Variables de Entorno

| Variable | Descripción | Ejemplo |
|----------|-------------|---------|
| `ODOO_URL` | URL del servidor Odoo | `http://localhost:8069` |
| `ODOO_DB` | Nombre de la BD en Odoo | `seracis_dev` |
| `ODOO_USER` | Usuario Odoo | `admin` |
| `ODOO_PASSWORD` | Contraseña Odoo | `admin` |
| `GEMINI_API_KEY` | API Key de Google AI Studio | `AIzaSy...` |
| `SMTP_SERVER` | Servidor SMTP saliente | `smtp.gmail.com` |
| `SMTP_PORT` | Puerto SMTP | `587` |
| `SMTP_USER` | Correo remitente | `notificaciones@seracis.local` |
| `SMTP_PASSWORD` | App password SMTP | `xxxx xxxx xxxx xxxx` |
| `IPS_EMAIL` | Correo de la IPS aliada | `programacion@ips.com` |
| `SST_MANAGER_EMAIL` | Correo del responsable SST | `adyuerbetter@gmail.com` |
| `BRIEFING_HOUR` | Hora del Daily Briefing | `7` |
| `BASE_URL` | URL pública del servidor | `http://localhost:8000` |

---

## 📌 Notas Técnicas

### Sobre SQLite
La BD es SQLite (`sst_demo.db`). Para producción se recomendaría migrar a PostgreSQL. Por ahora es suficiente para el MVP.

### Sobre el Agente ADYU
ADYU usa **Gemini Function Calling** (no RAG, no embeddings). El agente recibe las tools disponibles, Gemini decide cuáles invocar, el código las ejecuta y devuelve los resultados a Gemini para que redacte la respuesta final. Máximo 3 iteraciones por mensaje.

### Sobre Odoo
La integración usa **XML-RPC** (protocolo nativo de Odoo). No se modificó la BD de Odoo directamente — todo va a través de `odoo.execute_kw()`. El módulo `vitalsync_exams` agrega el campo `x_exam_confirmed_date` a `hr.employee` para el flujo de confirmación de Programación.

---

*Documento actualizado automáticamente durante el desarrollo. Última actualización: 7 Mayo 2026.*
