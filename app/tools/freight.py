import logging

from app.config import Settings
from app.models import MarketLane, MarketResult
from app.tools._http import ProviderError, request_json

logger = logging.getLogger("trip_agent.freight")

LANE_LIST_KEYS = ("lanes", "data", "top_lanes", "topLanes", "results", "items")


def _city_code(value: str | None) -> str | None:
    if not value:
        return None
    letters = "".join(ch for ch in value.upper() if ch.isalpha())
    if len(letters) < 3:
        return None
    return letters[:3]


def _lane_dicts(payload: object) -> list[dict]:
    if isinstance(payload, list):
        candidates = payload
    elif isinstance(payload, dict):
        candidates = []
        for key in LANE_LIST_KEYS:
            value = payload.get(key)
            if isinstance(value, list):
                candidates = value
                break
    else:
        return []
    return [item for item in candidates if isinstance(item, dict)]


def _to_lane(item: dict) -> MarketLane | None:
    origin = item.get("origin") or item.get("from") or item.get("origin_city")
    destination = item.get("destination") or item.get("dest") or item.get("destination_city")
    rate = item.get("rate") or item.get("rate_per_mile") or item.get("spot_rate")
    change = item.get("change_7d") or item.get("change") or item.get("trend")
    try:
        rate_value = float(rate) if rate is not None else None
    except (TypeError, ValueError):
        rate_value = None
    if not origin and not destination and rate_value is None:
        return None
    return MarketLane(
        origin=str(origin) if origin else None,
        destination=str(destination) if destination else None,
        rate_per_mile=rate_value,
        change_7d=str(change) if change is not None else None,
    )


def _match_lane(
    lanes: list[MarketLane],
    origin_city: str | None,
    destination_city: str | None,
) -> MarketLane | None:
    origin_code = _city_code(origin_city)
    destination_code = _city_code(destination_city)
    if not origin_code or not destination_code:
        return None
    for lane in lanes:
        if lane.rate_per_mile is None:
            continue
        if _city_code(lane.origin) == origin_code and _city_code(lane.destination) == destination_code:
            return lane
    return None


def _headers(settings: Settings) -> dict:
    return {
        "Authorization": f"Bearer {settings.freight_datawatch_api_key}",
        "User-Agent": "trip-agent/0.1",
        "Accept": "application/json",
    }


async def market_snapshot(
    origin_city: str | None,
    origin_state: str | None,
    destination_city: str | None,
    destination_state: str | None,
    settings: Settings,
) -> MarketResult:
    if not settings.freight_datawatch_api_key:
        logger.warning("Freight: API key not configured")
        return MarketResult(error="FREIGHT_DATAWATCH_API_KEY no está configurada")

    base = settings.freight_datawatch_base_url.rstrip("/")
    headers = _headers(settings)
    result = MarketResult(available=True, coverage="national")
    errors: list[str] = []

    try:
        payload = await request_json(
            "GET",
            f"{base}/market/summary",
            headers=headers,
            timeout=settings.http_timeout_seconds,
        )
        summary = payload.get("summary") if isinstance(payload, dict) else None
        if isinstance(summary, dict):
            result.headline = summary.get("headline")
            takeaways = summary.get("keyTakeaways")
            if isinstance(takeaways, list):
                result.takeaways = [str(item) for item in takeaways[:5]]
            result.sentiment = summary.get("sentimentLabel")
        result.updated_at = payload.get("lastUpdated") if isinstance(payload, dict) else None
    except ProviderError as exc:
        errors.append(f"market summary: {exc}")

    lanes: list[MarketLane] = []
    try:
        lanes_payload = await request_json(
            "GET",
            f"{base}/lanes",
            headers=headers,
            timeout=settings.http_timeout_seconds,
        )
        for item in _lane_dicts(lanes_payload):
            lane = _to_lane(item)
            if lane:
                lanes.append(lane)
    except ProviderError as exc:
        errors.append(f"lanes: {exc}")

    matched = _match_lane(lanes, origin_city, destination_city)
    if matched and matched.rate_per_mile is not None:
        result.matched_lane = matched
        result.reference_rate_per_mile = matched.rate_per_mile
        result.coverage = "lane"

    if errors:
        logger.warning("Freight: %d error(s): %s", len(errors), "; ".join(errors))

    if not result.headline and not result.takeaways and result.reference_rate_per_mile is None:
        result.available = False
        result.coverage = "unavailable"
        result.error = "; ".join(errors) or "No hay datos de mercado disponibles"

    return result
