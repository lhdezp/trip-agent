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
- posted_rate is the total payout in USD for the load. If only a per-mile rate is shown, leave
  posted_rate null and copy the raw text into notes.
- driver_type must be "solo", "team" or "unknown".
- direct must be true only when the offer explicitly shows DIRECT, otherwise null.
- liftgate and pallet_jack must be true or false only when explicitly shown, otherwise null.
- notes must contain relevant conditions that do not fit other fields (appointment required,
  no-touch freight, hazmat, temperature control, etc.).
"""

ANALYSIS_SYSTEM_PROMPT = """You are a load analyst for US truckload carriers.

You receive verified data collected by other systems: extracted load data, geocoding results,
routing results, diesel prices, market indicators, weather alerts and numeric calculations
computed by the application.

Hard rules:
- Never invent provider data, locations, rates, weather alerts or requirements.
- Never change or recalculate the numeric values you receive. Use them exactly as provided.
- The green, yellow and red price levels are already computed. Do not propose different prices.
- If information is missing, say so and use status "unknown" for that factor.
- A factor must be "unknown" when there is not enough data to evaluate it.
- Respond in English. Broker phrases must be natural English sentences a driver can send as-is.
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
            "Analyze this load. Data sources are labeled inside the payload.\n\n"
            + json.dumps(payload, indent=2, default=str)
            + "\n\nInstructions:\n"
            "- traffic_light must evaluate each factor with available data: loaded and deadhead miles, "
            "diesel price and fuel cost, tolls, weight class, transit time and appointment feasibility, "
            "market conditions at delivery, special requirements (liftgate, pallet jack, team), DIRECT "
            "condition and other operational risks.\n"
            "- Every traffic_light item needs a short reason that references the provided numbers.\n"
            "- alerts must only mention conditions present in the data (TEAM required, low load "
            "availability in the delivery area, expired appointment, risk of missing the window, "
            "special requirements).\n"
            "- negotiation.recommended_level must be one of the computed levels and must be consistent "
            "with the posted rate versus the computed levels.\n"
            "- negotiation.broker_phrases must contain 3 to 5 English sentences with the numeric "
            "arguments (rate per total mile, cost floor, market reference when available).\n"
            "- recommendation must never be \"accept\" when the posted rate is below the red level.\n"
            "- weather_note must say whether alerts can be tied to the route or are only area "
            "information.\n"
            "- summary must be 2 to 4 sentences.\n"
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
