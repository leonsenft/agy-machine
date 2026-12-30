"""GitHub GraphQL and webhook payload schema models for the PR watcher."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    StrictBool,
)
from pydantic.alias_generators import to_camel

OPEN_PRS_QUERY = """
query($owner: String!, $repo: String!, $cursor: String) {
  repository(owner: $owner, name: $repo) {
    defaultBranchRef { name }
    pullRequests(states: OPEN, first: 50, after: $cursor, orderBy: {field: UPDATED_AT, direction: DESC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        number
        title
        url
        isDraft
        isCrossRepository
        author { login }
        baseRefName
        headRefName
        headRefOid
        mergeStateStatus
        reviewDecision
        latestOpinionatedReviews(first: 100, writersOnly: true) {
          nodes {
            state
            author { login }
            authorCanPushToRepository
          }
        }
        reviews(last: 30) {
          nodes {
            databaseId
            state
            submittedAt
            author { login }
            authorAssociation
            authorCanPushToRepository
            body
          }
        }
        comments(last: 30) {
          nodes {
            databaseId
            createdAt
            author { login }
            authorAssociation
            body
          }
        }
        reviewThreads(first: 100) {
          nodes {
            id
            isResolved
            path
            line
            rootComments: comments(first: 1) {
              nodes {
                databaseId
              }
            }
            comments(last: 30) {
              nodes {
                databaseId
                createdAt
                author { login }
                authorAssociation
                body
              }
            }
          }
        }
        commits(last: 1) {
          nodes {
            commit {
              oid
              statusCheckRollup {
                state
                contexts(first: 100) {
                  pageInfo { hasNextPage }
                  nodes {
                    __typename
                    ... on CheckRun { name status conclusion detailsUrl }
                    ... on StatusContext { context state targetUrl }
                  }
                }
              }
            }
          }
        }
      }
    }
  }
}
""".strip()


def _drop_none(value: Any) -> Any:
    if value is None:
        return []
    if isinstance(value, list):
        return [item for item in value if item is not None]
    return value


def _unwrap_field(*keys: str) -> Any:
    def _validator(value: Any) -> Any:
        if isinstance(value, dict):
            for key in keys:
                if key in value:
                    return value[key]
        return value

    return _validator


type Nodes[T] = Annotated[
    list[T], BeforeValidator(_drop_none), BeforeValidator(_unwrap_field("nodes"))
]
type AuthorLogin = Annotated[str | None, BeforeValidator(_unwrap_field("login"))]


class _GraphQLModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, frozen=True
    )


class PageInfo(_GraphQLModel):
    has_next_page: bool = False
    end_cursor: str | None = None


class Connection[T](_GraphQLModel):
    page_info: PageInfo = Field(default_factory=PageInfo)
    nodes: Annotated[list[T], BeforeValidator(_drop_none)] = Field(default_factory=list)


class Review(_GraphQLModel):
    database_id: int | None = None
    state: str = ""
    submitted_at: str | None = None
    author: AuthorLogin = None
    author_association: str = ""
    author_can_push_to_repository: bool = False
    body: str = ""


class Comment(_GraphQLModel):
    database_id: int | None = None
    created_at: str = ""
    author: AuthorLogin = None
    author_association: str = ""
    body: str = ""


class ReviewThread(_GraphQLModel):
    id: str = ""
    is_resolved: bool = False
    path: str = ""
    line: int | None = None
    root_comments: Nodes[
        Annotated[
            int | None, BeforeValidator(_unwrap_field("databaseId", "database_id"))
        ]
    ] = Field(default_factory=list)
    comments: Nodes[Comment] = Field(default_factory=list)


class CheckRun(_GraphQLModel):
    typename: Literal["CheckRun"] = Field(default="CheckRun", alias="__typename")
    name: str = ""
    status: str = ""
    conclusion: str | None = None
    details_url: str | None = None


class StatusContext(_GraphQLModel):
    typename: Literal["StatusContext"] = Field(
        default="StatusContext", alias="__typename"
    )
    context: str = ""
    state: str = ""
    target_url: str | None = None


type StatusCheckContext = Annotated[
    CheckRun | StatusContext, Field(discriminator="typename")
]


class StatusCheckRollup(_GraphQLModel):
    state: str = ""
    contexts: Connection[StatusCheckContext] = Field(default_factory=Connection)


class Commit(_GraphQLModel):
    oid: str = ""
    status_check_rollup: StatusCheckRollup | None = None


class PullRequest(_GraphQLModel):
    number: int
    title: str = ""
    url: str = ""
    is_draft: bool = False
    is_cross_repository: bool = False
    author: AuthorLogin = None
    base_ref_name: str = ""
    head_ref_name: str = ""
    head_ref_oid: str = ""
    merge_state_status: str | None = None
    review_decision: str | None = None
    latest_opinionated_reviews: Nodes[Review] = Field(default_factory=list)
    reviews: Nodes[Review] = Field(default_factory=list)
    comments: Nodes[Comment] = Field(default_factory=list)
    review_threads: Nodes[ReviewThread] = Field(default_factory=list)
    commits: Nodes[Annotated[Commit, BeforeValidator(_unwrap_field("commit"))]] = Field(
        default_factory=list
    )


class RepositoryOpenPrsPage(_GraphQLModel):
    default_branch: Annotated[str | None, BeforeValidator(_unwrap_field("name"))] = (
        Field(default=None, alias="defaultBranchRef")
    )
    pull_requests: Connection[PullRequest] = Field(default_factory=Connection)


def _unwrap_issue_is_pr(value: Any) -> Any:
    if isinstance(value, dict):
        pr = value.get("pull_request")
        if pr is not None and not isinstance(pr, dict):
            raise ValueError("issue.pull_request must be an object")
        return pr is not None
    return value


class WebhookPayload(BaseModel):
    model_config = ConfigDict(populate_by_name=True, frozen=True)

    action: str = ""
    repository: Annotated[
        str,
        BeforeValidator(_unwrap_field("full_name")),
        PlainSerializer(lambda v: {"full_name": v}),
    ] = ""
    issue_is_pull_request: Annotated[
        StrictBool,
        BeforeValidator(_unwrap_issue_is_pr),
        PlainSerializer(lambda v: {"pull_request": {}} if v else {}),
    ] = Field(default=False, alias="issue")
