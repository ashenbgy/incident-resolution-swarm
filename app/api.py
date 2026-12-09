"""FastAPI surface for chat, health, memory, and voice webhooks."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.factory import build_swarm
from app.models import IncidentState

app = FastAPI(title="Zuu Crew Incident Swarm", version="1.0.0")
CONSOLE = Path(__file__).parent / "static" / "index.html"
CONSOLE_HTML = CONSOLE.read_text(encoding="utf-8")


class IncidentRequest(BaseModel):
    message: str = Field(min_length=3, max_length=5000)
    employee_id: str | None = Field(default=None, pattern=r"^EMP-\d{4}$")
    session_id: str | None = None


class ApprovalRequest(BaseModel):
    employee_id: str = Field(pattern=r"^EMP-\d{4}$")


@app.get("/", include_in_schema=False)
async def console() -> HTMLResponse:
    return HTMLResponse(CONSOLE_HTML)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "healthy", "service": "incident-swarm"}


@app.post("/v1/incidents")
async def resolve_incident(request: IncidentRequest) -> dict:
    try:
        state = IncidentState(message=request.message, employee_id=request.employee_id)
        if request.session_id:
            state.session_id = request.session_id
        return build_swarm().handle(state).to_dict()
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/v1/incidents/{session_id}/approve")
async def approve_remediation(session_id: str, request: ApprovalRequest) -> dict:
    """Run the remediation L3 proposed for a session once an engineer approves it."""
    # ponytail: approver identity is taken from the request like the rest of this API;
    # put real authentication (SSO/JWT) in front of it before exposing it publicly.
    result = build_swarm().approve(session_id, request.employee_id)
    codes = {"no_pending_action": 404, "insufficient_clearance": 403, "already_executed": 409,
             "action_not_allowlisted": 403}
    if result["status"] == "rejected":
        raise HTTPException(status_code=codes.get(result["reason"], 409), detail=result)
    return result


@app.get("/v1/sessions/{session_id}")
async def session(session_id: str) -> dict:
    swarm = build_swarm()
    return {"session_id": session_id, "turns": swarm.memory.conversation(session_id)}
