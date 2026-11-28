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
    return await GRAPH.ainvoke(initial)
