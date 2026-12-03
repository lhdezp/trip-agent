import logging
import math
from urllib.parse import quote

from app.config import Settings
from app.models import Coordinates, GeocodedLocation, LocationInput, RouteSegment
from app.tools._http import ProviderError, request_json

logger = logging.getLogger("trip_agent.geoapify")

GEOCODE_URL = "https://api.geoapify.com/v1/geocode/search"
REVERSE_URL = "https://api.geoapify.com/v1/geocode/reverse"
ROUTING_URL = "https://api.geoapify.com/v1/routing"
EARTH_RADIUS_MILES = 3958.7613
WEATHER_SAMPLE_POINTS = 6


def haversine_miles(a: Coordinates, b: Coordinates) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a.lat, a.lon, b.lat, b.lon))
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * math.asin(math.sqrt(h))


def maps_link(a: Coordinates, b: Coordinates) -> str:
    origin = quote(f"{a.lat},{a.lon}")
    destination = quote(f"{b.lat},{b.lon}")
    return (
        "https://www.google.com/maps/dir/?api=1"
        f"&origin={origin}&destination={destination}&travelmode=driving"
    )


def _as_coordinates(location: GeocodedLocation) -> Coordinates | None:
    if location.lat is None or location.lon is None:
        return None
    return Coordinates(lat=location.lat, lon=location.lon)


async def geocode_text(text: str, settings: Settings, label: str) -> GeocodedLocation:
    if not settings.geoapify_api_key:
        return GeocodedLocation(
            label=label,
            source="unavailable",
            error="GEOAPIFY_API_KEY no está configurada",
        )

    params = {
        "text": text,
        "filter": "countrycode:us",
        "limit": 1,
        "format": "json",
        "apiKey": settings.geoapify_api_key,
    }
    try:
        payload = await request_json(
            "GET",
            GEOCODE_URL,
            params=params,
            timeout=settings.http_timeout_seconds,
        )
    except ProviderError as exc:
        logger.warning("Geoapify geocode '%s' failed: %s", text, exc)
        return GeocodedLocation(label=label, source="unavailable", error=str(exc))

    results = payload.get("results") or []
    if not results:
        logger.warning("Geoapify geocode '%s' returned no results", text)
        return GeocodedLocation(
            label=label,
            source="unavailable",
            error=f"Geoapify no pudo resolver '{text}'",
        )

    item = results[0]
    rank = item.get("rank") or {}
    confidence = rank.get("confidence")
    return GeocodedLocation(
        label=label,
        lat=item.get("lat"),
        lon=item.get("lon"),
        city=item.get("city"),
        state=item.get("state_code") or item.get("state"),
        postcode=item.get("postcode"),
        confidence=float(confidence) if isinstance(confidence, (int, float)) else None,
        source="geoapify",
    )


async def reverse_geocode(location: GeocodedLocation, settings: Settings) -> GeocodedLocation:
    """Fill city/state/postcode for a coordinate shared by the user.

    Best effort: on any provider problem the original location is returned, so
    the analysis still runs with the coordinates the user sent.
    """
    if location.lat is None or location.lon is None or not settings.geoapify_api_key:
        return location

    params = {
        "lat": location.lat,
        "lon": location.lon,
        "limit": 1,
        "format": "json",
        "apiKey": settings.geoapify_api_key,
    }
    try:
        payload = await request_json(
            "GET",
            REVERSE_URL,
            params=params,
            timeout=settings.http_timeout_seconds,
        )
    except ProviderError as exc:
        logger.warning("Geoapify reverse geocode failed: %s", exc)
        return location

    results = payload.get("results") or []
    if not results:
        logger.warning(
            "Geoapify reverse geocode returned no results for %s,%s",
            location.lat,
            location.lon,
        )
        return location

    item = results[0]
    return location.model_copy(
        update={
            "city": item.get("city") or location.city,
            "state": item.get("state_code") or item.get("state") or location.state,
            "postcode": item.get("postcode") or location.postcode,
        }
    )


async def geocode_input(location: LocationInput, settings: Settings, label: str) -> GeocodedLocation:
    if location.lat is not None and location.lon is not None:
        provided = GeocodedLocation(
            label=label,
            lat=location.lat,
            lon=location.lon,
            source="provided",
        )
        return await reverse_geocode(provided, settings)
    if not location.text:
        return GeocodedLocation(
            label=label,
            source="unavailable",
            error="No se proporcionaron coordenadas ni texto de ubicación",
        )
    return await geocode_text(location.text, settings, label)


def _as_point(item: object) -> Coordinates | None:
    """Normalize a single coordinate into lat/lon.

    Handles the shapes Geoapify may return: a ``{"lon":..,"lat":..}`` dict, a
    ``[lon, lat]`` list, or a ``(lon, lat)`` tuple.
    """
    if isinstance(item, dict):
        lon = item.get("lon")
        lat = item.get("lat")
        if isinstance(lon, (int, float)) and isinstance(lat, (int, float)):
            return Coordinates(lat=lat, lon=lon)
        return None
    if isinstance(item, (list, tuple)) and len(item) >= 2:
        lon, lat = item[0], item[1]
        if isinstance(lon, (int, float)) and isinstance(lat, (int, float)):
            return Coordinates(lat=lat, lon=lon)
    return None


def _iter_points(geometry: object):
    """Yield individual coordinate points from any supported geometry shape."""
    if isinstance(geometry, dict):
        sequence = geometry.get("coordinates") or []
    else:
        sequence = geometry
    for part in sequence:
        if not part:
            continue
        if isinstance(part, (dict, list, tuple)):
            # part is itself a collection of points -> expand it.
            yield from part
        else:
            yield part


def _sample_points(geometry: object) -> list[Coordinates]:
    if not geometry:
        return []
    # Geoapify's JSON routing format returns a nested array of points; the
    # GeoJSON format returns a dict. Accept both.
    flat: list[Coordinates] = []
    for part in _iter_points(geometry):
        coords = _as_point(part)
        if coords is not None:
            flat.append(coords)
    if len(flat) < 2:
        return flat
    count = min(WEATHER_SAMPLE_POINTS, len(flat))
    if count == len(flat):
        return flat
    indexes = sorted(
        {round(index * (len(flat) - 1) / (count - 1)) for index in range(count)}
    )
    return [flat[index] for index in indexes]


async def road_route(
    origin: GeocodedLocation,
    destination: GeocodedLocation,
    settings: Settings,
    from_label: str,
    to_label: str,
) -> tuple[RouteSegment, list[Coordinates]]:
    a = _as_coordinates(origin)
    b = _as_coordinates(destination)
    if a is None or b is None:
        return (
            RouteSegment(
                from_label=from_label,
                to_label=to_label,
                method="unavailable",
                error="Faltan coordenadas para uno de los extremos de la ruta",
            ),
            [],
        )

    if not settings.geoapify_api_key:
        logger.warning("Geoapify: API key not configured, falling back to Haversine")
        return (
            _haversine_segment(a, b, from_label, to_label, "GEOAPIFY_API_KEY is not configured"),
            [],
        )

    params = {
        "waypoints": f"{a.lat},{a.lon}|{b.lat},{b.lon}",
        "mode": "heavy_truck",
        "units": "imperial",
        "format": "json",
        "traffic": "approximated",
        "apiKey": settings.geoapify_api_key,
    }
    try:
        payload = await request_json(
            "GET",
            ROUTING_URL,
            params=params,
            timeout=settings.http_timeout_seconds,
        )
    except ProviderError as exc:
        logger.warning("Geoapify routing failed, using Haversine: %s", exc)
        return _haversine_segment(a, b, from_label, to_label, str(exc)), []

    results = payload.get("results") or []
    if not results:
        logger.warning("Geoapify returned no route for %s -> %s", from_label, to_label)
        return _haversine_segment(a, b, from_label, to_label, "Geoapify returned no route"), []

    route = results[0]
    distance = route.get("distance")
    duration = route.get("time")
    segment = RouteSegment(
        from_label=from_label,
        to_label=to_label,
        distance_miles=float(distance) if isinstance(distance, (int, float)) else None,
        duration_seconds=float(duration) if isinstance(duration, (int, float)) else None,
        toll=route.get("toll") if isinstance(route.get("toll"), bool) else None,
        method="road",
        provider="geoapify",
    )
    samples = _sample_points(route.get("geometry"))
    logger.info(
        "Geoapify routing %s -> %s: %.1f mi, %s toll, %d sample point(s)",
        from_label,
        to_label,
        segment.distance_miles or 0,
        "with" if segment.toll else "no",
        len(samples),
    )
    return segment, samples


def _haversine_segment(
    a: Coordinates,
    b: Coordinates,
    from_label: str,
    to_label: str,
    reason: str,
) -> RouteSegment:
    return RouteSegment(
        from_label=from_label,
        to_label=to_label,
        distance_miles=round(haversine_miles(a, b), 1),
        method="haversine",
        provider=None,
        error=reason,
    )
