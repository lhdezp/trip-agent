from datetime import datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.config import get_settings
from app.models import AnalysisResponse, GeocodedLocation, LoadData, PriceLevel, RouteSegment, Stop

LIGHT = {"green": "🟢", "yellow": "🟡", "red": "🔴", "unknown": "⚪"}

LEVEL_LABELS = {
    "green": "Empieza aquí",
    "yellow": "Buen precio",
    "red": "No bajes de aquí",
}

COVERAGE_LABELS = {
    "state": "estado",
    "padd": "PADD",
    "national": "nacional",
    "lane": "lane",
    "unavailable": "no disponible",
}

WEIGHT_LABELS = {
    "light": "liviano",
    "normal": "normal",
    "heavy": "pesado",
    "unknown": "desconocido",
}

TRANSIT_BASIS_LABELS = {
    "road": "ruta",
    "estimated": "estimado",
    "unavailable": "n/d",
}

SOURCE_LABELS = {
    "input": "entrada",
    "gemini-extraction": "Gemini (extracción)",
    "gemini-analysis": "Gemini (análisis)",
    "geoapify-geocoding": "Geoapify (geocodificación)",
    "geoapify-routing": "Geoapify (ruteo)",
    "eia": "EIA (diésel)",
    "freight-data-watch": "Freight Data Watch (mercado)",
    "nws": "NWS (clima)",
}

# Primary IANA zone per US state. States that span several zones use their
# dominant zone; the ETA is an estimate, so this is precise enough.
STATE_ZONES = {
    "CT": "America/New_York",
    "DE": "America/New_York",
    "DC": "America/New_York",
    "FL": "America/New_York",
    "GA": "America/New_York",
    "IN": "America/Indiana/Indianapolis",
    "KY": "America/New_York",
    "ME": "America/New_York",
    "MD": "America/New_York",
    "MA": "America/New_York",
    "MI": "America/Detroit",
    "NH": "America/New_York",
    "NJ": "America/New_York",
    "NY": "America/New_York",
    "NC": "America/New_York",
    "OH": "America/New_York",
    "PA": "America/New_York",
    "RI": "America/New_York",
    "SC": "America/New_York",
    "VT": "America/New_York",
    "VA": "America/New_York",
    "WV": "America/New_York",
    "AL": "America/Chicago",
    "AR": "America/Chicago",
    "IL": "America/Chicago",
    "IA": "America/Chicago",
    "KS": "America/Chicago",
    "LA": "America/Chicago",
    "MN": "America/Chicago",
    "MS": "America/Chicago",
    "MO": "America/Chicago",
    "NE": "America/Chicago",
    "ND": "America/Chicago",
    "OK": "America/Chicago",
    "SD": "America/Chicago",
    "TN": "America/Chicago",
    "TX": "America/Chicago",
    "WI": "America/Chicago",
    "AZ": "America/Phoenix",
    "CO": "America/Denver",
    "ID": "America/Boise",
    "MT": "America/Denver",
    "NM": "America/Denver",
    "UT": "America/Denver",
    "WY": "America/Denver",
    "CA": "America/Los_Angeles",
    "NV": "America/Los_Angeles",
    "OR": "America/Los_Angeles",
    "WA": "America/Los_Angeles",
    "AK": "America/Anchorage",
    "HI": "Pacific/Honolulu",
}

WEEKDAYS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")
MONTHS = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")

# Share of the asking price the driver keeps as margin.
PROFIT_SHARE = 0.30


def _money(value: float | None) -> str:
    if value is None:
        return "n/d"
    return f"${value:,.2f}"


def _num(value: float | None, unit: str = "") -> str:
    if value is None:
        return "n/d"
    suffix = f" {unit}" if unit else ""
    return f"{value:,.1f}{suffix}"


def _miles(value: float | None) -> str:
    if value is None:
        return "n/d"
    return f"{value:,.0f}"


def _clip(value: str | None, limit: int = 160) -> str:
    if not value:
        return "n/d"
    text = " ".join(value.split())
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def _stop_place(stop: Stop | None) -> str:
    if stop is None:
        return "n/d"
    place = ", ".join(part for part in (stop.city, stop.state) if part)
    return place or stop.zip or "n/d"


def _pickup_stop(load: LoadData) -> Stop | None:
    return next((stop for stop in load.stops if stop.type == "pickup" and (stop.city or stop.zip)), None)


def _delivery_stop(load: LoadData) -> Stop | None:
    return next(
        (stop for stop in reversed(load.stops) if stop.type == "delivery" and (stop.city or stop.zip)),
        None,
    )


def _location_label(location: GeocodedLocation | None, fallback: str | None) -> str:
    if location is not None:
        place = ", ".join(part for part in (location.city, location.state) if part)
        if place:
            return place
    if fallback:
        return fallback
    if location is not None and location.lat is not None and location.lon is not None:
        return f"{location.lat:.4f}, {location.lon:.4f}"
    return "n/d"


def _segment_hours(segment: RouteSegment | None, average_speed_mph: float) -> float | None:
    if segment is None:
        return None
    if segment.duration_seconds:
        return segment.duration_seconds / 3600
    if segment.distance_miles:
        return segment.distance_miles / average_speed_mph
    return None


def _zone_for_state(state: str | None) -> tzinfo:
    key = STATE_ZONES.get((state or "").strip().upper())
    if key:
        try:
            return ZoneInfo(key)
        except ZoneInfoNotFoundError:
            pass
    return timezone.utc


def _eta(now: datetime, hours: float | None, state: str | None) -> str:
    if hours is None:
        return "n/d"
    local = (now + timedelta(hours=hours)).astimezone(_zone_for_state(state))
    stamp = f"{WEEKDAYS[local.weekday()]} {local.day} {MONTHS[local.month - 1]}, {local:%H:%M}"
    suffix = local.strftime("%Z")
    return f"{stamp} {suffix}" if suffix else stamp


def _price_line(label: str, level: PriceLevel | None) -> str:
    if level is None or level.total_price is None:
        return f"{LIGHT[label]} {LEVEL_LABELS[label]}: n/d"
    parts = [_money(level.total_price)]
    if level.rate_per_total_mile is not None:
        parts.append(f"{_money(level.rate_per_total_mile)}/mi")
    if level.rate_per_loaded_mile is not None:
        parts.append(f"{_money(level.rate_per_loaded_mile)}/mi cargado")
    parts.append(f"ganancia 30% {_money(round(level.total_price * PROFIT_SHARE, 2))}")
    return f"{LIGHT[label]} {LEVEL_LABELS[label]}: " + " · ".join(parts)


def _rates_label(rates: tuple[float, float, float]) -> str:
    return " / ".join(f"{value:.2f}" for value in rates)


def _extras_line(response: AnalysisResponse) -> str:
    calc = response.calculations
    parts: list[str] = []
    if calc.extra_stops:
        parts.append(
            f"{calc.extra_stops} parada(s) extra {_money(calc.extra_stops_cost)}"
        )
    if calc.liftgate_cost:
        parts.append(f"liftgate {_money(calc.liftgate_cost)}")
    if not parts:
        return "Extras: ninguno"
    return "Extras: " + " · ".join(parts) + f" · total {_money(calc.accessorial_total)}"


def _diesel_line(response: AnalysisResponse) -> str:
    fuel = response.fuel
    if fuel.used_price_per_gallon is None:
        return "Diésel: n/d"
    coverage = COVERAGE_LABELS.get(fuel.used_coverage, fuel.used_coverage)
    period = f", semana del {fuel.used_period}" if fuel.used_period else ""
    return (
        f"Diésel {_money(fuel.used_price_per_gallon)}/gal ({coverage}{period}) · "
        f"{_num(response.calculations.fuel_gallons, 'gal')} · "
        f"{_money(response.calculations.fuel_cost)}"
    )


def _market_line(response: AnalysisResponse) -> str:
    market = response.market
    if not market.available:
        return "n/d"
    coverage = COVERAGE_LABELS.get(market.coverage, market.coverage)
    parts = [f"cobertura {coverage}"]
    if market.reference_rate_per_mile is not None:
        parts.insert(0, f"referencia {_money(market.reference_rate_per_mile)}/mi")
    if market.matched_lane and market.matched_lane.rate_per_mile is not None:
        lane = " → ".join(
            value
            for value in (market.matched_lane.origin, market.matched_lane.destination)
            if value
        )
        if lane:
            parts.append(f"lane {lane} {_money(market.matched_lane.rate_per_mile)}/mi")
    if market.headline:
        parts.append(_clip(market.headline, 120))
    if market.updated_at:
        parts.append(f"actualizado {market.updated_at}")
    return " · ".join(parts)


def _tolls_line(response: AnalysisResponse) -> str:
    toll_present = response.calculations.toll_present
    if toll_present is True:
        return "Peajes: presente (monto no disponible)"
    if toll_present is False:
        return "Peajes: ninguno reportado"
    return "Peajes: n/d"


def _weight_line(response: AnalysisResponse) -> str:
    load = response.load
    calc = response.calculations
    weight = f"{load.weight_lbs:,.0f} lb" if load.weight_lbs is not None else "n/d"
    if calc.transit_hours is None:
        transit = "n/d"
    else:
        basis = TRANSIT_BASIS_LABELS.get(calc.transit_hours_basis, calc.transit_hours_basis)
        transit = f"{calc.transit_hours:.1f} h ({basis})"
    return (
        f"Peso {weight} ({WEIGHT_LABELS.get(calc.weight_class, calc.weight_class)}) · "
        f"Tránsito cargado {transit}"
    )


def _loaded_cost_line(response: AnalysisResponse) -> str:
    calc = response.calculations
    if calc.cost_floor is None or not calc.loaded_miles:
        return "Costo por milla cargada: n/d"
    return f"Costo por milla cargada: {_money(calc.cost_floor / calc.loaded_miles)}"


def _full_route_link(response: AnalysisResponse) -> str | None:
    points = [
        (location.lat, location.lon)
        for location in response.geocoding
        if location.lat is not None and location.lon is not None
    ]
    if len(points) < 2:
        return None
    origin, destination = points[0], points[-1]
    url = (
        "https://www.google.com/maps/dir/?api=1"
        f"&origin={origin[0]},{origin[1]}"
        f"&destination={destination[0]},{destination[1]}"
        "&travelmode=driving"
    )
    waypoints = points[1:-1]
    if waypoints:
        url += "&waypoints=" + "|".join(f"{lat},{lon}" for lat, lon in waypoints)
    return url


def render_text(
    response: AnalysisResponse,
    *,
    now: datetime | None = None,
    current_text: str | None = None,
    price_rates: tuple[float, float, float] | None = None,
) -> str:
    settings = get_settings()
    now = now or datetime.now(timezone.utc)
    load = response.load
    calc = response.calculations
    negotiation = response.negotiation

    pickup = _pickup_stop(load)
    delivery = _delivery_stop(load)
    current = response.geocoding[0] if response.geocoding else None
    origin = response.geocoding[1] if len(response.geocoding) > 1 else None

    route_label = (
        f"{_stop_place(pickup)} → {_stop_place(delivery)}" if pickup and delivery else "Ruta n/d"
    )
    lines: list[str] = [f"🚚 {route_label}"]
    if load.post_id or load.broker:
        lines.append(" · ".join(part for part in (load.post_id, load.broker) if part))

    deadhead = response.routes.deadhead
    deadhead_hours = _segment_hours(deadhead, settings.average_speed_mph)
    deadhead_time = f"~{deadhead_hours:.1f} h" if deadhead_hours is not None else "n/d"
    eta_state = origin.state if origin and origin.state else (pickup.state if pickup else None)
    lines += [
        "",
        "⏱ HASTA LA CARGA",
        f"Actual: {_location_label(current, current_text)} → Recogida: {_stop_place(pickup)}",
        f"Vacío: {_miles(deadhead.distance_miles)} mi · {deadhead_time}",
        f"Llegada estimada: {_eta(now, deadhead_hours, eta_state)}",
    ]

    rates = price_rates or (
        settings.green_rate,
        settings.yellow_rate,
        settings.red_rate,
    )
    total_line = (
        f"Total: {_miles(calc.total_miles)} mi "
        f"(cargado {_miles(calc.loaded_miles)} + vacío {_miles(calc.deadhead_miles)})"
    )
    lines += [
        "",
        f"💵 PRECIOS POSIBLES (tus rates: {_rates_label(rates)})",
        total_line,
        _price_line("green", negotiation.green),
        _price_line("yellow", negotiation.yellow),
        _price_line("red", negotiation.red),
    ]

    lines += [
        "",
        "📊 ANÁLISIS DE CARGA",
        _diesel_line(response),
        _extras_line(response),
        _tolls_line(response),
        _weight_line(response),
        _loaded_cost_line(response),
    ]

    lines += ["", "🗣 QUÉ DECIR AL BROKER"]
    if negotiation.broker_phrases:
        lines += [f'• "{_clip(phrase, 220)}"' for phrase in negotiation.broker_phrases[:5]]
    else:
        lines.append("Sin frases disponibles.")

    lines += ["", "🌦 CLIMA Y TRÁFICO"]
    weather_alerts = response.weather.alerts[:4]
    if weather_alerts:
        for alert in weather_alerts:
            line = f"• {alert.event} ({alert.severity or 'n/d'})"
            if alert.area:
                line += f" — {_clip(alert.area, 90)}"
            if alert.expires:
                line += f", hasta {alert.expires}"
            lines.append(line)
    else:
        lines.append("Sin alertas activas en la ruta.")
    if response.weather.note:
        lines.append(f"Nota: {_clip(response.weather.note, 220)}")
    if response.routes.traffic_link:
        lines.append(f"Tráfico en vivo: {response.routes.traffic_link}")
    full_route_link = _full_route_link(response)
    if full_route_link:
        lines.append(f"Ruta completa: {full_route_link}")

    lines += ["", "📈 MERCADO (solo referencia, no entra en el cálculo)", _market_line(response)]

    if response.data_quality.failed_sources:
        failed = ", ".join(
            SOURCE_LABELS.get(source, source) for source in response.data_quality.failed_sources
        )
        lines += ["", f"⚠️ Sin datos de: {failed}"]

    return "\n".join(lines)
