from datetime import datetime, timedelta, timezone

from app.config import Settings
from app.models import (
    Calculations,
    FuelResult,
    LoadData,
    PriceLevel,
    RouteSegment,
    RoutesResult,
)


def weight_class(weight_lbs: float | None) -> str:
    if weight_lbs is None:
        return "unknown"
    if weight_lbs <= 20000:
        return "light"
    if weight_lbs >= 42000:
        return "heavy"
    return "normal"


def _segment_hours(segment: RouteSegment, settings: Settings) -> tuple[float | None, str]:
    if segment.duration_seconds:
        return segment.duration_seconds / 3600, "road"
    if segment.distance_miles:
        return segment.distance_miles / settings.average_speed_mph, "estimated"
    return None, "unavailable"


def _distance_basis(deadhead: RouteSegment, loaded: RouteSegment) -> str:
    methods = {deadhead.method, loaded.method}
    if methods == {"road"}:
        return "road"
    if methods == {"haversine"}:
        return "approximate"
    if "unavailable" in methods:
        return "unavailable"
    return "mixed"


def _build_levels(
    green_rpm: float,
    yellow_rpm: float,
    red_rpm: float,
    break_even: float,
    total_miles: float,
    loaded_miles: float | None,
) -> list[PriceLevel]:
    # Keep the three levels ordered and never below the calculated cost floor.
    red_rpm = max(red_rpm, break_even)
    yellow_rpm = max(yellow_rpm, red_rpm)
    green_rpm = max(green_rpm, yellow_rpm)

    levels: list[PriceLevel] = []
    for label, rpm in (("green", green_rpm), ("yellow", yellow_rpm), ("red", red_rpm)):
        total = round(rpm * total_miles, 2)
        loaded_rpm = round(total / loaded_miles, 2) if loaded_miles else None
        levels.append(
            PriceLevel(
                label=label,  # type: ignore[arg-type]
                total_price=total,
                rate_per_total_mile=round(rpm, 2),
                rate_per_loaded_mile=loaded_rpm,
            )
        )
    return levels


def cost_based_levels(
    cost_floor: float | None,
    total_miles: float | None,
    loaded_miles: float | None,
    multipliers: tuple[float, float, float],
) -> list[PriceLevel]:
    """Price levels as cost x multiplier, for the configured ratios."""
    if cost_floor is None or not total_miles:
        return []
    break_even = cost_floor / total_miles
    green_rpm, yellow_rpm, red_rpm = (break_even * value for value in multipliers)
    return _build_levels(green_rpm, yellow_rpm, red_rpm, break_even, total_miles, loaded_miles)


def _price_levels(
    cost_floor: float | None,
    total_miles: float | None,
    loaded_miles: float | None,
    market_rate: float | None,
    settings: Settings,
    multipliers: tuple[float, float, float] | None = None,
) -> tuple[list[PriceLevel], float | None]:
    if cost_floor is None or not total_miles:
        return [], None

    break_even = cost_floor / total_miles
    if market_rate:
        green_rpm = max(
            break_even * settings.green_multiplier,
            market_rate * settings.market_green_multiplier,
        )
        yellow_rpm = market_rate * settings.market_yellow_multiplier
        red_rpm = break_even * settings.market_red_multiplier
    else:
        values = multipliers or (
            settings.green_multiplier,
            settings.yellow_multiplier,
            settings.red_multiplier,
        )
        green_rpm, yellow_rpm, red_rpm = (break_even * value for value in values)

    levels = _build_levels(green_rpm, yellow_rpm, red_rpm, break_even, total_miles, loaded_miles)
    return levels, levels[1].total_price


def _parse_window_end(value: str | None) -> tuple[datetime | None, list[str]]:
    if not value:
        return None, []
    notes: list[str] = []
    text = value.strip()
    normalized = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None, notes
    if len(text) == 10:
        parsed = parsed.replace(hour=23, minute=59)
        notes.append("El fin de la ventana de recogida no tiene hora; se asumió el final del día.")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
        notes.append("El fin de la ventana de recogida no tiene zona horaria; se interpretó como UTC.")
    return parsed, notes


def build_calculations(
    load: LoadData,
    routes: RoutesResult,
    fuel: FuelResult,
    mpg: float,
    settings: Settings,
    market_rate_per_mile: float | None = None,
    price_multipliers: tuple[float, float, float] | None = None,
    fixed_cost_per_mile: float | None = None,
    now: datetime | None = None,
) -> Calculations:
    now = now or datetime.now(timezone.utc)
    unavailable: list[str] = []
    assumptions: list[str] = []

    fixed_cost = (
        settings.fixed_cost_per_mile if fixed_cost_per_mile is None else fixed_cost_per_mile
    )
    fixed_cost = max(fixed_cost, 0.0)

    deadhead_miles = routes.deadhead.distance_miles
    loaded_miles = routes.loaded.distance_miles
    total_miles = None
    if deadhead_miles is not None and loaded_miles is not None:
        total_miles = round(deadhead_miles + loaded_miles, 1)
    else:
        unavailable.append("Las millas totales no se pueden calcular sin las distancias en vacío y cargado.")

    loaded_hours, loaded_basis = _segment_hours(routes.loaded, settings)
    deadhead_hours, deadhead_basis = _segment_hours(routes.deadhead, settings)
    if loaded_basis == "estimated" or deadhead_basis == "estimated":
        assumptions.append(
            f"Se usó una velocidad promedio de {settings.average_speed_mph:g} mph donde la duración por ruta no estaba disponible."
        )

    fuel_gallons = None
    fuel_cost = None
    if total_miles and mpg > 0:
        fuel_gallons = round(total_miles / mpg, 2)
    if fuel_gallons is not None and fuel.used_price_per_gallon is not None:
        fuel_cost = round(fuel_gallons * fuel.used_price_per_gallon, 2)
    elif fuel.used_price_per_gallon is None:
        unavailable.append("El costo de combustible no se puede calcular sin un precio de diésel.")
    elif total_miles is None:
        unavailable.append("El costo de combustible no se puede calcular sin las millas totales.")

    toll_present = None
    toll_flags = [routes.loaded.toll, routes.deadhead.toll]
    if any(flag is True for flag in toll_flags):
        toll_present = True
    elif all(flag is False for flag in toll_flags):
        toll_present = False
    if toll_present:
        assumptions.append(
            "El proveedor de mapas no provee el costo de peajes; solo se reporta su presencia."
        )

    cost_floor = fuel_cost
    if cost_floor is not None and total_miles and fixed_cost:
        cost_floor = round(cost_floor + fixed_cost * total_miles, 2)
        assumptions.append(
            f"El piso de costo incluye {fixed_cost:g} USD/mi de costo operativo fijo."
        )
    if cost_floor is not None and toll_present:
        assumptions.append("El costo de peajes queda excluido del piso de costo.")

    break_even_rpm = None
    if cost_floor is not None and total_miles:
        break_even_rpm = round(cost_floor / total_miles, 2)

    posted_rate = load.posted_rate
    posted_rpm_total = None
    posted_rpm_loaded = None
    if posted_rate is not None and total_miles:
        posted_rpm_total = round(posted_rate / total_miles, 2)
    if posted_rate is not None and loaded_miles:
        posted_rpm_loaded = round(posted_rate / loaded_miles, 2)

    margin = None
    if posted_rate is not None and cost_floor is not None:
        margin = round(posted_rate - cost_floor, 2)

    levels, recommended_ask = _price_levels(
        cost_floor,
        total_miles,
        loaded_miles,
        market_rate_per_mile,
        settings,
        multipliers=price_multipliers,
    )

    appointment_status = "unknown"
    appointment_notes: list[str] = []
    pickup = next((stop for stop in load.stops if stop.type == "pickup"), None)
    window_end, window_notes = _parse_window_end(pickup.window_end if pickup else None)
    appointment_notes.extend(window_notes)
    if window_end is None:
        appointment_notes.append("El fin de la ventana de recogida no está disponible.")
    elif deadhead_hours is None:
        appointment_notes.append("El tiempo de viaje en vacío no está disponible para verificar la ventana de recogida.")
    else:
        if window_end < now:
            appointment_status = "expired"
            appointment_notes.append("La ventana de recogida ya venció.")
        else:
            eta = now + timedelta(hours=deadhead_hours)
            if eta > window_end:
                appointment_status = "at_risk"
                appointment_notes.append("La llegada estimada es posterior al fin de la ventana de recogida.")
            else:
                appointment_status = "ok"
                appointment_notes.append("La llegada estimada está dentro de la ventana de recogida.")

    if deadhead_hours is not None and loaded_hours is not None:
        drive_hours = deadhead_hours + loaded_hours
        if drive_hours > settings.max_drive_hours_per_day:
            assumptions.append(
                f"El tiempo de manejo ({drive_hours:.1f} h) supera las {settings.max_drive_hours_per_day:g} h; "
                "puede requerirse una pausa o un chofer de equipo."
            )

    if deadhead_miles is None:
        unavailable.append("Las millas en vacío no están disponibles.")
    if loaded_miles is None:
        unavailable.append("Las millas cargadas no están disponibles.")
    if posted_rate is None:
        unavailable.append("No se encontró la tarifa ofrecida en la captura.")

    transit_hours = round(loaded_hours, 2) if loaded_hours is not None else None

    return Calculations(
        mpg=mpg,
        deadhead_miles=deadhead_miles,
        loaded_miles=loaded_miles,
        total_miles=total_miles,
        transit_hours=transit_hours,
        transit_hours_basis=loaded_basis,  # type: ignore[arg-type]
        fuel_gallons=fuel_gallons,
        fuel_cost=fuel_cost,
        toll_cost=None,
        toll_present=toll_present,
        cost_floor=cost_floor,
        break_even_rpm_total=break_even_rpm,
        posted_rate=posted_rate,
        posted_rpm_total=posted_rpm_total,
        posted_rpm_loaded=posted_rpm_loaded,
        margin_vs_cost=margin,
        weight_class=weight_class(load.weight_lbs),  # type: ignore[arg-type]
        price_levels=levels,
        recommended_ask=recommended_ask,
        appointment_status=appointment_status,  # type: ignore[arg-type]
        appointment_note=" ".join(appointment_notes) or None,
        distance_basis=_distance_basis(routes.deadhead, routes.loaded),  # type: ignore[arg-type]
        unavailable=unavailable,
        assumptions=assumptions,
    )
