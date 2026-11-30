import logging

from langgraph.graph import END, START, StateGraph

from app.models import AnalysisState, LocationInput
from app.nodes import (
    analyze_node,
    calculate_node,
    extract_node,
    fuel_market_node,
    geocode_node,
    render_node,
    routes_node,
    weather_node,
)

logger = logging.getLogger("trip_agent.graph")


def _guard(state: AnalysisState) -> str:
    return "stop" if state.get("error") else "go"


def build_graph():
    graph = StateGraph(AnalysisState)
    graph.add_node("extract", extract_node)
    graph.add_node("geocode", geocode_node)
    graph.add_node("routes", routes_node)
    graph.add_node("fuel_market", fuel_market_node)
    graph.add_node("weather", weather_node)
    graph.add_node("calculate", calculate_node)
    graph.add_node("analyze", analyze_node)
    graph.add_node("render", render_node)

    graph.add_edge(START, "extract")
    steps = [
        ("extract", "geocode"),
        ("geocode", "routes"),
        ("routes", "fuel_market"),
        ("fuel_market", "weather"),
        ("weather", "calculate"),
        ("calculate", "analyze"),
    ]
    for current, following in steps:
        graph.add_conditional_edges(current, _guard, {"go": following, "stop": END})
    graph.add_edge("analyze", "render")
    graph.add_edge("render", END)
    return graph.compile()


GRAPH = build_graph()


async def run_analysis(
    *,
    interface: str,
    images: list[bytes],
    image_mime_types: list[str],
    mpg: float,
    current_location: LocationInput,
    price_multipliers: tuple[float, float, float] | None = None,
    fixed_cost_per_mile: float | None = None,
) -> AnalysisState:
    initial: AnalysisState = {
        "interface": interface,
        "images": images,
        "image_mime_types": image_mime_types,
        "mpg": mpg,
        "current_location": current_location.model_dump(),
        "issues": [],
        "error": None,
    }
    if price_multipliers is not None:
        initial["price_multipliers"] = price_multipliers
    if fixed_cost_per_mile is not None:
        initial["fixed_cost_per_mile"] = fixed_cost_per_mile
    logger.info(
        "run_analysis: interface=%s images=%d mpg=%g location=%s",
        interface,
        len(images),
        mpg,
        current_location.text or f"({current_location.lat},{current_location.lon})",
    )
    result = await GRAPH.ainvoke(initial)
    response = result.get("response")
    recommendation = response.recommendation if response is not None else None
    logger.info(
        "run_analysis: finished error=%s recommendation=%s",
        result.get("error"),
        recommendation,
    )
    return result
