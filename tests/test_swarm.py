"""Core workflow tests use only the Python standard library."""

from __future__ import annotations

import json
import pickle
import tempfile
import unittest
from pathlib import Path

from app.database import OperationsDatabase
from app.memory import MemoryStore
from app.models import IncidentState
from app.orchestrator import IncidentSwarm
from app.tools import ActionTools, ObservabilityTools, TicketingTools
from app.voice import livekit_entrypoint

SCHEMA = """
CREATE TABLE employees(id TEXT PRIMARY KEY, name TEXT, role TEXT, division_id TEXT, clearance_level INT, is_active BOOL);
CREATE TABLE services(id TEXT PRIMARY KEY, name TEXT, status TEXT, version TEXT, last_deploy TEXT);
CREATE TABLE assets_inventory(id TEXT PRIMARY KEY, name TEXT, asset_type TEXT, status TEXT, owner_id TEXT, cpu_usage_percent INT, memory_usage_percent INT, location TEXT, last_health_check TEXT);
CREATE TABLE incident_history(id TEXT PRIMARY KEY, title TEXT, ticket_type TEXT, severity TEXT, resolved_by TEXT, resolution_notes TEXT, resolution_time_minutes INT, occurred_at TEXT, resolved_at TEXT, affected_service TEXT, root_cause TEXT);
CREATE TABLE live_tickets(id TEXT PRIMARY KEY, reported_by TEXT, issue_description TEXT, ticket_type TEXT, severity TEXT, status TEXT, assigned_to TEXT, created_at TEXT, resolved_at TEXT, resolution_notes TEXT);
INSERT INTO employees VALUES ('EMP-0001','Dev','SRE','DIV-002',4,1);
INSERT INTO services VALUES ('SVC-001','redis-cluster','offline','v1','2026-01-01');
INSERT INTO assets_inventory VALUES ('AST-001','prod-cache-01','server','degraded','EMP-0001',95,99,'eu-west-1','2026-01-01');
INSERT INTO incident_history VALUES ('INC-001','Redis restarted with memory limit','critical_outage','critical','EMP-0001','Set maxmemory to 4GB and allkeys-lru, then restarted Redis.',43,'2025-01-01','2025-01-01','redis-cluster','resource_exhaustion');
"""


class SwarmTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        sql = root / "seed.sql"
        sql.write_text(SCHEMA, encoding="utf-8")
        database = OperationsDatabase(root / "test.db", sql)
        runbooks = root / "runbooks"
        runbooks.mkdir()
        (runbooks / "redis.md").write_text("# Redis OOM\nSet maxmemory and allkeys-lru after approval.", encoding="utf-8")
        (runbooks / "asset.md").write_text(
            "# Asset Diagnosis and Replacement\nDiagnose hardware and replace the device after approval.",
            encoding="utf-8",
        )
        self.memory = MemoryStore(root / "memory", runbooks)
        self.swarm = IncidentSwarm(TicketingTools(database), ObservabilityTools(database),
                                   ActionTools(database), self.memory, root / "traces", 3)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_critical_outage_runs_all_specialists_and_cites_runbook(self) -> None:
        result = self.swarm.handle(IncidentState(
            message="Redis is out of memory and down on prod-cache-01", employee_id="EMP-0001"))
        self.assertEqual(result.ticket_type, "critical_outage")
        self.assertEqual(result.agent_path, ["L1_triage", "L2_investigator", "L3_resolution"])
        self.assertTrue(result.requires_human)
        self.assertIn("redis.md", result.response)
        self.assertEqual(result.executed_actions[0]["status"], "proposed")

    def test_cag_short_circuits_full_graph(self) -> None:
        self.memory.save_cag({"how to reset vpn": "Reset instructions"})
        result = self.swarm.handle(IncidentState(message="How to reset VPN?"))
        self.assertTrue(result.cache_hit)
        self.assertEqual(result.agent_path, ["CAG"])
        self.assertEqual(result.response, "Reset instructions")

    def test_ambiguous_input_escalates_gracefully(self) -> None:
        result = self.swarm.handle(IncidentState(message="Something weird is happening"))
        self.assertTrue(result.requires_human)
        self.assertEqual(result.status, "escalated")
        self.assertEqual(result.runbooks, [])
        self.assertIn("enough evidence", result.response)

    def test_asset_incident_cites_asset_runbook(self) -> None:
        result = self.swarm.handle(IncidentState(
            message="My company laptop has a broken screen", employee_id="EMP-0001"
        ))
        self.assertEqual(result.ticket_type, "asset_provisioning")
        self.assertIn("asset.md", result.response)

    def test_barge_in_tags_delivered_content(self) -> None:
        self.memory.add_turn("voice-1", "assistant", "partial answer", interrupted=True)
        self.assertEqual(self.memory.conversation("voice-1")[0]["text"], "[interrupted] partial answer")

    def test_livekit_entrypoint_is_spawn_pickleable(self) -> None:
        self.assertTrue(pickle.dumps(livekit_entrypoint))

    def test_session_memory_survives_store_recreation(self) -> None:
        self.memory.add_turn("persist-1", "user", "auth api is failing")
        recreated = MemoryStore(self.memory.root, self.memory.runbooks_dir)
        self.assertEqual(recreated.conversation("persist-1")[0]["text"], "auth api is failing")

    def test_similar_incident_reuses_episodic_resolution(self) -> None:
        self.memory.put("episodic", {
            "session_id": "prior-checkout",
            "problem": "checkout-api latency from exhausted connection pool",
            "classification": "service_degradation",
            "resolution": "Increase the checkout connection pool after approval",
            "status": "resolved",
            "source": "runbooks/service-degradation.md",
        })
        result = self.swarm.handle(IncidentState(message="checkout-api connection pool is slow"))
        self.assertIn("Increase the checkout connection pool", result.response)

    def test_action_rejects_insufficient_clearance(self) -> None:
        result = self.swarm.actions.execute("restart_service", "redis-cluster", clearance=2, approved=True)
        self.assertEqual(result["reason"], "insufficient_clearance")

    def test_three_failed_tool_attempts_fall_back_and_are_traced(self) -> None:
        def unavailable(_service: str | None) -> dict:
            raise ConnectionError("observability unavailable")

        self.swarm.observability.service_health = unavailable
        state = IncidentState(
            message="Redis is down", employee_id="EMP-0001", session_id="retry-test"
        )
        result = self.swarm.handle(state)
        self.assertEqual(result.retries, 3)
        self.assertEqual(result.status, "escalated")
        trace = json.loads((Path(self.swarm.trace_dir) / "retry-test.json").read_text())
        failed_tools = [event for event in trace if event["name"] == "tool.service_health"]
        self.assertEqual(len(failed_tools), 3)
        self.assertTrue(all(event["status"] == "error" for event in failed_tools))

    def test_approved_restart_executes_once_with_clearance(self) -> None:
        self.swarm.actions.allow_execution = True
        self.swarm.handle(IncidentState(message="Redis is down", session_id="approve"))
        self.assertEqual(self.swarm.approve("approve", "EMP-9999")["reason"],
                         "insufficient_clearance")
        result = self.swarm.approve("approve", "EMP-0001")
        self.assertEqual(result["status"], "executed")
        status = self.swarm.ticketing.database.query(
            "SELECT status FROM services WHERE name = 'redis-cluster'")[0]["status"]
        self.assertEqual(status, "healthy")
        self.assertEqual(self.swarm.approve("approve", "EMP-0001")["reason"], "already_executed")
        self.assertEqual(self.swarm.approve("unknown-session", "EMP-0001")["reason"],
                         "no_pending_action")

    def test_earlier_outage_does_not_reclassify_new_message(self) -> None:
        self.swarm.handle(IncidentState(message="Redis is down", session_id="bleed"))
        result = self.swarm.handle(IncidentState(message="My laptop screen cracked",
                                                 session_id="bleed"))
        self.assertEqual(result.ticket_type, "asset_provisioning")
        self.assertEqual(result.metadata["triage_method"], "keyword")

    def test_ambiguous_follow_up_uses_conversation_history(self) -> None:
        self.swarm.handle(IncidentState(message="Redis is down", session_id="follow"))
        result = self.swarm.handle(IncidentState(message="it is still happening",
                                                 session_id="follow"))
        self.assertEqual(result.ticket_type, "critical_outage")
        self.assertEqual(result.metadata["triage_method"], "history")

    def test_keywords_match_whole_words_only(self) -> None:
        result = self.swarm.handle(IncidentState(message="the download gave feedback"))
        self.assertTrue(result.requires_human)
        self.assertIsNone(result.service)

    def test_ambiguous_message_is_routed_to_small_model(self) -> None:
        calls = []

        def fake_model(message: str, history: str) -> tuple[str, str]:
            calls.append(message)
            return "access_identity", "low"

        self.swarm.model_triage = fake_model
        keyword_hit = self.swarm.handle(IncidentState(message="Redis is down"))
        result = self.swarm.handle(IncidentState(message="I cannot get into the HR portal"))
        self.assertEqual(calls, ["I cannot get into the HR portal"])
        self.assertEqual(keyword_hit.metadata["triage_method"], "keyword")
        self.assertEqual(result.ticket_type, "access_identity")
        self.assertEqual(result.metadata["triage_method"], "model")
        self.assertFalse(result.requires_human)


if __name__ == "__main__":
    unittest.main()
