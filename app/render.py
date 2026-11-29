from app.models import AnalysisResponse, LoadData, PriceLevel

LIGHT = {"green": "🟢", "yellow": "🟡", "red": "🔴", "unknown": "⚪"}

STATUS_LABELS = {
    "green": "verde",
    "yellow": "amarillo",
    "red": "rojo",
    "unknown": "desconocido",
}

RECOMMENDATION_LABELS = {
    "accept": "ACEPTAR",
    "negotiate": "NEGOCIAR",
    "reject": "RECHAZAR",
}

FACTORS_LABELS = {
    "Miles": "Millas",
    "Diesel price": "Precio de diésel",
    "Fuel cost": "Costo de combustible",
    "Tolls": "Peajes",
    "Weight": "Peso",
    "Weight class": "Categoría de peso",
    "Transit time": "Tiempo de tránsito",
    "Appointment": "Turno / cita",
    "Market": "Mercado",
    "Liftgate": "Liftgate",
    "Pallet jack": "Pallet jack",
    "Direct": "DIRECT",
    "Team": "Equipo",
    "Weather": "Clima",
    "AI interpretation": "Interpretación IA",
    "Equipment": "Equipo",
    "Driver": "Chofer",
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


def _money(value: float | None) -> str:
    if value is None:
        return "n/d"
    return f"${value:,.2f}"


def _num(value: float | None, unit: str = "") -> str:
    if value is None:
        return "n/d"
    suffix = f" {unit}" if unit else ""
    return f"{value:,.1f}{suffix}"


def _clip(value: str | None, limit: int = 160) -> str:
    if not value:
        return "n/d"
    text = " ".join(value.split())
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def _price_line(level: PriceLevel | None) -> str:
    if level is None:
        return "⚪ n/d"
    return (
        f"{LIGHT[level.label]} {_money(level.total_price)} "
        f"({_money(level.rate_per_total_mile)}/mi total, "
        f"{_money(level.rate_per_loaded_mile)}/mi cargado)"
    )


def _stops(load: LoadData) -> list[str]:
    lines: list[str] = []
    type_labels = {"pickup": "Recogida", "delivery": "Entrega"}
    for stop in load.stops:
        place = ", ".join(part for part in (stop.city, stop.state, stop.zip) if part)
        window = stop.window_text or " - ".join(
            part for part in (stop.window_start, stop.window_end) if part
        )
        line = f"- {type_labels.get(stop.type, stop.type)}: {place or 'n/d'}"
        if window:
            line += f" | {window}"
        if stop.notes:
            line += f" | {_clip(stop.notes, 80)}"
        lines.append(line)
    return lines


def _factor_label(factor: str) -> str:
    return FACTORS_LABELS.get(factor, factor)


def render_text(response: AnalysisResponse) -> str:
    load = response.load
    calc = response.calculations
    fuel = response.fuel
    negotiation = response.negotiation
    quality = response.data_quality

    first = next((stop for stop in load.stops if stop.type == "pickup"), None)
    last = next((stop for stop in reversed(load.stops) if stop.type == "delivery"), None)
    route_label = (
        f"{first.city or '?'}, {first.state or '?'} → "
        f"{last.city or '?'}, {last.state or '?'}"
        if first and last
        else "Ruta n/d"
    )

    lines: list[str] = ["🚚 ANÁLISIS DE CARGA", route_label]
    if load.post_id or load.broker:
        lines.append(" · ".join(part for part in (load.post_id, load.broker) if part))

    lines += ["", "📦 CARGA"]
    lines.append(
        f"Millas: cargado {_num(calc.loaded_miles)} | vacío {_num(calc.deadhead_miles)} "
        f"| total {_num(calc.total_miles)}"
    )
    weight = (
        f"{load.weight_lbs:,.0f} lb" if load.weight_lbs is not None else "n/d"
    )
    driver_labels = {"solo": "solo", "team": "equipo", "unknown": "desconocido"}
    weight_labels = {"light": "liviano", "normal": "normal", "heavy": "pesado", "unknown": "desconocido"}
    lines.append(
        f"Equipo: {load.equipment_type or 'n/d'} | Chofer: {driver_labels.get(load.driver_type, load.driver_type)} "
        f"| Peso: {weight} ({weight_labels.get(calc.weight_class, calc.weight_class)})"
    )
    if load.posted_rate is not None:
        lines.append(
            f"Oferta: {_money(load.posted_rate)} "
            f"({_money(calc.posted_rpm_total)}/mi total, {_money(calc.posted_rpm_loaded)}/mi cargado)"
        )
    else:
        lines.append("Oferta: n/d")
    flags = []
    if load.direct:
        flags.append("DIRECT")
    if load.liftgate:
        flags.append("liftgate")
    if load.pallet_jack:
        flags.append("pallet jack")
    if load.pickup_count or load.drop_count:
        flags.append(f"{load.pickup_count or '?'} recogidas / {load.drop_count or '?'} entregas")
    if flags:
        lines.append("Requisitos: " + ", ".join(flags))
    lines.extend(_stops(load))
    if load.notes:
        lines.append(f"Notas: {_clip(load.notes, 200)}")

    lines += ["", "⛽ COSTOS"]
    coverage_labels = {
        "state": "estado",
        "padd": "PADD",
        "national": "nacional",
        "unavailable": "no disponible",
    }
    diesel = (
        f"{_money(fuel.used_price_per_gallon)}/gal ({coverage_labels.get(fuel.used_coverage, fuel.used_coverage)}"
        + (f", semana del {fuel.used_period}" if fuel.used_period else "")
        + ")"
        if fuel.used_price_per_gallon is not None
        else "n/d"
    )
    lines.append(f"Diésel: {diesel}")
    tolls = (
        "presente (costo no provisto por el proveedor de mapas)"
        if calc.toll_present
        else "ninguno reportado" if calc.toll_present is False else "n/d"
    )
    lines.append(
        f"Combustible: {_money(calc.fuel_cost)} ({_num(calc.fuel_gallons, 'gal')}) | Peajes: {tolls}"
    )
    lines.append(
        f"Piso de costo: {_money(calc.cost_floor)} | Punto de equilibrio: {_money(calc.break_even_rpm_total)}/mi"
    )
    transit_basis = {"road": "ruta", "estimated": "estimado", "unavailable": "no disponible"}
    lines.append(
        f"Margen vs costo: {_money(calc.margin_vs_cost)} | Tránsito: {_num(calc.transit_hours, 'h')} "
        f"({transit_basis.get(calc.transit_hours_basis, calc.transit_hours_basis)})"
    )

    basis_labels = {
        "market-anchored": "anclado a mercado",
        "cost-based heuristic": "heurística de costos",
    }
    lines += ["", f"💵 NEGOCIACIÓN ({basis_labels.get(negotiation.basis, negotiation.basis)})"]
    lines.append(_price_line(negotiation.green))
    lines.append(_price_line(negotiation.yellow))
    lines.append(_price_line(negotiation.red))
    lines.append(f"Pedir: {_money(negotiation.recommended_ask)}")
    for reason in negotiation.rationale[:4]:
        lines.append(f"- {_clip(reason, 180)}")
    if negotiation.broker_phrases:
        lines.append("Frases para broker:")
        for phrase in negotiation.broker_phrases[:5]:
            lines.append(f'• "{_clip(phrase, 220)}"')

    lines += ["", "🚦 SEMÁFORO"]
    for item in response.traffic_light[:10]:
        lines.append(
            f"{LIGHT.get(item.status, '⚪')} {_factor_label(item.factor)}: {_clip(item.reason, 170)}"
        )

    if response.alerts:
        lines += ["", "⚠️ ALERTAS"]
        for alert in response.alerts[:6]:
            lines.append(f"- {_clip(alert, 180)}")

    lines += ["", "🌦 CLIMA Y TRÁFICO"]
    if response.weather.alerts:
        for alert in response.weather.alerts[:4]:
            lines.append(
                f"- {alert.event} ({alert.severity or 'desconocido'}) "
                f"{_clip(alert.area, 90)}"
                + (f" hasta {alert.expires}" if alert.expires else "")
            )
    else:
        lines.append("No hay alertas activas en los puntos verificados.")
    lines.append(f"Nota: {_clip(response.weather.note, 220)}")
    if response.weather.traffic_link:
        lines.append(f"Tráfico en vivo: {response.weather.traffic_link}")

    if response.risks:
        lines += ["", "🧩 RIESGOS"]
        for risk in response.risks[:5]:
            lines.append(f"- {_clip(risk, 180)}")

    lines += ["", "📊 CALIDAD DE DATOS"]
    failed = ", ".join(SOURCE_LABELS.get(s, s) for s in quality.failed_sources) or "ninguna"
    lines.append("Fuentes fallidas: " + failed)
    if quality.missing_data:
        lines.append("Faltantes: " + _clip("; ".join(quality.missing_data), 300))
    if quality.approximations:
        lines.append("Aproximados: " + _clip("; ".join(quality.approximations), 300))
    if quality.coverage_notes:
        lines.append("Cobertura: " + _clip("; ".join(quality.coverage_notes), 300))

    lines += ["", f"✅ RECOMENDACIÓN: {RECOMMENDATION_LABELS.get(response.recommendation, response.recommendation.upper())}"]
    lines.append(_clip(response.summary, 600))

    return "\n".join(lines)
