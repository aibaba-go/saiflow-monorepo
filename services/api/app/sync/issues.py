from dataclasses import asdict, dataclass, field
from typing import Literal

from app.errors import AppError


@dataclass(frozen=True)
class Issue:
    code: str
    location: str
    message: str
    fix: str | None = None
    params: dict = field(default_factory=dict)
    line: int | None = None
    column: int | None = None
    severity: Literal["error", "warning"] = "error"


class IssueError(Exception):
    def __init__(self, issue: Issue):
        super().__init__(issue.code)
        self.issue = issue


def issues_error(issues: list[Issue]) -> AppError:
    return AppError(
        422,
        "sync_rule_invalid",
        "error.sync_rule_invalid",
        details={
            "errors": [asdict(i) for i in issues if i.severity == "error"],
            "warnings": [asdict(i) for i in issues if i.severity == "warning"],
        },
    )
