"""Archive game-confirmed events and retrieve them for an individual NPC."""

import unicodedata
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import select

from backend.db_rds import Memory


@dataclass(frozen=True)
class MemoryScope:
    kind: Literal["world", "rescue"]
    scope_id: str
    epoch: int
    player_id: str

    def archive_keys(self):
        keys = {"world_id": None, "rescue_game_id": None, "epoch": self.epoch, "player_id": self.player_id}
        keys[{"world": "world_id", "rescue": "rescue_game_id"}[self.kind]] = self.scope_id
        return keys

    def receipt_keys(self):
        return dict(scope_kind=self.kind, scope_id=self.scope_id, epoch=self.epoch, player_id=self.player_id)


@dataclass(frozen=True)
class ConfirmedEvent:
    event_id: str
    kind: str
    request_id: str
    revision: int
    fact: str
    keywords: tuple[str, ...]
    audience: tuple[str, ...]
    anchor_key: str | None = None


def normalize(value):
    return unicodedata.normalize("NFKC", value).strip().lower()


def archive_confirmed(session, scope: MemoryScope, event: ConfirmedEvent):
    """Write within the caller's transaction, with the owning save row locked."""
    anchor = event.anchor_key or event.event_id
    for npc in dict.fromkeys(event.audience):
        keys = {**scope.archive_keys(), "npc_id": npc, "anchor_key": anchor}
        exists = session.scalar(select(Memory.memory_id).filter_by(**keys))
        if exists is None:
            session.add(Memory(
                **keys, summary_text=event.fact, keywords=list(event.keywords), importance_score=0.90,
                source_kind="RULE", source_request_id=event.request_id, source_event_id=event.event_id,
                event_kind=event.kind, created_revision=event.revision,
            ))


def search(session, scope: MemoryScope, npc_id: str, question: str, *, confirmed_only=False):
    query = select(Memory).filter_by(**scope.archive_keys(), npc_id=npc_id)
    if confirmed_only:
        query = query.where(Memory.source_kind == "RULE")
    normalized = normalize(question)
    hits = []
    for row in session.scalars(query):
        matched = sum(normalize(word) in normalized for word in row.keywords)
        if matched:
            hits.append((matched, row))
    hits.sort(key=lambda item: (
        item[0], item[1].importance_score, item[1].created_revision, item[1].memory_id,
    ), reverse=True)
    return [row for _, row in hits[:3]]


def source(row):
    return {
        "memory_id": row.memory_id, "summary_text": row.summary_text,
        "source_kind": row.source_kind, "event_kind": row.event_kind,
        "source_request_id": row.source_request_id, "source_event_id": row.source_event_id,
        "created_revision": row.created_revision,
    }
