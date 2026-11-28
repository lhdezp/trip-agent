import asyncio
import logging

from app.config import get_settings
from app.models import (
    AnalysisDraft,
    AnalysisResponse,
    AnalysisState,
    Calculations,
    Coordinates,
    DataIssue,
    DataQuality,
    GeocodedLocation,
    LoadData,
    LocationInput,
    MarketResult,
    Negotiation,
    NegotiationDraft,
    RoutesResult,
    Stop,
    TrafficLightDraft,
    WeatherResult,
    WeatherTraffic,
)
from app.render import render_text
from app.tools import calc, eia, freight, gemini, geoapify, nws


def _issues(state: AnalysisState, *new: DataIssue) -> list[DataIssue]:
    return [*state.get("issues", []), *new]


logger = logging.getLogger("trip_agent.nodes")


def _unique(values) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if not value or value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def _stop_text(stop: Stop) -> str:
    parts: list[str] = []
    if stop.city:
        parts.append(stop.city)
    if stop.state:
        parts.append(stop.state)
    if stop.zip:
        parts.append(stop.zip)
    return ", ".join(parts)


async def extract_node(state: AnalysisState) -> dict:
    settings = get_settings()
    images = state.get("images") or []

    if not images:
        logger.warning("extract: no screenshots provided")
        return {
            "error": "No screenshots were provided.",
            "issues": _issues(
                state,
                DataIssue(
                    source="input",
                    status="missing",
                    detail="No screenshots were provided.",
                    impact="The analysis cannot start.",
                ),
            ),
        }

    if len(images) > settings.max_images_per_analysis:
        detail = (
            f"Too many screenshots: {len(images)} "
            f"(max {settings.max_images_per_analysis})."
        )
        logger.warning("extract: %s", detail)
        return {
            "error": detail,
        }

    logger.info(
        "extract: %d image(s) submitted to Gemini", len(images)
    )
    try:
        load = await gemini.extract_load(
            images,
            state.get("image_mime_types") or [],
            settings,
        )
    except Exception as exc:  # provider errors must degrade gracefully
        logger.exception("extract: Gemini extraction failed")
        return {
            "error": f"Gemini could not extract the load data: {exc}",
            "issues": _issues(
                state,
                DataIssue(
                    source="gemini-extraction",
                    status="failed",
                    detail=str(exc),
                    impact="No load data was extracted, so no analysis was produced.",
                ),
            ),
        }

    pickups = [
        stop for stop in load.stops if stop.type == "pickup" and (stop.city or stop.zip)
    ]
    deliveries = [
        stop for stop in load.stops if stop.type == "delivery" and (stop.city or stop.zip)
    ]
    if not pickups or not deliveries:
        missing = "pickup" if not pickups else "delivery"
        logger.warning("extract: Gemini did not identify a %s stop", missing)
        return {
            "load": load,
            "error": f"Gemini could not identify a {missing} location in the screenshot.",
            "issues": _issues(
                state,
                DataIssue(
                    source="gemini-extraction",
                    status="missing",
                    detail=f"No {missing} city or ZIP was identified.",
                    impact="Geocoding, routing and cost calculations were skipped.",
                ),
            ),
        }

    logger.info(
        "extract: %d pickup(s), %d delivery(ies), posted_rate=%s",
        len(pickups),
        len(deliveries),
        load.posted_rate,
    )
    new_issues: list[DataIssue] = []
    if load.missing_fields:
        new_issues.append(
            DataIssue(
                source="gemini-extraction",
                status="partial",
                detail="Fields not found in the screenshot: " + ", ".join(load.missing_fields),
                impact="Those fields are reported as unavailable.",
            )
        )
    return {"load": load, "issues": _issues(state, *new_issues)}


async def geocode_node(state: AnalysisState) -> dict:
    settings = get_settings()
    load = state["load"]

    current_input = LocationInput.model_validate(state.get("current_location") or {})
    current = await geoapify.geocode_input(current_input, settings, "Current truck location")
    if current.lat is None or current.lon is None:
        logger.warning(
            "geocode: current location unresolved (%s)", current.error
        )
        return {
            "error": f"Current truck location could not be resolved: {current.error}",
            "issues": _issues(
                state,
                DataIssue(
                    source="geoapify-geocoding",
                    status="failed",
                    detail=current.error or "Current location not resolved.",
                    impact="Deadhead miles and fuel cost were not calculated.",
                ),
            ),
        }

    pickup = next(
        stop for stop in load.stops if stop.type == "pickup" and (stop.city or stop.zip)
    )
    delivery = next(
        stop
        for stop in reversed(load.stops)
        if stop.type == "delivery" and (stop.city or stop.zip)
    )

    origin, destination = await asyncio.gather(
        geoapify.geocode_text(_stop_text(pickup), settings, "Pickup"),
        geoapify.geocode_text(_stop_text(delivery), settings, "Delivery"),
    )

    unresolved = [
        location
        for location in (origin, destination)
        if location.lat is None or location.lon is None
    ]
    if unresolved:
        details = "; ".join(f"{loc.label}: {loc.error}" for loc in unresolved)
        logger.warning("geocode: %s", details)
        return {
            "geocoding": [current, origin, destination],
            "error": f"Origin or destination could not be resolved. {details}",
            "issues": _issues(
                state,
                DataIssue(
                    source="geoapify-geocoding",
                    status="failed",
                    detail=details,
                    impact="Routing and cost calculations were skipped.",
                ),
            ),
        }

    new_issues: list[DataIssue] = []
    for location in (origin, destination):
        if location.confidence is not None and location.confidence < 0.4:
            new_issues.append(
                DataIssue(
                    source="geoapify-geocoding",
                    status="approximate",
                    detail=f"{location.label} was geocoded with low confidence ({location.confidence:.2f}).",
                    impact="Distances for that point may be inaccurate.",
                )
            )

    return {
        "current": current,
        "origin": origin,
        "destination": destination,
        "geocoding": [current, origin, destination],
        "issues": _issues(state, *new_issues),
    }


async def routes_node(state: AnalysisState) -> dict:
    settings = get_settings()
    current = state["current"]
    origin = state["origin"]
    destination = state["destination"]

    deadhead_pair, loaded_pair = await asyncio.gather(
        geoapify.road_route(current, origin, settings, "Current location", "Pickup"),
        geoapify.road_route(origin, destination, settings, "Pickup", "Delivery"),
    )
    deadhead, _ = deadhead_pair
    loaded, samples = loaded_pair

    new_issues: list[DataIssue] = []
    for segment in (deadhead, loaded):
        if segment.method == "haversine":
            logger.warning(
                "routes: %s uses Haversine fallback (%s)",
                segment.from_label,
                segment.error,
            )
            new_issues.append(
                DataIssue(
                    source="geoapify-routing",
                    status="approximate",
                    detail=(
                        f"{segment.from_label} -> {segment.to_label} uses straight-line (Haversine) "
                        f"distance because no road route was returned: {segment.error}"
                    ),
                    impact="Distance is not a road distance and toll information is unavailable.",
                )
            )

    sample_points = samples
    sample_source = "route_geometry"
    if not sample_points:
        sample_points = [
            Coordinates(lat=origin.lat, lon=origin.lon),
            Coordinates(lat=destination.lat, lon=destination.lon),
        ]
        sample_source = "endpoints"

    routes = RoutesResult(
        deadhead=deadhead,
        loaded=loaded,
        traffic_link=geoapify.maps_link(
            Coordinates(lat=origin.lat, lon=origin.lon),
            Coordinates(lat=destination.lat, lon=destination.lon),
        ),
        sample_points=sample_points,
        sample_source=sample_source,
    )
    logger.info(
        "routes: deadhead=%smi loaded=%smi basis=%s",
        deadhead.distance_miles,
        loaded.distance_miles,
        routes.sample_source,
    )
    return {"routes": routes, "issues": _issues(state, *new_issues)}


async def fuel_market_node(state: AnalysisState) -> dict:
    settings = get_settings()
    origin = state["origin"]
    destination = state["destination"]

    fuel, market = await asyncio.gather(
        eia.diesel_prices(
            [("Origin (pickup)", origin.state), ("Destination (delivery)", destination.state)],
            settings,
        ),
        freight.market_snapshot(
            origin.city,
            origin.state,
            destination.city,
            destination.state,
            settings,
        ),
    )

    new_issues: list[DataIssue] = []
    if fuel.used_price_per_gallon is None:
        new_issues.append(
            DataIssue(
                source="eia",
                status="failed" if fuel.error else "missing",
                detail=fuel.error or "No diesel price available.",
                impact="Fuel cost, cost floor and suggested prices were not computed.",
            )
        )
    elif fuel.used_coverage != "state":
        new_issues.append(
            DataIssue(
                source="eia",
                status="partial",
                detail=(
                    f"Diesel price uses {fuel.used_coverage} coverage"
                    + (f" for the week of {fuel.used_period}" if fuel.used_period else "")
                    + "."
                ),
                impact="The fuel cost is not based on a state-level price.",
            )
        )

    if not market.available:
        new_issues.append(
            DataIssue(
                source="freight-data-watch",
                status="failed" if market.error else "missing",
                detail=market.error or "No market data available.",
                impact="Suggested prices rely on the cost-based heuristic only.",
            )
        )
    elif market.reference_rate_per_mile is None:
        new_issues.append(
            DataIssue(
                source="freight-data-watch",
                status="partial",
                detail="No lane-specific rate matched this origin/destination pair.",
                impact="Market data is national context only and was not used as a lane reference.",
            )
        )

    return {"fuel": fuel, "market": market, "issues": _issues(state, *new_issues)}


async def weather_node(state: AnalysisState) -> dict:
    settings = get_settings()
    routes = state["routes"]
    points = routes.sample_points
    coverage = "route" if routes.sample_source == "route_geometry" else "endpoints"

    if not points:
        return {
            "weather": WeatherResult(
                coverage="unavailable",
                error="No route points available for weather checks.",
            )
        }

    labels = [f"Route point {index + 1}" for index in range(len(points))]
    weather = await nws.active_alerts(points, labels, coverage, settings)

    new_issues: list[DataIssue] = []
    if weather.error:
        new_issues.append(
            DataIssue(
                source="nws",
                status="failed",
                detail=weather.error,
                impact="Weather alerts are not available for this analysis.",
            )
        )

    return {"weather": weather, "issues": _issues(state, *new_issues)}


async def calculate_node(state: AnalysisState) -> dict:
    settings = get_settings()
    calculations = calc.build_calculations(
        state["load"],
        state["routes"],
        state["fuel"],
        state["mpg"],
        settings,
        market_rate_per_mile=state["market"].reference_rate_per_mile,
    )
    return {"calculations": calculations}


def _build_quality(state: AnalysisState) -> DataQuality:
    issues = state.get("issues", [])
    calculations = state.get("calculations")
    fuel = state.get("fuel")
    market = state.get("market")

    missing = [issue.detail for issue in issues if issue.status == "missing"]
    approximations = [issue.detail for issue in issues if issue.status == "approximate"]
    coverage_notes = [issue.detail for issue in issues if issue.status == "partial"]

    if calculations:
        missing.extend(calculations.unavailable)
        approximations.extend(calculations.assumptions)

    if fuel and fuel.used_price_per_gallon is not None:
        period = f" (week of {fuel.used_period})" if fuel.used_period else ""
        coverage_notes.append(f"Diesel coverage: {fuel.used_coverage}{period}")

    if market and market.available:
        coverage_notes.append(f"Market coverage: {market.coverage}")

    return DataQuality(
        failed_sources=_unique(issue.source for issue in issues if issue.status == "failed"),
        missing_data=_unique(missing),
        affected_analysis=_unique(issue.impact for issue in issues if issue.impact),
        approximations=_unique(approximations),
        coverage_notes=_unique(coverage_notes),
    )


def _fallback_draft(calculations: Calculations, error: str) -> AnalysisDraft:
    levels = {level.label: level for level in calculations.price_levels}
    red = levels["red"].total_price if "red" in levels else None
    green = levels["green"].total_price if "green" in levels else None

    recommendation = "negotiate"
    if calculations.posted_rate is not None and red is not None:
        if calculations.posted_rate < red:
            recommendation = "reject"
        elif green is not None and calculations.posted_rate >= green:
            recommendation = "accept"

    return AnalysisDraft(
        recommendation=recommendation,  # type: ignore[arg-type]
        summary=(
            "AI interpretation is unavailable, so only the numeric analysis is shown. "
            f"Reason: {error}"
        ),
        negotiation=NegotiationDraft(
            recommended_level="yellow",
            rationale=[
                f"Cost floor: {calculations.cost_floor} USD "
                f"({calculations.break_even_rpm_total} USD per total mile)."
            ],
            broker_phrases=[],
        ),
        traffic_light=[
            TrafficLightDraft(
                factor="AI interpretation",
                status="unknown",
                reason="Gemini did not return the qualitative analysis.",
            )
        ],
        alerts=[],
        risks=["Qualitative evaluation, broker phrases and recommendations are unavailable."],
        weather_note="Weather alerts are listed without an AI interpretation.",
    )


async def analyze_node(state: AnalysisState) -> dict:
    settings = get_settings()
    calculations = state["calculations"]
    quality = _build_quality(state)

    payload = {
        "interface": state.get("interface"),
        "load": state["load"].model_dump(),
        "geocoding": [item.model_dump() for item in state.get("geocoding") or []],
        "routes": state["routes"].model_dump(),
        "fuel": state["fuel"].model_dump(),
        "market": state["market"].model_dump(),
        "weather": state["weather"].model_dump(),
        "calculations": calculations.model_dump(),
        "data_quality": quality.model_dump(),
    }

    new_issues: list[DataIssue] = []
    try:
        draft = await gemini.draft_analysis(payload, settings)
    except Exception as exc:  # provider errors must degrade gracefully
        logger.exception("analyze: Gemini analysis failed, using fallback")
        draft = _fallback_draft(calculations, str(exc))
        new_issues.append(
            DataIssue(
                source="gemini-analysis",
                status="failed",
                detail=str(exc),
                impact="Qualitative analysis and broker phrases are unavailable.",
            )
        )
        quality = _build_quality({**state, "issues": _issues(state, *new_issues)})

    levels = {level.label: level for level in calculations.price_levels}
    risks = list(draft.risks)

    if (
        draft.recommendation == "accept"
        and calculations.posted_rate is not None
        and "red" in levels
        and levels["red"].total_price is not None
        and calculations.posted_rate < levels["red"].total_price
    ):
        draft = draft.model_copy(update={"recommendation": "negotiate"})
        risks.append(
            "Recommendation downgraded to negotiate: the posted rate is below the red level."
        )

    chosen = levels.get(draft.negotiation.recommended_level) or levels.get("yellow")
    negotiation = Negotiation(
        green=levels.get("green"),
        yellow=levels.get("yellow"),
        red=levels.get("red"),
        recommended_level=draft.negotiation.recommended_level,
        recommended_ask=(
            chosen.total_price if chosen and chosen.total_price is not None
            else calculations.recommended_ask
        ),
        rationale=draft.negotiation.rationale,
        broker_phrases=draft.negotiation.broker_phrases,
        basis=(
            "market-anchored"
            if state["market"].reference_rate_per_mile
            else "cost-based heuristic"
        ),
    )

    response = AnalysisResponse(
        interface=state.get("interface", "rest"),  # type: ignore[arg-type]
        load=state["load"],
        geocoding=[GeocodedLocation.model_validate(item) for item in state.get("geocoding") or []],
        routes=state["routes"],
        fuel=state["fuel"],
        market=MarketResult.model_validate(state["market"]),
        calculations=calculations,
        negotiation=negotiation,
        traffic_light=draft.traffic_light,
        alerts=draft.alerts,
        risks=risks,
        weather=WeatherTraffic(
            alerts=state["weather"].alerts,
            traffic_link=state["routes"].traffic_link,
            note=draft.weather_note,
            coverage=state["weather"].coverage,
        ),
        summary=draft.summary,
        recommendation=draft.recommendation,
        data_quality=quality,
    )

    return {
        "draft": draft,
        "response": response,
        "issues": _issues(state, *new_issues),
    }


async def render_node(state: AnalysisState) -> dict:
    response = state["response"]
    if state.get("interface") == "telegram":
        return {"output": render_text(response)}
    return {"output": response.model_dump(mode="json")}
