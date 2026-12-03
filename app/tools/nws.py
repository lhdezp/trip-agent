import asyncio
import logging

from app.config import Settings
from app.models import Coordinates, WeatherAlert, WeatherResult
from app.tools._http import ProviderError, request_json

logger = logging.getLogger("trip_agent.nws")

NWS_URL = "https://api.weather.gov/alerts/active"
SEVERITY_RANK = {"Extreme": 0, "Severe": 1, "Moderate": 2, "Minor": 3, "Unknown": 4}
MAX_ALERTS = 8
MAX_CONCURRENT_POINTS = 4


def _headers(settings: Settings) -> dict:
    return {
        "User-Agent": settings.nws_user_agent,
        "Accept": "application/geo+json",
    }


async def _point_alerts(
    point: Coordinates,
    label: str,
    settings: Settings,
    semaphore: asyncio.Semaphore,
) -> tuple[str, list, str | None]:
    async with semaphore:
        try:
            payload = await request_json(
                "GET",
                NWS_URL,
                params={"point": f"{point.lat},{point.lon}"},
                headers=_headers(settings),
                timeout=settings.http_timeout_seconds,
            )
        except ProviderError as exc:
            return label, [], str(exc)
    return label, payload.get("features") or [], None


async def active_alerts(
    points: list[Coordinates],
    labels: list[str],
    coverage: str,
    settings: Settings,
) -> WeatherResult:
    if not points:
        logger.warning("NWS: no points available to check")
        return WeatherResult(coverage="unavailable", error="No hay puntos disponibles para verificar")

    collected: dict[str, WeatherAlert] = {}
    errors: list[str] = []
    checked = 0

    semaphore = asyncio.Semaphore(MAX_CONCURRENT_POINTS)
    results = await asyncio.gather(
        *(
            _point_alerts(
                point,
                labels[index] if index < len(labels) else f"point {index + 1}",
                settings,
                semaphore,
            )
            for index, point in enumerate(points)
        )
    )

    for label, features, error in results:
        if error is not None:
            errors.append(f"{label}: {error}")
            continue
        checked += 1
        for feature in features:
            properties = (feature or {}).get("properties") or {}
            alert_id = str(properties.get("id") or properties.get("event") or "")
            if not alert_id:
                continue
            description = properties.get("description")
            if description and len(description) > 500:
                description = description[:500].rstrip() + "..."
            existing = collected.get(alert_id)
            if existing:
                if label not in existing.matched_points:
                    existing.matched_points.append(label)
                continue
            collected[alert_id] = WeatherAlert(
                event=str(properties.get("event") or "Weather alert"),
                severity=properties.get("severity"),
                area=properties.get("areaDesc"),
                effective=properties.get("effective"),
                expires=properties.get("expires") or properties.get("ends"),
                description=description,
                matched_points=[label],
            )

    alerts = sorted(
        collected.values(),
        key=lambda alert: SEVERITY_RANK.get(alert.severity or "Unknown", 4),
    )[:MAX_ALERTS]

    if errors:
        logger.warning("NWS: %d point error(s), %d checked: %s", len(errors), checked, "; ".join(errors[:3]))
    if alerts:
        logger.info("NWS: %d active alert(s)", len(alerts))

    return WeatherResult(
        alerts=alerts,
        points_checked=checked,
        coverage=coverage,  # type: ignore[arg-type]
        error="; ".join(errors) if errors and checked == 0 else None,
    )
