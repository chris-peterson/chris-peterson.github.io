#!/usr/bin/env python3
"""Export every open and close of the change requests I authored, for the WIP figure.

Reads GitHub pull requests through `gh` and GitLab merge requests through `glab`,
and writes the `{"events": [[epoch, kind, open_after], ...]}` shape that
refresh-figures.py reads: kind 0 for an open, 1 for a close, and `open_after` for
how many stood open once that event landed. Nothing identifying a change request
is written, only when it opened and when it closed.

    python3 scripts/export-cr-events.py /tmp/cr-events.json --gitlab <host> --since 2014-11-12

`--gitlab` defaults to $GITLAB_HOST, the variable glab itself reads. `--since`
drops change requests opened before that date, so the record starts where the
years it is compared against start.
"""

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

PULLS = """query($cursor: String) { viewer { pullRequests(first: 100, after: $cursor) {
  pageInfo { hasNextPage endCursor }
  nodes { createdAt closedAt } } } }"""


def run(args):
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout


def github():
    """(opened, closed-or-None) for every pull request the gh user authored.

    The GraphQL connection rather than search, which stops at a thousand results.
    """
    cursor = None
    while True:
        args = ["gh", "api", "graphql", "-f", f"query={PULLS}"]
        if cursor:
            args += ["-f", f"cursor={cursor}"]
        page = json.loads(run(args))["data"]["viewer"]["pullRequests"]
        for pull in page["nodes"]:
            yield pull["createdAt"], pull["closedAt"]
        if not page["pageInfo"]["hasNextPage"]:
            return
        cursor = page["pageInfo"]["endCursor"]


def gitlab(host):
    """(opened, closed-or-None) for every merge request the glab user created.

    Merge requests from GitLab's early years can be merged or closed with neither
    timestamp recorded. Their last update is the nearest thing to a close the
    API keeps, and leaving them open would carry dozens of long-finished merge
    requests as work in progress for a decade.
    """
    page = 1
    while True:
        rows = json.loads(run(["glab", "api", "--hostname", host,
                               "merge_requests?scope=created_by_me&state=all"
                               f"&per_page=100&page={page}"]))
        for mr in rows:
            closed = mr.get("merged_at") or mr.get("closed_at")
            if not closed and mr["state"] != "opened":
                closed = mr["updated_at"]
            yield mr["created_at"], closed
        if len(rows) < 100:
            return
        page += 1


def epoch(stamp):
    return int(datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp())


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("out", type=Path, help="where to write the events JSON")
    parser.add_argument("--gitlab", action="append", default=[],
                        help="a GitLab host to read (repeatable; default $GITLAB_HOST)")
    parser.add_argument("--since", help="drop change requests opened before YYYY-MM-DD")
    opts = parser.parse_args()
    hosts = opts.gitlab or [h for h in [os.environ.get("GITLAB_HOST")] if h]

    spans = list(github())
    for host in hosts:
        spans += list(gitlab(host))
    if opts.since:
        spans = [(opened, closed) for opened, closed in spans if opened[:10] >= opts.since]

    # A close and an open in the same second land close-first, so the count never
    # momentarily reads one higher than anything that stood.
    events = sorted([(epoch(o), 0) for o, _ in spans] + [(epoch(c), 1) for _, c in spans if c],
                    key=lambda e: (e[0], -e[1]))
    standing, out = 0, []
    for at, kind in events:
        standing += 1 if kind == 0 else -1
        out.append([at, kind, standing])
    opts.out.write_text(json.dumps({"events": out}))
    print(f"{len(spans)} change requests, {standing} open -> {opts.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
