"""Compiles TravelBrain's LangGraph parallel fan-out/fan-in multi-agent graph."""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from src.agents.activities_agent import run_activities_agent
from src.agents.destination_agent import run_destination_agent
from src.agents.final_agent import run_final_agent
from src.agents.flight_agent import run_flight_agent
from src.agents.hotel_agent import run_hotel_agent
from src.agents.itinerary_agent import run_itinerary_agent
from src.agents.weather_agent import run_weather_agent
from src.graph.state import TravelState


NODE_META = [
    {"id": "destination_agent", "agent": "destination", "label": "Destination Agent", "phase": 1},
    {"id": "flight_agent", "agent": "flights", "label": "Transportation Agent", "phase": 2},
    {"id": "hotel_agent", "agent": "hotels", "label": "Accommodation Agent", "phase": 2},
    {"id": "weather_agent", "agent": "weather", "label": "Weather Agent", "phase": 2},
    {"id": "activities_agent", "agent": "activities", "label": "Activities & Dining Agent", "phase": 2},
    {"id": "itinerary_agent", "agent": "itinerary", "label": "Itinerary & Budget Agent", "phase": 3},
    {"id": "final_agent", "agent": "final", "label": "Final Synthesizer", "phase": 4},
]


def build_graph() -> StateGraph:
    """Build the uncompiled parallel multi-agent TravelBrain StateGraph."""
    graph = StateGraph(TravelState)

    graph.add_node("destination_agent", run_destination_agent)
    graph.add_node("flight_agent", run_flight_agent)
    graph.add_node("hotel_agent", run_hotel_agent)
    graph.add_node("weather_agent", run_weather_agent)
    graph.add_node("activities_agent", run_activities_agent)
    graph.add_node("itinerary_agent", run_itinerary_agent)
    graph.add_node("final_agent", run_final_agent)

    # Phase 1: Intake & Destination
    graph.add_edge(START, "destination_agent")

    # Phase 2: Parallel specialist fan-out
    graph.add_edge("destination_agent", "flight_agent")
    graph.add_edge("destination_agent", "hotel_agent")
    graph.add_edge("destination_agent", "weather_agent")
    graph.add_edge("destination_agent", "activities_agent")

    # Phase 3: Fan-in to Itinerary & Budget optimization
    graph.add_edge(
        ["flight_agent", "hotel_agent", "weather_agent", "activities_agent"],
        "itinerary_agent",
    )

    # Phase 4: Executive synthesis
    graph.add_edge("itinerary_agent", "final_agent")
    graph.add_edge("final_agent", END)

    return graph


_COMPILED_GRAPH = build_graph().compile()


def get_travel_graph():
    return _COMPILED_GRAPH
