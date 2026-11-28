from app.models import AnalysisResponse, LoadData, PriceLevel

LIGHT = {"green": "🟢", "yellow": "🟡", "red": "🔴", "unknown": "⚪"}


def _money(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"${value:,.2f}"


def _num(value: float | None, unit: str = "") -> str:
    if value is None:
        return "n/a"
    suffix = f" {unit}" if unit else ""
    return f"{value:,.1f}{suffix}"


def _clip(value: str | None, limit: int = 160) -> str:
    if not value:
        return "n/a"
    text = " ".join(value.split())
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def _price_line(level: PriceLevel | None) -> str:
    if level is None:
        return "⚪ n/a"
    return (
        f"{LIGHT[level.label]} {_money(level.total_price)} "
        f"({_money(level.rate_per_total_mile)}/total mi, "
        f"{_money(level.rate_per_loaded_mile)}/loaded mi)"
    )


def _stops(load: LoadData) -> list[str]:
    lines: list[str] = []
    for stop in load.stops:
        place = ", ".join(part for part in (stop.city, stop.state, stop.zip) if part)
        window = stop.window_text or " - ".join(
            part for part in (stop.window_start, stop.window_end) if part
        )
        line = f"- {stop.type.title()}: {place or 'n/a'}"
        if window:
            line += f" | {window}"
        if stop.notes:
            line += f" | {_clip(stop.notes, 80)}"
        lines.append(line)
    return lines


def render_text(response: AnalysisResponse) -> str:
    load = response.load
    calc = response.calculations
    fuel = response.fuel
    negotiation = response.negotiation
    quality = response.data_quality

    first = next((stop for stop in load.stops if stop.type == "pickup"), None)
    last = next((stop for stop in reversed(load.stops) if stop.type == "delivery"), None)
    route_label = (
        f"{first.city or '?'}, {first.state or '?'} -> "
        f"{last.city or '?'}, {last.state or '?'}"
        if first and last
        else "Route n/a"
    )

    lines: list[str] = ["🚚 LOAD ANALYSIS", route_label]
    if load.post_id or load.broker:
        lines.append(" · ".join(part for part in (load.post_id, load.broker) if part))

    lines += ["", "📦 LOAD"]
    lines.append(
        f"Miles: loaded {_num(calc.loaded_miles)} | deadhead {_num(calc.deadhead_miles)} "
        f"| total {_num(calc.total_miles)}"
    )
    weight = (
        f"{load.weight_lbs:,.0f} lb" if load.weight_lbs is not None else "n/a"
    )
    lines.append(
        f"Equipment: {load.equipment_type or 'n/a'} | Driver: {load.driver_type} "
        f"| Weight: {weight} ({calc.weight_class})"
    )
    if load.posted_rate is not None:
        lines.append(
            f"Posted: {_money(load.posted_rate)} "
            f"({_money(calc.posted_rpm_total)}/total mi, {_money(calc.posted_rpm_loaded)}/loaded mi)"
        )
    else:
        lines.append("Posted rate: n/a")
    flags = []
    if load.direct:
        flags.append("DIRECT")
    if load.liftgate:
        flags.append("liftgate")
    if load.pallet_jack:
        flags.append("pallet jack")
    if load.pickup_count or load.drop_count:
        flags.append(f"{load.pickup_count or '?'} pickup / {load.drop_count or '?'} drop")
    if flags:
        lines.append("Requirements: " + ", ".join(flags))
    lines.extend(_stops(load))
    if load.notes:
        lines.append(f"Notes: {_clip(load.notes, 200)}")

    lines += ["", "⛽ COSTS"]
    diesel = (
        f"{_money(fuel.used_price_per_gallon)}/gal ({fuel.used_coverage}"
        + (f", week of {fuel.used_period}" if fuel.used_period else "")
        + ")"
        if fuel.used_price_per_gallon is not None
        else "n/a"
    )
    lines.append(f"Diesel: {diesel}")
    tolls = (
        "present (cost not provided by maps provider)"
        if calc.toll_present
        else "none reported" if calc.toll_present is False else "n/a"
    )
    lines.append(
        f"Fuel: {_money(calc.fuel_cost)} ({_num(calc.fuel_gallons, 'gal')}) | Tolls: {tolls}"
    )
    lines.append(
        f"Cost floor: {_money(calc.cost_floor)} | Break-even: {_money(calc.break_even_rpm_total)}/mi"
    )
    lines.append(
        f"Margin vs cost: {_money(calc.margin_vs_cost)} | Transit: {_num(calc.transit_hours, 'h')} "
        f"({calc.transit_hours_basis})"
    )

    lines += ["", f"💵 NEGOTIATION ({negotiation.basis})"]
    lines.append(_price_line(negotiation.green))
    lines.append(_price_line(negotiation.yellow))
    lines.append(_price_line(negotiation.red))
    lines.append(f"Ask: {_money(negotiation.recommended_ask)}")
    for reason in negotiation.rationale[:4]:
        lines.append(f"- {_clip(reason, 180)}")
    if negotiation.broker_phrases:
        lines.append("Broker phrases:")
        for phrase in negotiation.broker_phrases[:5]:
            lines.append(f'• "{_clip(phrase, 220)}"')

    lines += ["", "🚦 TRAFFIC LIGHT"]
    for item in response.traffic_light[:10]:
        lines.append(
            f"{LIGHT.get(item.status, '⚪')} {item.factor}: {_clip(item.reason, 170)}"
        )

    if response.alerts:
        lines += ["", "⚠️ ALERTS"]
        for alert in response.alerts[:6]:
            lines.append(f"- {_clip(alert, 180)}")

    lines += ["", "🌦 WEATHER & TRAFFIC"]
    if response.weather.alerts:
        for alert in response.weather.alerts[:4]:
            lines.append(
                f"- {alert.event} ({alert.severity or 'unknown'}) "
                f"{_clip(alert.area, 90)}"
                + (f" until {alert.expires}" if alert.expires else "")
            )
    else:
        lines.append("No active alerts found for the checked points.")
    lines.append(f"Note: {_clip(response.weather.note, 220)}")
    if response.weather.traffic_link:
        lines.append(f"Live traffic: {response.weather.traffic_link}")

    if response.risks:
        lines += ["", "🧩 RISKS"]
        for risk in response.risks[:5]:
            lines.append(f"- {_clip(risk, 180)}")

    lines += ["", "📊 DATA QUALITY"]
    lines.append(
        "Failed sources: " + (", ".join(quality.failed_sources) or "none")
    )
    if quality.missing_data:
        lines.append("Missing: " + _clip("; ".join(quality.missing_data), 300))
    if quality.approximations:
        lines.append("Approximate: " + _clip("; ".join(quality.approximations), 300))
    if quality.coverage_notes:
        lines.append("Coverage: " + _clip("; ".join(quality.coverage_notes), 300))

    lines += ["", f"✅ RECOMMENDATION: {response.recommendation.upper()}"]
    lines.append(_clip(response.summary, 600))

    return "\n".join(lines)
