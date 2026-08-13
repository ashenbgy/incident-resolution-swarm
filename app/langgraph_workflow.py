"""LangGraph topology for deployments that use the framework runtime."""

from __future__ import annotations

from typing import Any

from app.models import IncidentGraphState, IncidentState


def build_state_graph(swarm: Any) -> Any:
    """Compile the same bounded L1 -> L2 -> L3 topology as the offline runner."""
    from langgraph.graph import END, START, StateGraph

    def node(agent_name: str, operation: Any):
        def execute(payload: dict) -> dict:
            state = IncidentState(**payload)
            state.agent_path.append(agent_name)
            operation(state)
            return state.to_dict()
        return execute

    graph = StateGraph(IncidentGraphState)
    graph.add_node("l1_triage", node("L1_triage", swarm._triage))
    graph.add_node("l2_investigator", node("L2_investigator", swarm._investigate))
    graph.add_node("l3_resolution", node("L3_resolution", swarm._resolve))
    graph.add_edge(START, "l1_triage")
    graph.add_edge("l1_triage", "l2_investigator")
    graph.add_edge("l2_investigator", "l3_resolution")
    graph.add_edge("l3_resolution", END)
    return graph.compile()
