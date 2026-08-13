"""Four-tier memory: short-term, long-term, episodic, procedural, plus CAG."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_-]+", re.IGNORECASE)
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "have",
    "i", "in", "is", "it", "my", "of", "on", "or", "that", "the", "this", "to", "was",
    "with", "something", "thing", "weird", "happening",
}


def tokens(text: str) -> Counter[str]:
    """Create a lightweight lexical embedding suitable for an offline fallback."""
    return Counter(
        word.lower() for word in TOKEN_RE.findall(text) if word.lower() not in STOPWORDS
    )


def similarity(query: str, document: str) -> float:
    """Return cosine similarity between two sparse token vectors."""
    left, right = tokens(query), tokens(document)
    if not left or not right:
        return 0.0
    numerator = sum(value * right.get(key, 0) for key, value in left.items())
    denominator = math.sqrt(sum(v * v for v in left.values())) * math.sqrt(
        sum(v * v for v in right.values())
    )
    return numerator / denominator if denominator else 0.0


class MemoryStore:
    """Durable JSONL fallback that mirrors the production Qdrant memory contract."""

    TIERS = ("long_term", "episodic", "procedural")

    def __init__(self, root: Path, runbooks_dir: Path = Path("runbooks")) -> None:
        self.root = root
        self.runbooks_dir = runbooks_dir
        self.root.mkdir(parents=True, exist_ok=True)
        self.sessions: dict[str, list[dict[str, str]]] = self._load_json("sessions.json", {})
        self.cag = self._load_json("cag.json", {})

    def _load_json(self, name: str, default: Any) -> Any:
        path = self.root / name
        if not path.exists():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return default

    def add_turn(self, session_id: str, role: str, text: str, interrupted: bool = False) -> None:
        """Store only content actually delivered to preserve barge-in integrity."""
        if interrupted:
            text = f"[interrupted] {text}"
        self.sessions.setdefault(session_id, []).append({"role": role, "text": text})
        (self.root / "sessions.json").write_text(json.dumps(self.sessions, indent=2), encoding="utf-8")

    def conversation(self, session_id: str) -> list[dict[str, str]]:
        return list(self.sessions.get(session_id, []))

    def put(self, tier: str, record: dict[str, Any]) -> None:
        """Append a memory record to a validated durable tier."""
        if tier not in self.TIERS:
            raise ValueError(f"Unknown memory tier: {tier}")
        with (self.root / f"{tier}.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")

    def search(
        self, tier: str, query: str, limit: int = 3, min_score: float = 0.16
    ) -> list[dict[str, Any]]:
        """Rank memories lexically; Qdrant can replace this through the same interface."""
        path = self.root / f"{tier}.jsonl"
        if not path.exists():
            return []
        scored: list[tuple[float, dict[str, Any]]] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            searchable = " ".join(str(value) for value in item.values())
            score = similarity(query, searchable)
            if score >= min_score:
                item["score"] = round(score, 4)
                scored.append((score, item))
        return [item for _, item in sorted(scored, key=lambda pair: pair[0], reverse=True)[:limit]]

    def search_runbooks(
        self, query: str, limit: int = 2, min_score: float = 0.10
    ) -> list[dict[str, Any]]:
        """Retrieve authored runbooks with their exact source paths."""
        scored: list[tuple[float, dict[str, Any]]] = []
        for path in self.runbooks_dir.glob("*.md"):
            content = path.read_text(encoding="utf-8")
            score = similarity(query, content)
            if score >= min_score:
                scored.append((score, {"source": str(path), "content": content, "score": round(score, 4)}))
        return [item for _, item in sorted(scored, key=lambda pair: pair[0], reverse=True)[:limit]]

    def cag_lookup(self, query: str) -> dict[str, Any] | None:
        """Find an FAQ answer only above a conservative similarity threshold."""
        matches = [(similarity(query, key), value, key) for key, value in self.cag.items()]
        if not matches:
            return None
        score, value, key = max(matches, key=lambda item: item[0])
        return {"question": key, "answer": value, "score": score} if score >= 0.55 else None

    def save_cag(self, values: dict[str, str]) -> None:
        self.cag.update(values)
        (self.root / "cag.json").write_text(json.dumps(self.cag, indent=2), encoding="utf-8")


def hashed_embedding(text: str, size: int = 256) -> list[float]:
    """Create a deterministic normalized vector without downloading a model."""
    vector = [0.0] * size
    for token, count in tokens(text).items():
        bucket = int.from_bytes(hashlib.sha256(token.encode("utf-8")).digest()[:4], "big") % size
        vector[bucket] += float(count)
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


class QdrantMemoryStore(MemoryStore):
    """Qdrant-backed durable tiers with local CAG, short-term memory, and fallback."""

    def __init__(self, root: Path, url: str, api_key: str = "",
                 runbooks_dir: Path = Path("runbooks")) -> None:
        super().__init__(root, runbooks_dir)
        from qdrant_client import QdrantClient

        self.client = QdrantClient(url=url, api_key=api_key or None)
        self._ensure_collections()

    def _ensure_collections(self) -> None:
        from qdrant_client.models import Distance, VectorParams

        existing = {item.name for item in self.client.get_collections().collections}
        for tier in self.TIERS:
            name = f"zuucrew_{tier}"
            if name not in existing:
                self.client.create_collection(name, vectors_config=VectorParams(size=256, distance=Distance.COSINE))

    def put(self, tier: str, record: dict[str, Any]) -> None:
        import uuid

        from qdrant_client.models import PointStruct

        super().put(tier, record)  # recoverable local copy
        searchable = " ".join(str(value) for value in record.values())
        identifier = str(uuid.uuid5(uuid.NAMESPACE_URL, searchable + tier))
        self.client.upsert(
            collection_name=f"zuucrew_{tier}",
            points=[PointStruct(id=identifier, vector=hashed_embedding(searchable), payload=record)],
        )

    def search(
        self, tier: str, query: str, limit: int = 3, min_score: float = 0.16
    ) -> list[dict[str, Any]]:
        try:
            response = self.client.query_points(
                collection_name=f"zuucrew_{tier}", query=hashed_embedding(query), limit=limit
            )
            hits = response.points
            return [
                {**(hit.payload or {}), "score": round(hit.score, 4)}
                for hit in hits
                if hit.score >= min_score
            ]
        except Exception:  # noqa: BLE001 - remote vector failure must use local fallback
            return super().search(tier, query, limit, min_score)
