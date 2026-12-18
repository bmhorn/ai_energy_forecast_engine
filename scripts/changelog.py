#!/usr/bin/env python3
"""Generate CHANGELOG.md from commit messages and read release notes from it.

Usage:
    python scripts/changelog.py notes X.Y.Z    # print the release notes
    python scripts/changelog.py versions       # list released versions
    python scripts/changelog.py preview        # print the entries since the last tag
    python scripts/changelog.py rebuild        # rewrite CHANGELOG.md from all tags

Only commits that change the integration (custom_components/, hacs.json)
are listed. Commits whose message contains ``[skip changelog]``, release,
merge and conventional chore/ci/docs/test/build/style commits are left out.
The first word of the subject picks the category: Add/Implement/... are
"Added", Fix/Correct/... are "Fixed", everything else is "Changed".
Bullet points in the commit body become nested entries.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
CHANGELOG = ROOT / "CHANGELOG.md"
REPO_URL = "https://github.com/bmhorn/ai_energy_forecast_engine"
UNRELEASED = "Unreleased"
TRACKED_PATHS = ("custom_components", "hacs.json")
CATEGORIES = ("Added", "Changed", "Fixed")
HEADER = """# Changelog

All notable changes to this integration. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions follow
[Semantic Versioning](https://semver.org/).

This file is generated from the commit messages by `scripts/changelog.py`
when a release is made. Each version's section becomes the release text on
GitHub, which HACS shows in Home Assistant.
"""

HEADING_RE = re.compile(r"^## \[([^\]]+)\]", re.MULTILINE)
LINK_RE = re.compile(r"^\[[^\]]+\]: \S+$", re.MULTILINE)
TAG_RE = re.compile(r"^v\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?$")
CONVENTIONAL_RE = re.compile(r"^(\w+)(?:\([^)]*\))?!?:\s*(.+)$")
CONVENTIONAL = {
    "feat": "Added",
    "fix": "Fixed",
    "perf": "Changed",
    "refactor": "Changed",
}
SKIPPED_TYPES = {"chore", "ci", "docs", "test", "tests", "build", "style"}
ADDED_WORDS = {"add", "adds", "added", "implement", "introduce", "support", "allow"}
FIXED_WORDS = {"fix", "fixes", "fixed", "correct", "repair", "prevent", "avoid"}
SKIP_RE = re.compile(r"^(Release v|Merge |Revert \"Release|Initial commit$)")


# --- git -----------------------------------------------------------------


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, text=True, capture_output=True
    ).stdout


def release_tags() -> list[str]:
    """Return the release tags, oldest first."""
    tags = _git("tag", "--list", "v*", "--sort=v:refname").split()
    return [tag for tag in tags if TAG_RE.match(tag)]


def tag_date(tag: str) -> str:
    """Return the commit date of a tag as YYYY-MM-DD."""
    return _git("log", "-1", "--format=%cs", tag).strip()


def _commits(rev_range: str) -> list[tuple[str, str]]:
    """Return (subject, body) of the relevant commits in a range, oldest first."""
    log = _git(
        "log",
        "--reverse",
        "--no-merges",
        "--format=%s%x1f%b%x1e",
        rev_range,
        "--",
        *TRACKED_PATHS,
    )
    commits = []
    for record in log.split("\x1e"):
        if not record.strip():
            continue
        subject, _, body = record.strip("\n").partition("\x1f")
        commits.append((subject.strip(), body))
    return commits


# --- generation ----------------------------------------------------------


def _classify(subject: str, body: str) -> tuple[str, str] | None:
    """Return (category, text) for a commit, or None to leave it out."""
    if "[skip changelog]" in f"{subject}\n{body}" or SKIP_RE.match(subject):
        return None
    if match := CONVENTIONAL_RE.match(subject):
        kind = match.group(1).lower()
        if kind in SKIPPED_TYPES:
            return None
        if kind in CONVENTIONAL:
            text = match.group(2)
            return CONVENTIONAL[kind], text[:1].upper() + text[1:]
    first_word = subject.split(maxsplit=1)[0].lower() if subject else ""
    if first_word in ADDED_WORDS:
        return "Added", subject
    if first_word in FIXED_WORDS:
        return "Fixed", subject
    return "Changed", subject


def _body_bullets(body: str) -> list[str]:
    """Return the bullet points of a commit body, wrapped lines joined."""
    bullets: list[str] = []
    in_bullet = False
    for line in body.splitlines():
        if line.startswith(("- ", "* ")):
            bullets.append(line[2:].strip())
            in_bullet = True
        elif in_bullet and line.startswith((" ", "\t")) and line.strip():
            bullets[-1] += " " + line.strip()
        else:
            in_bullet = False
    return [bullet for bullet in bullets if not bullet.startswith("Co-Authored-By")]


def generate(rev_range: str) -> str:
    """Return the changelog entries for a range of commits."""
    entries: dict[str, list[str]] = {category: [] for category in CATEGORIES}
    for subject, body in _commits(rev_range):
        classified = _classify(subject, body)
        if classified is None:
            continue
        category, text = classified
        lines = [f"- {text}"]
        lines += [f"  - {bullet}" for bullet in _body_bullets(body)]
        entries[category].append("\n".join(lines))
    return "\n\n".join(
        f"### {category}\n\n" + "\n".join(items)
        for category, items in entries.items()
        if items
    )


def _link(version: str, previous: str | None) -> str:
    if previous is None:
        return f"[{version}]: {REPO_URL}/releases/tag/v{version}"
    return f"[{version}]: {REPO_URL}/compare/v{previous}...v{version}"


def rebuild() -> None:
    """Rewrite CHANGELOG.md completely from the tags and commit messages."""
    tags = release_tags()
    sections = [f"## [{UNRELEASED}]"]
    links = [f"[{UNRELEASED}]: {REPO_URL}/compare/{tags[-1]}...HEAD"] if tags else []
    for index in range(len(tags) - 1, -1, -1):
        tag = tags[index]
        previous = tags[index - 1] if index else None
        rev_range = f"{previous}..{tag}" if previous else tag
        body = generate(rev_range) or "No changes to the integration."
        sections.append(f"## [{tag[1:]}] - {tag_date(tag)}\n\n{body}")
        links.append(_link(tag[1:], previous[1:] if previous else None))
    text = HEADER + "\n" + "\n\n".join(sections) + "\n\n" + "\n".join(links) + "\n"
    CHANGELOG.write_text(text, encoding="utf-8")


# --- reading and releasing -----------------------------------------------


def _sections(text: str) -> dict[str, tuple[int, int]]:
    """Map each section name to the span of its body."""
    headings = list(HEADING_RE.finditer(text))
    links = LINK_RE.search(text)
    end_of_sections = links.start() if links else len(text)
    spans = {}
    for index, heading in enumerate(headings):
        body_start = text.index("\n", heading.end()) + 1
        body_end = (
            headings[index + 1].start()
            if index + 1 < len(headings)
            else end_of_sections
        )
        spans[heading.group(1)] = (body_start, body_end)
    return spans


def section(version: str, text: str | None = None) -> str | None:
    """Return the body of a version's section, or None if there is none."""
    text = CHANGELOG.read_text(encoding="utf-8") if text is None else text
    span = _sections(text).get(version)
    return text[span[0] : span[1]].strip() if span else None


def versions(text: str | None = None) -> list[str]:
    """Return the released versions, newest first."""
    text = CHANGELOG.read_text(encoding="utf-8") if text is None else text
    return [name for name in _sections(text) if name != UNRELEASED]


def release(version: str, previous: str | None, date: dt.date) -> None:
    """Add the section of ``version`` to CHANGELOG.md.

    Entries written by hand under [Unreleased] are used as they are;
    otherwise they are generated from the commits since ``previous``.
    """
    if not CHANGELOG.exists():
        rebuild()
    text = CHANGELOG.read_text(encoding="utf-8")
    body = section(UNRELEASED, text)
    if body:
        # Hand-written entries: keep them, the heading moves above them.
        text = text.replace(
            f"## [{UNRELEASED}]",
            f"## [{UNRELEASED}]\n\n## [{version}] - {date.isoformat()}",
            1,
        )
    else:
        body = generate(f"v{previous}..HEAD" if previous else "HEAD")
        if not body:
            raise ValueError(
                "Seit dem letzten Release gibt es keine Commits an der "
                "Integration, die ins Changelog gehören."
            )
        start, end = _sections(text)[UNRELEASED]
        text = (
            text[:start]
            + f"\n## [{version}] - {date.isoformat()}\n\n{body}\n\n"
            + text[end:]
        )
    unreleased_link = f"[{UNRELEASED}]: {REPO_URL}/compare/v{version}...HEAD"
    version_link = _link(version, previous)
    old_unreleased = re.compile(rf"^\[{UNRELEASED}\]: \S+$", re.MULTILINE)
    if old_unreleased.search(text):
        text = old_unreleased.sub(f"{unreleased_link}\n{version_link}", text, count=1)
    else:
        text = text.rstrip("\n") + f"\n\n{unreleased_link}\n{version_link}"
    CHANGELOG.write_text(text.rstrip("\n") + "\n", encoding="utf-8")


def notes(version: str) -> str:
    """Return the release notes for GitHub: the section plus a compare link."""
    body = section(version)
    if not body:
        raise ValueError(f"Kein Abschnitt [{version}] in CHANGELOG.md.")
    released = versions()
    index = released.index(version)
    if index + 1 < len(released):
        previous = released[index + 1]
        link = f"{REPO_URL}/compare/v{previous}...v{version}"
        body += f"\n\n**Full Changelog:** [v{previous}...v{version}]({link})"
    return body + "\n"


def main() -> None:
    """Command line entry point."""
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        if command == "notes" and len(sys.argv) == 3:
            sys.stdout.write(notes(sys.argv[2]))
        elif command == "versions":
            print("\n".join(versions()))
        elif command == "preview":
            tags = release_tags()
            print(generate(f"{tags[-1]}..HEAD" if tags else "HEAD") or "(leer)")
        elif command == "rebuild":
            rebuild()
            print(f"{CHANGELOG.relative_to(ROOT)} neu erzeugt.")
        else:
            sys.exit(__doc__)
    except ValueError as err:
        sys.exit(f"Fehler: {err}")


if __name__ == "__main__":
    main()
