"""Explicit L1 triage -> L2 investigation -> L3 resolution state machine."""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from dataclasses import fields
from time import perf_counter
from typing import Any, Literal

from app.memory import MemoryStore
from app.models import IncidentState
from app.observability import TraceRecorder
from app.tools import ActionTools, ObservabilityTools, TicketingTools

TriageResult = tuple[str, str]

# Checked in order: the first matching class wins, so the most severe class comes first.
TRIAGE_RULES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("critical_outage", "critical",
     ("redis", "outage", "down", "offline", "oom", "out of memory")),
    ("service_degradation", "high",
     ("slow", "latency", "degraded", "502", "error rate", "cache hit")),
    ("asset_provisioning", "medium", ("laptop", "monitor", "hardware", "device", "dock")),
    ("access_identity", "low", ("vpn", "password", "mfa", "sso", "access", "locked")),
)
SEVERITY = {ticket_type: severity for ticket_type, severity, _ in TRIAGE_RULES}


def _contains(text: str, *terms: str, prefix: bool = False) -> bool:
    """Match whole words (optionally plural), or word prefixes when ``prefix`` is set.

    Whole-word matching keeps "down" out of "download" and "db" out of "feedback".
    """
    suffix = "" if prefix else r"s?\b"
    return any(re.search(rf"\b{re.escape(term)}{suffix}", text) for term in terms)


def keyword_triage(text: str) -> TriageResult | None:
    """Classify with deterministic rules; ``None`` means the text is ambiguous."""
    for ticket_type, severity, terms in TRIAGE_RULES:
        if _contains(text, *terms):
            return ticket_type, severity
    return None


def llm_triage(message: str, history: str) -> TriageResult | None:
    """Ask a small model to classify a message the keyword rules could not.

    Only called on the ambiguous path, so most tickets cost no tokens. Returns
    ``None`` (escalate to a human) when the model is unsure or the call fails.
    """
    from pydantic import BaseModel

    if os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"):
        from langfuse.openai import OpenAI
    else:
        from openai import OpenAI

    class TriageDecision(BaseModel):
        ticket_type: Literal["access_identity", "asset_provisioning", "service_degradation",
                             "critical_outage", "unknown"]

    try:
        completion = OpenAI(timeout=5, max_retries=1).responses.parse(
            model=os.getenv("TRIAGE_MODEL", "gpt-4o-mini"),
            instructions=(
                "Classify an enterprise IT support message into one ticket type: "
                "access_identity (VPN, passwords, MFA, SSO, permissions), "
                "asset_provisioning (laptops, monitors, other hardware), "
                "service_degradation (slow or erroring services), "
                "critical_outage (a service or database is down). "
                "Answer unknown unless the message clearly describes an IT problem."
            ),
            input=f"Earlier conversation: {history or 'none'}\nCurrent message: {message}",
            text_format=TriageDecision,
        )
    except Exception:  # noqa: BLE001 - any SDK/network failure falls back to a human
        return None
    decision = completion.output_parsed
    if decision is None or decision.ticket_type == "unknown":
        return None
    return decision.ticket_type, SEVERITY[decision.ticket_type]


class ToolBudgetExhausted(RuntimeError):
    """Carry the latest graph state across a failed LangGraph node boundary."""

    def __init__(self, message: str, state: IncidentState) -> None:
        super().__init__(message)
        self.state = state


class IncidentSwarm:
    """A bounded multi-agent workflow with persistent structured state."""

    def __init__(self, ticketing: TicketingTools, observability: ObservabilityTools,
                 actions: ActionTools, memory: MemoryStore, trace_dir: Any,
                 max_retries: int = 3,
                 model_triage: Callable[[str, str], TriageResult | None] | None = None) -> None:
        self.ticketing = ticketing
        self.model_triage = model_triage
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
        """Route by the current message, then history, then a small model, then a human.

        Earlier turns are only consulted when the current message is ambiguous, so one
        past mention of "redis" no longer turns every later message into an outage.
        """
        message = state.message.lower()
        history = " ".join(
            turn.get("text", "") for turn in state.metadata.get("prior_turns", [])
        ).lower()
        result, method = keyword_triage(message), "keyword"
        if result is None and history:
            result, method = keyword_triage(history), "history"
        if result is None and self.model_triage is not None:
            result, method = self.model_triage(state.message, history), "model"
        if result is None:
            result, method = ("service_degradation", "medium"), "human"
            state.requires_human = True
        state.ticket_type, state.severity = result
        state.metadata["triage_method"] = method
        state.service = self._detect_service(message) or self._detect_service(history)

    @staticmethod
    def _detect_service(text: str) -> str | None:
        """Map free text to a registered service name, preferring exact names."""
        service_names = ("auth-api", "checkout-api", "redis-cluster", "postgres-primary",
                         "vpn-service", "email-service", "identity-provider")
        exact = next((name for name in service_names if name in text), None)
        if exact:
            return exact
        for service, hints in (("auth-api", ("auth",)), ("redis-cluster", ("redis",)),
                               ("postgres-primary", ("database", "db")),
                               ("vpn-service", ("vpn",))):
            if _contains(text, *hints, prefix=True):
                return service
        return None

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
            proposal = self.actions.execute(action, state.service or "unknown", clearance)
            state.executed_actions.append(proposal)
            if state.service:  # approver clearance is re-checked in approve()
                state.metadata["pending_action"] = {"action": action, "target": state.service}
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
            "pending_action": state.metadata.get("pending_action"),
        })

    def approve(self, session_id: str, employee_id: str) -> dict[str, Any]:
        """Execute a session's pending remediation after a human engineer approves it.

        Only the action L3 proposed for this session can run, the approver's clearance
        is read from the employee table (never from the request), and each pending
        action runs at most once.

        Args:
            session_id: Session whose L3 proposal is being approved.
            employee_id: Engineer approving the change; needs clearance 4 for restarts.

        Returns:
            The action tool result, or a rejection with a ``reason``.
        """
        records = [record for record in self.memory.records("episodic")
                   if record.get("session_id") == session_id]
        pending = [record["pending_action"] for record in records if record.get("pending_action")]
        if not pending:
            return {"status": "rejected", "reason": "no_pending_action"}
        if any(record.get("approved_by") for record in records):
            return {"status": "rejected", "reason": "already_executed"}
        action, target = pending[-1]["action"], pending[-1]["target"]
        employee = self.ticketing.employee_clearance(employee_id)
        clearance = int(employee["clearance_level"]) if employee and employee["is_active"] else 0
        trace = TraceRecorder(self.trace_dir)
        with trace.span("human_approval", agent="L3", session_id=session_id,
                        approver=employee_id, action=action, target=target):
            result = self.actions.execute(action, target, clearance, approved=True)
        trace.event(f"tool.{action}", status=result["status"], result=result)
        trace.flush(f"{session_id}-approval")
        if result["status"] == "executed":
            note = f"{action} on {target} executed after approval by {employee_id}"
            self.memory.put("episodic", {
                "session_id": session_id, "problem": f"{action} {target}",
                "resolution": note, "status": "resolved", "approved_by": employee_id,
                "source": None,
            })
            self.memory.add_turn(session_id, "assistant", note)
        return result
