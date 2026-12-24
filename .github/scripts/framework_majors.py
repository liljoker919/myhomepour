"""Open an "Investigate <framework> <N>" issue when a framework has a new major.

Dependabot never proposes framework major versions (owner decision, 2026-12-24),
so this monthly check is how a new major gets noticed. It only opens an
investigation issue: whether every other requirement supports the new version is
checked there, before any upgrade ticket is written.

Usage (from .github/workflows/framework-majors.yml):
    python .github/scripts/framework_majors.py django=requirements.txt
Each argument is <PyPI package>=<file that pins it>: a requirements file,
pyproject.toml or uv.lock. Needs GH_TOKEN and GITHUB_REPOSITORY in the
environment. --dry-run prints what it would open instead of opening it.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import sys
import urllib.parse
from pathlib import Path
from typing import Any

TITLE = "Investigate {name} {major}: can every requirement handle it?"


def current_major(package: str, text: str) -> int | None:
    """The major version that ``text`` (requirements, pyproject or uv.lock) pins."""
    name = re.escape(package)
    flags = re.MULTILINE | re.IGNORECASE
    lock = re.search(rf'^name = "{name}"\s*\nversion = "(\d+)', text, flags)
    if lock:
        return int(lock.group(1))
    spec = r"(?:\[[^\]]*\])?\s*(?:==|>=|~=|===)\s*(\d+)"
    pin = re.search(rf'^\s*"?{name}{spec}', text, flags)
    return int(pin.group(1)) if pin else None


def call(host: str, path: str, data: dict[str, str] | None = None) -> Any:
    """GET ``path`` on ``host`` over HTTPS, or POST ``data`` as JSON."""
    headers = {"Accept": "application/json", "User-Agent": "framework-majors"}
    if host == "api.github.com":
        headers["Authorization"] = f"Bearer {os.environ['GH_TOKEN']}"
    payload = json.dumps(data) if data is not None else None
    conn = http.client.HTTPSConnection(host, timeout=30)
    try:
        conn.request("POST" if payload else "GET", path, payload, headers)
        resp = conn.getresponse()
        text = resp.read().decode()
        if resp.status >= 300:
            raise RuntimeError(f"{host}{path}: HTTP {resp.status}: {text[:200]}")
        return json.loads(text)
    finally:
        conn.close()


def latest(package: str) -> str:
    """The newest released version of ``package`` on PyPI."""
    return str(call("pypi.org", f"/pypi/{package}/json")["info"]["version"])


def issue_exists(repo: str, title: str) -> bool:
    query = urllib.parse.quote(f'repo:{repo} is:issue in:title "{title}"')
    items = call("api.github.com", f"/search/issues?q={query}")["items"]
    return any(item["title"] == title for item in items)


def body(package: str, current: int, version: str, path: str) -> str:
    major = version.split(".")[0]
    return "\n".join(
        [
            f"**Problem.** {package} {version} is out (major version {major}); "
            f"this repo is on {current}.x. Dependabot doesn't propose framework "
            "major versions (owner decision, 2026-12-24), so this is an "
            "investigation, not an upgrade.",
            "",
            f"**Where it shows up.** `{path}` and every other requirements file.",
            "",
            "**Done when.**",
            f"1. Every requirement is checked against {package} {version}: its "
            "latest release supports it, or it's listed as a blocker with the "
            "version that would.",
            f"2. The Python version {package} {version} needs is compared with "
            "what CI, deploy and production run.",
            "3. The release notes' breaking changes and deprecations that affect "
            "this code are listed.",
            '4. Outcome, in a comment: "upgrade now" with a Ready upgrade ticket, '
            'or "not yet" with what blocks it and when to look again.',
            "",
            "**Don't change.** Any requirement or code. This issue only investigates.",
            "",
            "**Notes.** Opened by `.github/workflows/framework-majors.yml`. "
            f"Release: https://pypi.org/project/{package}/{version}/",
        ]
    )


def main(argv: list[str]) -> int:
    dry = "--dry-run" in argv
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    status = 0
    for arg in (a for a in argv if a != "--dry-run"):
        package, _, path = arg.partition("=")
        current = current_major(package, Path(path).read_text(encoding="utf-8"))
        if current is None:
            print(f"::warning::{package}: no pin found in {path}")
            status = 1
            continue
        version = latest(package)
        major = int(version.split(".")[0])
        if major <= current:
            print(f"{package}: on {current}.x, latest is {version}; nothing to do")
            continue
        title = TITLE.format(name=package, major=major)
        if dry:
            print(f"would open: {title}")
        elif issue_exists(repo, title):
            print(f"already open or closed before: {title}")
        else:
            new = {"title": title, "body": body(package, current, version, path)}
            call("api.github.com", f"/repos/{repo}/issues", new)
            print(f"opened: {title}")
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
