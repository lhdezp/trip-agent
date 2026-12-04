import base64
import json
import logging

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI

from app.config import Settings
from app.models import AnalysisDraft, LoadData
from app.tools._http import ProviderError

logger = logging.getLogger("trip_agent.gemini")

EXTRACTION_PROMPT = """You extract structured load data from screenshots of US load boards.

Rules:
- Extract only what is visible in the images. Never invent, guess or complete values.
- Use null for anything not visible or not readable, and list that field name in missing_fields.
- Include every pickup and delivery stop visible, in order. type must be "pickup" or "delivery".
- state must be the 2-letter US state code when visible.
- window_start and window_end must be ISO 8601 (YYYY-MM-DDTHH:MM:SS) only when a date and time are readable.
  If only free text is readable, leave the ISO fields null and copy the raw text into window_text.
- Numeric fields must contain numbers only (loaded_miles, deadhead_miles, total_miles, weight_lbs,
  pieces, posted_rate, pickup_count, drop_count).
- pickup_count and drop_count must be the total number of stops of each type shown, including
  every extra stop. One pickup plus one delivery is the baseline; anything beyond that is an extra stop.
- posted_rate is the total payout in USD for the load. If only a per-mile rate is shown, leave
  posted_rate null and copy the raw text into notes.
- driver_type must be "solo", "team" or "unknown".
- direct must be true only when the offer explicitly shows DIRECT, otherwise null.
- liftgate and pallet_jack must be true or false only when explicitly shown, otherwise null.
- notes must contain relevant conditions that do not fit other fields (appointment required,
  no-touch freight, hazmat, temperature control, etc.).
- For every numeric field and every stop field you fill, add an item to evidence with the
  field name and the literal text you read it from (for example field "loaded_miles",
  quote "865 mi"). If you cannot quote the source text, leave the value null and list the
  field in missing_fields.
"""

ANALYSIS_SYSTEM_PROMPT = """Eres un analista de cargas para transportistas de camión en EE. UU.

Recibes datos verificados recolectados por otros sistemas: datos de carga extraídos,
resultados de geocodificación, resultados de ruteo, precios de diésel, indicadores de
mercado, alertas de clima y cálculos numéricos que la aplicación ya computó.

Reglas duras:
- Nunca inventes datos de proveedores, ubicaciones, tarifas, alertas de clima o requisitos.
- Nunca cambies ni recalculés los valores numéricos que recibís. Usalos exactamente como vienen.
- Los niveles de precio verde, amarillo y rojo ya fueron computados. No propongas precios distintos.
- Si falta información, decilo y usá el estado "unknown" para ese factor.
- Un factor debe ser "unknown" cuando no hay datos suficientes para evaluarlo.
- Responde en español. Las frases para el broker deben ser frases naturales en español
  que el chofer pueda enviar tal cual.
"""


def _model(settings: Settings) -> ChatGoogleGenerativeAI:
    if not settings.gemini_key:
        logger.warning("Gemini: API key not configured")
        raise ProviderError("GEMINI_API_KEY is not configured")
    return ChatGoogleGenerativeAI(
        model=settings.gemini_model,
        api_key=settings.gemini_key,
        timeout=settings.gemini_timeout_seconds,
        temperature=0.2,
        max_retries=2,
    )


async def _structured(model: ChatGoogleGenerativeAI, schema, messages):
    try:
        logger.info("Gemini: invoking with_structured_output(method=json_schema)")
        return await model.with_structured_output(schema, method="json_schema").ainvoke(messages)
    except Exception:
        logger.warning("Gemini: json_schema failed, falling back to function_calling")
        return await model.with_structured_output(schema, method="function_calling").ainvoke(messages)


async def extract_load(
    images: list[bytes],
    mime_types: list[str],
    settings: Settings,
) -> LoadData:
    model = _model(settings)
    blocks: list[dict] = [{"type": "text", "text": EXTRACTION_PROMPT}]
    for index, data in enumerate(images):
        mime = mime_types[index] if index < len(mime_types) else "image/jpeg"
        blocks.append(
            {
                "type": "image",
                "base64": base64.b64encode(data).decode("ascii"),
                "mime_type": mime,
            }
        )
    result = await _structured(model, LoadData, [HumanMessage(content=blocks)])
    if isinstance(result, LoadData):
        return result
    return LoadData.model_validate(result)


async def draft_analysis(payload: dict, settings: Settings) -> AnalysisDraft:
    model = _model(settings)
    human = HumanMessage(
        content=(
            "Analizá esta carga. Las fuentes de datos están etiquetadas dentro del payload.\n\n"
            + json.dumps(payload, indent=2, default=str)
            + "\n\nInstrucciones:\n"
            "- traffic_light debe evaluar cada factor con los datos disponibles: millas cargadas y en vacío, "
            "precio de diésel y costo de combustible, peajes, categoría de peso, tiempo de tránsito y "
            "factibilidad del turno, paradas extra, requisitos especiales (liftgate, pallet jack, equipo), "
            "condición DIRECT y otros riesgos operativos.\n"
            "- Cada item de traffic_light necesita un motivo corto que refiera a los números provistos.\n"
            "- alerts debe mencionar solo condiciones presentes en los datos (paradas extra, liftgate "
            "requerido, equipo requerido, baja disponibilidad de cargas en la zona de entrega, turno "
            "vencido, riesgo de perder la ventana, requisitos especiales).\n"
            "- negotiation.recommended_level debe ser uno de los niveles computados y ser coherente "
            "con la tarifa ofrecida versus los niveles computados.\n"
            "- negotiation.broker_phrases debe contener de 3 a 5 frases para el broker, cada una como "
            "objeto {en, es}: en es la frase en inglés lista para copiar y es su traducción al español. "
            "Incluí los argumentos numéricos (tarifa por milla total, piso de costo, paradas extra, "
            "liftgate y referencia de mercado como contexto).\n"
            "- Los datos de mercado son solo referencia visual: no cambies ni bases el cálculo de precios en ellos.\n"
            "- recommendation nunca debe ser \"accept\" cuando la tarifa ofrecida está por debajo del nivel rojo.\n"
            "- weather_note debe aclarar si las alertas se pueden vincular a la ruta o si son solo "
            "información de área.\n"
            "- summary debe ser de 2 a 4 frases.\n"
        )
    )
    result = await _structured(
        model,
        AnalysisDraft,
        [SystemMessage(content=ANALYSIS_SYSTEM_PROMPT), human],
    )
    if isinstance(result, AnalysisDraft):
        return result
    return AnalysisDraft.model_validate(result)
