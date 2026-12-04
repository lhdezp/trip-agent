import math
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


# Share of the asking price the driver keeps.
DRIVER_SHARE = 0.30


def round5(value: float) -> float:
    """Round to the nearest multiple of 5, halves up (broker convention)."""
    return math.floor(value / 5 + 0.5) * 5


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
    total_miles: float,
    loaded_miles: float | None,
    accessorial_total: float = 0.0,
    cost_floor: float | None = None,
) -> list[PriceLevel]:
    levels: list[PriceLevel] = []
    for label, rpm in (("green", green_rpm), ("yellow", yellow_rpm), ("red", red_rpm)):
        total = round(round5(rpm * total_miles) + accessorial_total, 2)
        driver_pay = round(total * DRIVER_SHARE, 2)
        owner_net = None
        owner_net_note = None
        if cost_floor is not None:
            owner_net = round(total - driver_pay - cost_floor, 2)
        else:
            owner_net_note = "Sin precio de diésel no se puede calcular el neto."
        loaded_rpm = round(total / loaded_miles, 2) if loaded_miles else None
        levels.append(
            PriceLevel(
                label=label,  # type: ignore[arg-type]
                total_price=total,
                rate_per_total_mile=round(total / total_miles, 2),
                rate_per_loaded_mile=loaded_rpm,
                driver_pay=driver_pay,
                owner_net=owner_net,
                owner_net_note=owner_net_note,
            )
        )
    return levels


def _accessorials(load: LoadData, settings: Settings) -> tuple[int, float, float, float]:
    """Return (extra stops, extra stops cost, liftgate cost, total)."""
    pickups = (
        load.pickup_count
        if load.pickup_count is not None
        else sum(1 for stop in load.stops if stop.type == "pickup")
    )
    deliveries = (
        load.drop_count
        if load.drop_count is not None
        else sum(1 for stop in load.stops if stop.type == "delivery")
    )
    extra_stops = max(0, pickups + deliveries - 2)
    extra_stops_cost = round(extra_stops * settings.extra_stop_fee, 2)
    liftgate_cost = round(settings.liftgate_fee, 2) if load.liftgate else 0.0
    return extra_stops, extra_stops_cost, liftgate_cost, round(extra_stops_cost + liftgate_cost, 2)


def _price_levels(
    cost_floor: float | None,
    total_miles: float | None,
    loaded_miles: float | None,
    settings: Settings,
    accessorial_total: float = 0.0,
) -> tuple[list[PriceLevel], float | None]:
    if not total_miles:
        return [], None

    green_rpm, yellow_rpm, red_rpm = (
        settings.green_rate,
        settings.yellow_rate,
        settings.red_rate,
    )

    # The cost floor is a safety net, not a requirement: without diesel prices
    # the levels still show, but the floor cannot be enforced.
    if cost_floor is not None:
        break_even = cost_floor / total_miles
        red_rpm = max(red_rpm, break_even)
        yellow_rpm = max(yellow_rpm, red_rpm)
        green_rpm = max(green_rpm, yellow_rpm)

    levels = _build_levels(
        green_rpm,
        yellow_rpm,
        red_rpm,
        total_miles,
        loaded_miles,
        accessorial_total,
        cost_floor,
    )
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
    settings: Settings,
    now: datetime | None = None,
) -> Calculations:
    now = now or datetime.now(timezone.utc)
    unavailable: list[str] = []
    assumptions: list[str] = []

    mpg = settings.assumed_mpg
    assumptions.append(
        f"Se usa un rendimiento fijo de {mpg:g} MPG para estimar el combustible."
    )

    fixed_cost = max(settings.fixed_cost_per_mile, 0.0)
    weight = weight_class(load.weight_lbs)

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
    if cost_floor is None:
        assumptions.append(
            "Sin precio de diésel no se aplica el piso de costo ni se calcula el neto del dueño."
        )

    break_even_rpm = None
    if cost_floor is not None and total_miles:
        break_even_rpm = round(cost_floor / total_miles, 2)

    extra_stops, extra_stops_cost, liftgate_cost, accessorial_total = _accessorials(
        load, settings
    )
    if extra_stops:
        assumptions.append(
            f"Se suman {extra_stops} parada(s) extra a {settings.extra_stop_fee:g} USD cada una."
        )
    if liftgate_cost:
        assumptions.append(
            f"Se suma el cargo de liftgate de {settings.liftgate_fee:g} USD a cada nivel de precio."
        )

    heavy_surcharge = 0.0
    if weight == "heavy" and total_miles:
        heavy_surcharge = round(settings.heavy_surcharge_per_mile * total_miles, 2)
        assumptions.append(
            f"Se suma un recargo de carga pesada de {settings.heavy_surcharge_per_mile:g} USD/mi."
        )
    direct_surcharge = round(settings.direct_fee, 2) if load.direct else 0.0
    if direct_surcharge:
        assumptions.append(
            f"Se suma un recargo DIRECT de {settings.direct_fee:g} USD a cada nivel de precio."
        )
    surcharge_total = round(heavy_surcharge + direct_surcharge, 2)
    if surcharge_total:
        accessorial_total = round(accessorial_total + surcharge_total, 2)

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
        settings,
        accessorial_total=accessorial_total,
    )

    posted_level = None
    if posted_rate is not None and len(levels) == 3:
        green_total = levels[0].total_price
        yellow_total = levels[1].total_price
        if green_total is not None and yellow_total is not None:
            if posted_rate >= green_total:
                posted_level = "green"
            elif posted_rate >= yellow_total:
                posted_level = "yellow"
            else:
                posted_level = "red"

    below_minimum = None
    if posted_rate is not None and len(levels) == 3 and levels[2].total_price is not None:
        below_minimum = posted_rate < levels[2].total_price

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
    deadhead_hours_value = (
        round(deadhead_hours, 2) if deadhead_hours is not None else None
    )
    computed_at = now.isoformat()
    arrival_at = (
        (now + timedelta(hours=deadhead_hours)).isoformat()
        if deadhead_hours is not None
        else None
    )
    loaded_share = (
        round(loaded_miles / total_miles, 3)
        if loaded_miles is not None and total_miles
        else None
    )
    fuel_cost_per_mile = (
        round(fuel_cost / total_miles, 3)
        if fuel_cost is not None and total_miles
        else None
    )
    if toll_present is True:
        toll_cost_note = "Revisar costo de peajes (no disponible)"
    elif toll_present is False:
        toll_cost_note = "$0"
    else:
        toll_cost_note = None

    return Calculations(
        mpg=mpg,
        computed_at=computed_at,
        deadhead_miles=deadhead_miles,
        loaded_miles=loaded_miles,
        total_miles=total_miles,
        loaded_share=loaded_share,
        deadhead_hours=deadhead_hours_value,
        arrival_at=arrival_at,
        transit_hours=transit_hours,
        transit_hours_basis=loaded_basis,  # type: ignore[arg-type]
        fuel_gallons=fuel_gallons,
        fuel_cost=fuel_cost,
        fuel_cost_per_mile=fuel_cost_per_mile,
        toll_cost=None,
        toll_present=toll_present,
        toll_cost_note=toll_cost_note,
        extra_stops=extra_stops,
        extra_stops_cost=extra_stops_cost,
        liftgate_cost=liftgate_cost,
        heavy_surcharge=heavy_surcharge,
        direct_surcharge=direct_surcharge,
        surcharge_total=surcharge_total,
        accessorial_total=accessorial_total,
        cost_floor=cost_floor,
        break_even_rpm_total=break_even_rpm,
        posted_rate=posted_rate,
        posted_rpm_total=posted_rpm_total,
        posted_rpm_loaded=posted_rpm_loaded,
        posted_level=posted_level,  # type: ignore[arg-type]
        below_minimum=below_minimum,
        margin_vs_cost=margin,
        weight_class=weight,  # type: ignore[arg-type]
        price_levels=levels,
        recommended_ask=recommended_ask,
        appointment_status=appointment_status,  # type: ignore[arg-type]
        appointment_note=" ".join(appointment_notes) or None,
        distance_basis=_distance_basis(routes.deadhead, routes.loaded),  # type: ignore[arg-type]
        unavailable=unavailable,
        assumptions=assumptions,
    )
