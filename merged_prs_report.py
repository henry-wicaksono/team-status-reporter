#!/usr/bin/env python3
"""List PRs merged to main between two dates for selected authors.

This script uses the GitHub CLI (`gh`) for authentication and the GitHub
GraphQL Search API for pagination.

Example:
    python3 merged_prs_report.py --start 2026-01-01 --end 2026-01-31
    python3 merged_prs_report.py --start 2026-01-01 --end 2026-01-31 --format csv
    python3 merged_prs_report.py --repo GDP-ADMIN/gl-sdk --start 2026-01-01 --end 2026-01-31 --format json
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass, asdict
from typing import Any, Iterable

DEFAULT_REPO = "GDP-ADMIN/gl-sdk"
DEFAULT_BASE = "main"
DEFAULT_AUTHORS = (
    "henry-wicaksono",
    "kevin-yauris",
    "denayaraha",
    "delfianura",
)

GRAPHQL_QUERY = r"""
query($searchQuery: String!, $cursor: String) {
  search(type: ISSUE, query: $searchQuery, first: 100, after: $cursor) {
    issueCount
    pageInfo {
      hasNextPage
      endCursor
    }
    nodes {
      ... on PullRequest {
        number
        title
        url
        mergedAt
        baseRefName
        headRefName
        additions
        deletions
        changedFiles
        author {
          login
        }
        mergeCommit {
          oid
        }
      }
    }
  }
}
"""


@dataclass(frozen=True)
class PullRequest:
    number: int
    title: str
    author: str
    merged_at: str
    url: str
    base: str
    head: str
    additions: int
    deletions: int
    changed_files: int
    merge_commit: str | None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "List pull requests merged to a base branch between two dates, "
            "filtered to selected authors."
        )
    )
    parser.add_argument(
        "--repo",
        default=DEFAULT_REPO,
        help=f"GitHub repository as OWNER/REPO. Default: {DEFAULT_REPO}",
    )
    parser.add_argument(
        "--base",
        action="append",
        default=None,
        help=(
            "Base branch merged into. May be repeated or comma-separated. "
            f"Default: {DEFAULT_BASE}"
        ),
    )
    parser.add_argument(
        "--start",
        help="Start date, inclusive for merged PRs. Use YYYY-MM-DD or an ISO-8601 timestamp.",
    )
    parser.add_argument(
        "--end",
        help="End date, inclusive for merged PRs. Use YYYY-MM-DD or an ISO-8601 timestamp.",
    )
    parser.add_argument(
        "--status",
        choices=("merged", "open"),
        default="merged",
        help="PR status to query. Merged requires --start and --end; open ignores dates. Default: merged",
    )
    parser.add_argument(
        "--author",
        dest="authors",
        action="append",
        help=(
            "GitHub login to include. May be repeated. "
            f"Default: {', '.join(DEFAULT_AUTHORS)}"
        ),
    )
    parser.add_argument(
        "--format",
        choices=("table", "json", "csv", "markdown"),
        default="table",
        help="Output format. Default: table",
    )
    parser.add_argument(
        "--output",
        help="Write output to this file instead of stdout.",
    )
    return parser.parse_args()


def normalize_date_for_search(value: str, *, end_of_day: bool = False) -> str:
    """Return a GitHub-search-compatible date or timestamp.

    For plain dates, GitHub's `merged:START..END` syntax treats dates as whole
    days. For timestamps, pass through the ISO-ish value after validating that
    it parses.
    """
    value = value.strip()
    if not value:
        raise ValueError("date cannot be empty")

    try:
        parsed_date = dt.date.fromisoformat(value)
        return parsed_date.isoformat()
    except ValueError:
        pass

    # Accept common ISO-8601 timestamp forms. GitHub search accepts timestamps
    # such as 2026-01-01T00:00:00Z.
    candidate = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        dt.datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise ValueError(
            f"invalid date/timestamp {value!r}; expected YYYY-MM-DD or ISO-8601"
        ) from exc
    return value


def ensure_gh_available() -> None:
    if not shutil.which("gh"):
        raise RuntimeError("GitHub CLI `gh` was not found on PATH")


def run_gh_graphql(query: str, cursor: str | None) -> dict[str, Any]:
    cmd = [
        "gh",
        "api",
        "graphql",
        "-f",
        f"query={GRAPHQL_QUERY}",
        "-F",
        f"searchQuery={query}",
    ]
    if cursor:
        cmd.extend(["-F", f"cursor={cursor}"])

    completed = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if completed.returncode != 0:
        raise RuntimeError(
            "gh GraphQL request failed\n"
            f"Command: {' '.join(cmd[:4])} ...\n"
            f"STDOUT:\n{completed.stdout}\n"
            f"STDERR:\n{completed.stderr}"
        )
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"gh returned non-JSON output: {completed.stdout[:500]}") from exc


def build_search_query(repo: str, base: str, author: str, *, status: str, start: str | None = None, end: str | None = None) -> str:
    if status == "merged":
        if not start or not end:
            raise ValueError("start and end are required for merged PR queries")
        return (
            f"repo:{repo} is:pr is:merged base:{base} "
            f"merged:{start}..{end} author:{author}"
        )
    if status == "open":
        return f"repo:{repo} is:pr is:open base:{base} author:{author}"
    raise ValueError(f"unsupported status: {status}")


def fetch_prs_for_author(repo: str, base: str, start: str | None, end: str | None, author: str, *, status: str = "merged") -> list[PullRequest]:
    prs: list[PullRequest] = []
    cursor: str | None = None
    search_query = build_search_query(repo, base, author, status=status, start=start, end=end)

    while True:
        payload = run_gh_graphql(search_query, cursor)
        search = payload.get("data", {}).get("search")
        if not search:
            raise RuntimeError(f"Unexpected GraphQL response: {json.dumps(payload)[:1000]}")

        for node in search.get("nodes", []):
            if not node:
                continue
            author_login = (node.get("author") or {}).get("login") or ""
            prs.append(
                PullRequest(
                    number=int(node["number"]),
                    title=node.get("title") or "",
                    author=author_login,
                    merged_at=node.get("mergedAt") or "",
                    url=node.get("url") or "",
                    base=node.get("baseRefName") or "",
                    head=node.get("headRefName") or "",
                    additions=int(node.get("additions") or 0),
                    deletions=int(node.get("deletions") or 0),
                    changed_files=int(node.get("changedFiles") or 0),
                    merge_commit=(node.get("mergeCommit") or {}).get("oid"),
                )
            )

        page_info = search.get("pageInfo") or {}
        if not page_info.get("hasNextPage"):
            break
        cursor = page_info.get("endCursor")

    return prs


def parse_base_branches(raw: Iterable[str] | str) -> list[str]:
    if isinstance(raw, str):
        values = [raw]
    else:
        values = list(raw)

    bases: list[str] = []
    seen: set[str] = set()
    for value in values:
        for branch in (part.strip() for part in str(value).split(",")):
            if not branch:
                continue
            if branch not in seen:
                bases.append(branch)
                seen.add(branch)

    if not bases:
        raise ValueError("at least one base branch is required")
    return bases


def fetch_prs(repo: str, bases: Iterable[str], start: str | None, end: str | None, authors: Iterable[str], *, status: str = "merged") -> list[PullRequest]:
    by_number: dict[int, PullRequest] = {}
    base_list = list(bases)
    for author in authors:
        for base in base_list:
            for pr in fetch_prs_for_author(repo, base, start, end, author, status=status):
                by_number[pr.number] = pr
    if status == "open":
        return sorted(by_number.values(), key=lambda pr: (pr.author, pr.number))
    return sorted(by_number.values(), key=lambda pr: (pr.merged_at, pr.number))


def format_table(prs: list[PullRequest]) -> str:
    if not prs:
        return "No matching PRs found."

    headers = ["PR", "Merged At", "Author", "Files", "+", "-", "Title"]
    rows = [
        [
            f"#{pr.number}",
            pr.merged_at[:10],
            pr.author,
            str(pr.changed_files),
            str(pr.additions),
            str(pr.deletions),
            pr.title,
        ]
        for pr in prs
    ]
    widths = [len(header) for header in headers]
    for row in rows:
        for index, value in enumerate(row):
            widths[index] = max(widths[index], len(value))

    def render_row(row: list[str]) -> str:
        return "  ".join(value.ljust(widths[index]) for index, value in enumerate(row))

    lines = [render_row(headers), render_row(["-" * width for width in widths])]
    lines.extend(render_row(row) for row in rows)
    lines.append("")
    lines.append(f"Total PRs: {len(prs)}")
    return "\n".join(lines)


def format_markdown(prs: list[PullRequest]) -> str:
    lines = ["| PR | Merged At | Author | Files | + | - | Title |", "|---|---|---|---:|---:|---:|---|"]
    for pr in prs:
        title = pr.title.replace("|", "\\|")
        lines.append(
            f"| [#{pr.number}]({pr.url}) | {pr.merged_at[:10]} | {pr.author} | "
            f"{pr.changed_files} | {pr.additions} | {pr.deletions} | {title} |"
        )
    lines.append("")
    lines.append(f"Total PRs: {len(prs)}")
    return "\n".join(lines)


def write_csv(prs: list[PullRequest], output_file: Any) -> None:
    fieldnames = [
        "number",
        "title",
        "author",
        "merged_at",
        "url",
        "base",
        "head",
        "additions",
        "deletions",
        "changed_files",
        "merge_commit",
    ]
    writer = csv.DictWriter(output_file, fieldnames=fieldnames)
    writer.writeheader()
    for pr in prs:
        writer.writerow(asdict(pr))


def render_output(prs: list[PullRequest], fmt: str) -> str:
    if fmt == "json":
        return json.dumps([asdict(pr) for pr in prs], indent=2)
    if fmt == "markdown":
        return format_markdown(prs)
    if fmt == "table":
        return format_table(prs)
    raise ValueError(f"unsupported text format: {fmt}")


def main() -> int:
    args = parse_args()
    authors = tuple(args.authors or DEFAULT_AUTHORS)
    bases = parse_base_branches(args.base or [DEFAULT_BASE])

    try:
        start = normalize_date_for_search(args.start) if args.start else None
        end = normalize_date_for_search(args.end) if args.end else None
        if args.status == "merged" and (not start or not end):
            raise ValueError("--start and --end are required when --status=merged")
        ensure_gh_available()
        prs = fetch_prs(args.repo, bases, start, end, authors, status=args.status)

        if args.format == "csv":
            if args.output:
                with open(args.output, "w", newline="", encoding="utf-8") as output_file:
                    write_csv(prs, output_file)
            else:
                write_csv(prs, sys.stdout)
        else:
            output = render_output(prs, args.format)
            if args.output:
                with open(args.output, "w", encoding="utf-8") as output_file:
                    output_file.write(output)
                    output_file.write("\n")
            else:
                print(output)
    except Exception as exc:  # noqa: BLE001 - command-line script should print clean error
        print(f"error: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
