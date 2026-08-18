from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.memory import MemoryStore, similarity
from scripts.distill_memory import build_memory, distill


class MemoryTest(unittest.TestCase):
    def test_similarity_prefers_relevant_text(self) -> None:
        self.assertGreater(similarity("redis oom", "redis OOM memory"), similarity("redis oom", "broken laptop"))

    def test_procedural_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = MemoryStore(Path(directory))
            store.put("procedural", {"problem": "redis oom", "resolution": "set maxmemory"})
            self.assertEqual(store.search("procedural", "redis memory")[0]["resolution"], "set maxmemory")

    def test_distillation_skips_an_unchanged_source_version(self) -> None:
        transcript = {
            "transcript_id": "TXN-TEST",
            "ticket_type": "access_identity",
            "messages": [
                {"role": "user", "text": "My VPN will not connect"},
                {"role": "agent", "text": "Reset the stale VPN session"},
            ],
            "satisfaction_score": 5,
            "_source_uri": "s3://test/transcript.json",
            "_source_version": "etag-1",
        }
        with tempfile.TemporaryDirectory() as directory:
            store = MemoryStore(Path(directory))
            with patch("scripts.distill_memory.distill_with_llm", side_effect=distill):
                self.assertEqual(build_memory([transcript], store), 1)
                self.assertEqual(build_memory([transcript], store), 0)
            lines = (store.root / "procedural.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1)
            recreated = MemoryStore(store.root)
            self.assertTrue(
                recreated.source_processed("s3://test/transcript.json", "etag-1")
            )

    def test_distillation_ignores_corpus_manifest(self) -> None:
        manifest = {
            "total_transcripts": 1110,
            "_source_uri": "s3://test/_manifest.json",
            "_source_version": "manifest-etag",
        }
        with tempfile.TemporaryDirectory() as directory:
            store = MemoryStore(Path(directory))
            self.assertEqual(build_memory([manifest], store), 0)
            self.assertEqual(store.records("procedural"), [])


if __name__ == "__main__":
    unittest.main()
