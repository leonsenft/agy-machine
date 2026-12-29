"""Persisted watcher state models (state.json)."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, BeforeValidator, Field, PlainSerializer

type SortedSet[T] = Annotated[
    set[T],
    BeforeValidator(lambda v: set() if v is None else v),
    PlainSerializer(sorted),
]


class PrState(BaseModel):
    initialized: bool = False
    conversation_id: str | None = None
    seen_review_ids: SortedSet[int] = Field(default_factory=set)
    seen_review_comment_ids: SortedSet[int] = Field(default_factory=set)
    seen_issue_comment_ids: SortedSet[int] = Field(default_factory=set)
    reported_ci_failure_shas: SortedSet[str] = Field(default_factory=set)
    reported_merge_ready_shas: SortedSet[str] = Field(default_factory=set)


class StateFile(BaseModel):
    prs: dict[str, PrState] = Field(default_factory=dict)
