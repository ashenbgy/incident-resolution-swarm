"""Explicit L1 triage -> L2 investigation -> L3 resolution state machine."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import fields
from time import perf_counter
from typing import Any

from app.memory import MemoryStore
from app.models import IncidentState
from app.observability import TraceRecorder
from app.tools import ActionTools, ObservabilityTools, TicketingTools


def _contains(text: str, *terms: str) -> bool:
    return any(term in text for term in terms)


class ToolBudgetExhausted(RuntimeError):
    """Carry the latest graph state across a failed LangGraph node boundary."""

    def __init__(self, message: str, state: IncidentState) -> None:
        super().__init__(message)
        self.state = state


class IncidentSwarm:
    """A bounded multi-agent workflow with persistent structured state."""

    def __init__(self, ticketing: TicketingTools, observability: ObservabilityTools,
                 actions: ActionTools, memory: MemoryStore, trace_dir: Any,
                 max_retries: int = 3) -> None:
        self.ticketing = ticketing
        self.observability = observability
        self.actions = actions
        self.memory = memory
        self.trace_dir = trace_dir
        self.max_retries = max_retries
        try:
            from app.langgraph_workflow import build_state_graph

            self.graph = build_state_graph(self)
        except ImportError:
            self.graph = None

    def handle(self, state: IncidentState, *, persist_assistant: bool = True) -> IncidentState:
        """Run the fast path or the complete specialist chain."""
        started = perf_counter()
        trace = TraceRecorder(self.trace_dir)
        prior_turns = self.memory.conversation(state.session_id)
        state.metadata["prior_turns"] = prior_turns[-8:]
        self.memory.add_turn(state.session_id, "user", state.message)
        try:
            with trace.span("cag_lookup", agent="L1"):
                cag = self.memory.cag_lookup(state.message)
            if cag:
                state.cache_hit = True
                state.ticket_type = "access_identity"
                state.severity = "low"
                state.agent_path.append("CAG")
                state.response = cag["answer"]
                state.status = "resolved"
            else:
                if self.graph is not None:
                    result = self.graph.invoke(state.to_dict())
                    for item in fields(IncidentState):
                        setattr(state, item.name, result[item.name])
                    for name in state.agent_path:
                        with trace.span(name, agent=name, session_id=state.session_id,
                                        runtime="langgraph"):
                            pass
                else:
                    for name, agent in (("L1_triage", self._triage),
                                        ("L2_investigator", self._investigate),
                                        ("L3_resolution", self._resolve)):
                        with trace.span(name, agent=name, session_id=state.session_id,
                                        runtime="offline"):
                            state.agent_path.append(name)
                            agent(state)
            for evidence in state.evidence:
                trace.event(
                    f"tool.{evidence['tool']}",
                    status=evidence.get("status", "ok"),
                    attempt=evidence["attempt"],
                    result=evidence["result"],
                )
            trace.event(
                "routing.decision",
                ticket_type=state.ticket_type,
                severity=state.severity,
                service=state.service,
                requires_human=state.requires_human,
                cache_hit=state.cache_hit,
                model_route="deterministic-no-token-cost",
            )
            state.metadata["latency_ms"] = round((perf_counter() - started) * 1000, 2)
            if persist_assistant:
                self.memory.add_turn(state.session_id, "assistant", state.response)
            return state
        except Exception as exc:  # noqa: BLE001 - final safety boundary escalates to a human
            if isinstance(exc, ToolBudgetExhausted):
                for item in fields(IncidentState):
                    setattr(state, item.name, getattr(exc.state, item.name))
            state.requires_human = True
            state.status = "escalated"
            state.response = f"I couldn't complete the automated investigation safely: {exc}. A human engineer has been paged."
            for evidence in state.evidence:
                trace.event(
                    f"tool.{evidence['tool']}",
                    status=evidence.get("status", "ok"),
                    attempt=evidence["attempt"],
                    result=evidence["result"],
                )
            trace.event("fallback.human", status="error", error=str(exc), retries=state.retries)
            return state
        finally:
            trace.flush(state.session_id)

    def _triage(self, state: IncidentState) -> None:
        history = " ".join(turn.get("text", "") for turn in state.metadata.get("prior_turns", []))
        text = f"{history} {state.message}".lower()
        if _contains(text, "redis", "outage", "down", "offline", "oom", "database is down"):
            state.ticket_type, state.severity = "critical_outage", "critical"
        elif _contains(text, "slow", "latency", "degraded", "502", "error rate", "cache hit"):
            state.ticket_type, state.severity = "service_degradation", "high"
        elif _contains(text, "laptop", "monitor", "hardware", "device", "dock"):
            state.ticket_type, state.severity = "asset_provisioning", "medium"
        elif _contains(text, "vpn", "password", "mfa", "sso", "access", "locked"):
            state.ticket_type, state.severity = "access_identity", "low"
        else:
            state.ticket_type, state.severity = "service_degradation", "medium"
            state.requires_human = True
        service_names = ("auth-api", "checkout-api", "redis-cluster", "postgres-primary",
                         "vpn-service", "email-service", "identity-provider")
        state.service = next((name for name in service_names if name in text), None)
        if state.service is None:
            if "auth" in text:
                state.service = "auth-api"
            elif "redis" in text:
                state.service = "redis-cluster"
            elif "database" in text or "db" in text:
                state.service = "postgres-primary"
            elif "vpn" in text:
                state.service = "vpn-service"

    def _retry_tool(self, state: IncidentState, name: str, call: Callable[[], Any]) -> Any:
        error: Exception | None = None
        remaining_attempts = self.max_retries - state.retries
        for attempt in range(1, remaining_attempts + 1):
            try:
                result = call()
                state.evidence.append({
                    "tool": name, "attempt": attempt, "status": "ok", "result": result,
                })
                return result
            except Exception as exc:  # noqa: BLE001 - tools can be third-party MCP calls
                error = exc
                state.retries += 1
                state.evidence.append({
                    "tool": name,
                    "attempt": attempt,
                    "status": "error",
                    "result": {"error": str(exc)},
                })
        state.requires_human = True
        raise ToolBudgetExhausted(
            f"{name} exhausted the {self.max_retries}-attempt incident budget", state
        ) from error

    def _investigate(self, state: IncidentState) -> None:
        if state.ticket_type == "access_identity":
            self._retry_tool(
                state,
                "employee_clearance",
                lambda: self.ticketing.employee_clearance(state.employee_id or ""),
            )
        elif state.ticket_type == "asset_provisioning":
            self._retry_tool(
                state,
                "asset_inventory",
                lambda: self.ticketing.assets_for_employee(state.employee_id or ""),
            )
        else:
            self._retry_tool(
                state, "service_health", lambda: self.observability.service_health(state.service)
            )
            self._retry_tool(state, "metrics", lambda: self.observability.metrics(state.service))
            self._retry_tool(state, "logs", lambda: self.observability.logs(state.service, state.message))
        context = " ".join(turn.get("text", "") for turn in state.metadata.get("prior_turns", []))
        query = f"{context} {state.message}"
        state.memories = self.ticketing.recent_incidents(query)
        state.memories.extend(self.memory.search("episodic", query, limit=3))
        state.memories.extend(self.memory.search("procedural", query, limit=3))
        state.memories.sort(key=lambda item: float(item.get("score", 0)), reverse=True)

    def _resolve(self, state: IncidentState) -> None:
        if state.requires_human and not state.service:
            state.runbooks = []
            state.response = (
                "I do not have enough evidence to select a safe runbook. Please provide the affected "
                "service or device, the exact symptom or error, when it started, and who is impacted. "
                "The incident has been escalated to a human engineer."
            )
            state.status = "escalated"
            self.memory.put("episodic", {
                "session_id": state.session_id, "problem": state.message,
                "classification": state.ticket_type, "resolution": "requested clarification",
                "status": state.status, "source": None,
            })
            return
        retrieval_hints = {
            "critical_outage": "outage redis memory OOM restart recovery",
            "service_degradation": "service degradation latency errors diagnostics",
            "asset_provisioning": "asset hardware diagnosis repair replacement inventory device",
            "access_identity": "VPN MFA SSO account access identity session",
        }
        retrieval_query = " ".join(
            item
            for item in (
                state.message,
                state.ticket_type.replace("_", " ") if state.ticket_type else "",
                state.service or "",
                retrieval_hints.get(state.ticket_type, ""),
            )
            if item
        )
        state.runbooks = self.memory.search_runbooks(retrieval_query, limit=2)
        source = state.runbooks[0]["source"] if state.runbooks else None
        clearance = 0
        if state.employee_id:
            employee = self.ticketing.employee_clearance(state.employee_id)
            clearance = int(employee["clearance_level"]) if employee and employee["is_active"] else 0
        if state.ticket_type == "critical_outage":
            action = "restart_service"
            state.proposed_actions.append(f"{action}:{state.service or 'affected service'}")
            state.executed_actions.append(self.actions.execute(action, state.service or "unknown", clearance))
            state.requires_human = True
        elif state.ticket_type == "access_identity":
            state.proposed_actions.append("Verify identity and reset the affected session")
        elif state.ticket_type == "asset_provisioning":
            state.proposed_actions.append("Validate inventory and initiate replacement workflow")
        else:
            state.proposed_actions.append("Apply the cited runbook after engineer approval")
        evidence_summary = state.evidence[-1]["result"] if state.evidence else {}
        memory_note = (
            state.memories[0].get("resolution_notes")
            or state.memories[0].get("resolution")
            or "No close precedent found"
        ) if state.memories else "No close precedent found"
        escalation = " I have paged an L3 engineer for approval." if state.requires_human else ""
        state.response = (
            f"Classified as {state.ticket_type.replace('_', ' ')} ({state.severity}). "
            f"Diagnostics: {evidence_summary}. Similar incident guidance: {memory_note}. "
            f"Recommended next step: {state.proposed_actions[0]}. "
            f"Source: {source or 'no sufficiently relevant source found'}.{escalation}"
        )
        state.status = "escalated" if state.requires_human else "resolved"
        self.memory.put("episodic", {
            "session_id": state.session_id, "problem": state.message, "classification": state.ticket_type,
            "resolution": state.proposed_actions[0], "status": state.status, "source": source,
        })
