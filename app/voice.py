"""LiveKit voice agent with a bounded deterministic incident-resolution core."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
from time import perf_counter
from typing import Any

from livekit.agents import Agent, AgentServer, AgentSession, JobContext, ModelSettings, llm
from livekit.plugins import openai

from app.factory import build_swarm
from app.models import IncidentState

logger = logging.getLogger(__name__)


class VoiceIncidentHandler:
    """Resolve spoken incidents while preserving only delivered assistant speech."""

    def __init__(self) -> None:
        self.swarm = build_swarm()

    def respond(
        self, transcript: str, session_id: str, employee_id: str | None = None
    ) -> dict[str, Any]:
        started = perf_counter()
        state = IncidentState(message=transcript, session_id=session_id, employee_id=employee_id)
        result = self.swarm.handle(state, persist_assistant=False)
        latency_ms = round((perf_counter() - started) * 1000, 2)
        result.metadata["voice_pipeline_latency_ms"] = latency_ms
        self._append_voice_trace(session_id, latency_ms, result.cache_hit)
        return {"text": result.response, "latency_ms": latency_ms, "state": result.to_dict()}

    def record_delivered(self, session_id: str, text: str, interrupted: bool) -> None:
        """Store LiveKit's actual playout transcript, never unspoken generated content."""
        if text.strip():
            self.swarm.memory.add_turn(
                session_id, "assistant", text.strip(), interrupted=interrupted
            )

    def mark_interrupted(self, session_id: str, delivered_text: str) -> None:
        """Compatibility hook used by direct tests and non-LiveKit callers."""
        self.record_delivered(session_id, delivered_text, interrupted=True)

    def _append_voice_trace(self, session_id: str, latency_ms: float, cache_hit: bool) -> None:
        path = Path(self.swarm.trace_dir) / f"{session_id}.json"
        try:
            events = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
            events.append({
                "name": "voice_pipeline",
                "status": "ok",
                "duration_ms": latency_ms,
                "metadata": {"cache_hit": cache_hit, "target_ms": 2000},
            })
            path.write_text(json.dumps(events, indent=2), encoding="utf-8")
        except (OSError, json.JSONDecodeError):
            pass  # voice response must not fail because trace storage is unavailable


class IncidentVoiceAgent(Agent):
    """LiveKit agent backed by the deterministic incident swarm."""

    def __init__(self, handler: VoiceIncidentHandler, session_id: str) -> None:
        super().__init__(
            instructions=(
                "You are Zuu Crew's voice incident responder. Replies come from the bounded "
                "incident swarm and must remain concise when spoken."
            ),
            # LiveKit requires a configured LLM before it will invoke even an overridden
            # llm_node. The custom node below remains the response source, so this model
            # is only the pipeline capability marker and is not called for incident turns.
            llm=openai.LLM(model=os.getenv("VOICE_LLM_MODEL", "gpt-4o-mini")),
            allow_interruptions=True,
        )
        self.handler = handler
        self.session_id = session_id

    async def on_enter(self) -> None:
        await self.session.say(
            "Zuu Crew incident response is ready. Please describe the affected service and symptom.",
            allow_interruptions=True,
        )

    async def llm_node(
        self,
        chat_ctx: llm.ChatContext,
        tools: list[llm.Tool],
        model_settings: ModelSettings,
    ) -> str:
        del tools, model_settings
        user_messages = [item for item in chat_ctx.items if getattr(item, "role", None) == "user"]
        transcript = (user_messages[-1].text_content or "") if user_messages else ""
        if not transcript.strip():
            return "I did not hear an incident description. Please try again."
        logger.info("processing voice incident for session %s", self.session_id)
        try:
            result = await asyncio.to_thread(
                self.handler.respond, transcript, self.session_id, None
            )
            response = str(result.get("text", "")).strip()
            if not response:
                logger.error("voice incident returned an empty response")
                return "I completed the investigation but could not produce a spoken response."
            logger.info(
                "voice response ready for session %s in %s ms",
                self.session_id,
                result.get("latency_ms", "unknown"),
            )
            return response
        except Exception:
            logger.exception("voice incident processing failed for session %s", self.session_id)
            return (
                "I could not complete the automated investigation safely. "
                "A human engineer has been notified."
            )


async def livekit_entrypoint(ctx: JobContext) -> None:
    """Start one voice session; module scope keeps it forkserver-pickleable."""
    handler = VoiceIncidentHandler()
    session_id = ctx.room.name
    session = AgentSession(
        stt=openai.STT(model=os.getenv("VOICE_STT_MODEL", "gpt-4o-mini-transcribe")),
        tts=openai.TTS(
            model=os.getenv("VOICE_TTS_MODEL", "tts-1"),
            voice=os.getenv("VOICE_TTS_VOICE", "alloy"),
        ),
        max_tool_steps=3,
        min_endpointing_delay=0.25,
        allow_interruptions=True,
        # Interim STT hypotheses can cancel deterministic work before its text reaches TTS.
        # Waiting for the committed user turn makes every spoken incident produce one reply.
        preemptive_generation=False,
    )

    @session.on("conversation_item_added")
    def on_conversation_item(event: Any) -> None:
        item = event.item
        if getattr(item, "role", None) == "assistant":
            handler.record_delivered(
                session_id,
                getattr(item, "text_content", ""),
                bool(getattr(item, "interrupted", False)),
            )

    await session.start(agent=IncidentVoiceAgent(handler, session_id), room=ctx.room)


def create_livekit_server() -> Any:
    """Create the runnable LiveKit AgentServer without connecting at import time."""
    server = AgentServer()
    server.rtc_session(agent_name="zuucrew-incident-swarm")(livekit_entrypoint)
    return server


def main() -> None:
    """Run `python -m app.voice console|dev|start` using the LiveKit CLI."""
    from livekit.agents import cli

    cli.run_app(create_livekit_server())


if __name__ == "__main__":
    main()
