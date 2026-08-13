from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.memory import MemoryStore, similarity


class MemoryTest(unittest.TestCase):
    def test_similarity_prefers_relevant_text(self) -> None:
        self.assertGreater(similarity("redis oom", "redis OOM memory"), similarity("redis oom", "broken laptop"))

    def test_procedural_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = MemoryStore(Path(directory))
            store.put("procedural", {"problem": "redis oom", "resolution": "set maxmemory"})
            self.assertEqual(store.search("procedural", "redis memory")[0]["resolution"], "set maxmemory")


if __name__ == "__main__":
    unittest.main()

