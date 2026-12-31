"""Actionable PR lifecycle event models emitted by the watcher."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class _EventModel(BaseModel):
    model_config = ConfigDict(frozen=True)


class FailedCheck(_EventModel):
    name: str
    conclusion: str | None = None
    url: str | None = None


class FeedbackReview(_EventModel):
    database_id: int
    author: str | None = None
    state: str = ""
    submitted_at: str | None = None
    body: str = ""


class ThreadComment(_EventModel):
    thread_id: str = ""
    root_comment_id: int | None = None
    database_id: int
    path: str = ""
    line: int | None = None
    author: str | None = None
    created_at: str = ""
    body: str = ""


class PrComment(_EventModel):
    database_id: int
    author: str | None = None
    created_at: str = ""
    body: str = ""


class ReviewFeedbackEvent(_EventModel):
    type: Literal["REVIEW_FEEDBACK"] = "REVIEW_FEEDBACK"
    reviews: list[FeedbackReview] = Field(default_factory=list)
    thread_comments: list[ThreadComment] = Field(default_factory=list)
    pr_comments: list[PrComment] = Field(default_factory=list)
    unresolved_threads: int = 0


class CiFailedEvent(_EventModel):
    type: Literal["CI_FAILED"] = "CI_FAILED"
    failed_checks: list[FailedCheck] = Field(default_factory=list)


class ReadyToMergeEvent(_EventModel):
    type: Literal["READY_TO_MERGE"] = "READY_TO_MERGE"
    approvers: list[str] = Field(default_factory=list)
    ci_state: str = "SUCCESS"
    merge_state_status: str | None = None
    unresolved_threads: int = 0


type PrEvent = ReviewFeedbackEvent | CiFailedEvent | ReadyToMergeEvent

_PR_EVENTS_ADAPTER = TypeAdapter(Sequence[PrEvent])


def dump_pr_events_json(events: Sequence[PrEvent], *, indent: int | None = 2) -> str:
    return _PR_EVENTS_ADAPTER.dump_json(events, indent=indent).decode("utf-8")
