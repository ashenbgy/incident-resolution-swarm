"""Four-tier memory: short-term, long-term, episodic, procedural, plus CAG."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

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
        self.ingestion_state: dict[str, str] = self._load_json("ingestion_state.json", {})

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

    def records(self, tier: str) -> list[dict[str, Any]]:
        """Return stored tier records for aggregate rebuilding and recovery."""
        if tier not in self.TIERS:
            raise ValueError(f"Unknown memory tier: {tier}")
        path = self.root / f"{tier}.jsonl"
        if not path.exists():
            return []
        records: list[dict[str, Any]] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return records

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

    def source_processed(self, source: str, version: str) -> bool:
        """Return whether this exact source version was already distilled."""
        return self.ingestion_state.get(source) == version

    def mark_sources_processed(self, sources: list[tuple[str, str]]) -> None:
        """Persist completed source versions only after a successful distillation batch."""
        if not sources:
            return
        self.ingestion_state.update(dict(sources))
        target = self.root / "ingestion_state.json"
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.ingestion_state, indent=2), encoding="utf-8")
        temporary.replace(target)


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
        self._processed_sources: dict[str, str] | None = None
        self._ensure_collections()

    def _ensure_collections(self) -> None:
        from qdrant_client.models import Distance, VectorParams

        existing = {item.name for item in self.client.get_collections().collections}
        names = [f"zuucrew_{tier}" for tier in self.TIERS]
        names.extend(("zuucrew_cag", "zuucrew_ingestion"))
        for name in names:
            if name not in existing:
                self.client.create_collection(
                    name,
                    vectors_config=VectorParams(size=256, distance=Distance.COSINE),
                )

    def put(self, tier: str, record: dict[str, Any]) -> None:
        import uuid

        from qdrant_client.models import PointStruct

        super().put(tier, record)  # recoverable local copy
        searchable = " ".join(str(value) for value in record.values())
        if tier == "procedural" and record.get("source"):
            identity = f"{tier}:{record['source']}"
        elif tier == "long_term" and record.get("ticket_type"):
            identity = f"{tier}:{record['ticket_type']}"
        else:
            identity = searchable + tier
        identifier = str(uuid.uuid5(uuid.NAMESPACE_URL, identity))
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

    def records(self, tier: str) -> list[dict[str, Any]]:
        """Read a complete Qdrant tier, falling back to the recoverable local copy."""
        try:
            records: list[dict[str, Any]] = []
            offset = None
            while True:
                points, offset = self.client.scroll(
                    collection_name=f"zuucrew_{tier}",
                    limit=256,
                    offset=offset,
                    with_payload=True,
                    with_vectors=False,
                )
                records.extend(dict(point.payload or {}) for point in points)
                if offset is None:
                    return records
        except Exception:  # noqa: BLE001 - local records remain a recovery path
            return super().records(tier)

    def cag_lookup(self, query: str) -> dict[str, Any] | None:
        """Query the shared Qdrant CAG so every ECS container sees the same cache."""
        try:
            response = self.client.query_points(
                collection_name="zuucrew_cag", query=hashed_embedding(query), limit=1
            )
            if response.points and response.points[0].score >= 0.55:
                hit = response.points[0]
                payload = hit.payload or {}
                return {
                    "question": payload.get("question", ""),
                    "answer": payload.get("answer", ""),
                    "score": hit.score,
                }
        except Exception as exc:  # noqa: BLE001 - local cache remains a safe fallback
            logger.warning("Shared Qdrant CAG lookup failed; using local cache: %s", exc)
        return super().cag_lookup(query)

    def save_cag(self, values: dict[str, str]) -> None:
        """Persist reviewed CAG entries locally and in the shared Qdrant collection."""
        import uuid

        from qdrant_client.models import PointStruct

        super().save_cag(values)
        points = [
            PointStruct(
                id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"cag:{question}")),
                vector=hashed_embedding(question),
                payload={"question": question, "answer": answer},
            )
            for question, answer in values.items()
        ]
        if points:
            self.client.upsert(collection_name="zuucrew_cag", points=points)

    def _load_processed_sources(self) -> dict[str, str]:
        """Load ingestion checkpoints once instead of issuing one request per S3 object."""
        processed: dict[str, str] = {}
        offset = None
        while True:
            points, offset = self.client.scroll(
                collection_name="zuucrew_ingestion",
                limit=256,
                offset=offset,
                with_payload=True,
                with_vectors=False,
            )
            for point in points:
                payload = point.payload or {}
                source = payload.get("source")
                version = payload.get("version")
                if source and version:
                    processed[str(source)] = str(version)
            if offset is None:
                return processed

    def source_processed(self, source: str, version: str) -> bool:
        try:
            if self._processed_sources is None:
                self._processed_sources = self._load_processed_sources()
            return self._processed_sources.get(source) == version
        except Exception:  # noqa: BLE001 - local checkpoint is the recovery path
            return super().source_processed(source, version)

    def mark_sources_processed(self, sources: list[tuple[str, str]]) -> None:
        import uuid

        from qdrant_client.models import PointStruct

        if not sources:
            return
        points = [
            PointStruct(
                id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"ingestion:{source}")),
                vector=hashed_embedding(source),
                payload={"source": source, "version": version},
            )
            for source, version in sources
        ]
        for start in range(0, len(points), 128):
            self.client.upsert(
                collection_name="zuucrew_ingestion", points=points[start:start + 128]
            )
        if self._processed_sources is None:
            self._processed_sources = {}
        self._processed_sources.update(dict(sources))
        super().mark_sources_processed(sources)
