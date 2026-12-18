#!/usr/bin/env python3
"""Bump the integration version, commit and tag a release.

Usage:
    python scripts/release.py {patch|minor|major|current|X.Y.Z[-pre]} [--push]

``current`` tags the version already in manifest.json without bumping it.
CHANGELOG.md gets a section for the new version, generated from the commit
messages since the last tag (or taken from hand-written [Unreleased] entries).
With ``--push`` the commit and tag are pushed atomically to ``origin``; the
tag push triggers the Release workflow on GitHub.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
import re
import subprocess
import sys

import changelog

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "custom_components" / "ai_energy_forecast_engine" / "manifest.json"
BRANCH = "main"
VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)(-[0-9A-Za-z.-]+)?$")


def git(*args: str, capture: bool = True) -> str:
    """Run a git command in the repository root."""
    result = subprocess.run(
        ["git", *args], cwd=ROOT, check=True, text=True, capture_output=capture
    )
    return result.stdout.strip() if capture else ""


def fail(message: str) -> None:
    """Print an error and exit."""
    print(f"Fehler: {message}", file=sys.stderr)
    sys.exit(1)


def next_version(current: str, bump: str) -> str:
    """Return the release version for the requested bump."""
    match = VERSION_RE.match(current)
    if not match:
        fail(f"Version im Manifest ist kein SemVer: {current!r}")
    major, minor, patch = (int(part) for part in match.groups()[:3])
    if bump == "current":
        return current
    if bump == "major":
        return f"{major + 1}.0.0"
    if bump == "minor":
        return f"{major}.{minor + 1}.0"
    if bump == "patch":
        # 1.2.0-beta.1 -> 1.2.0 (finalise a pre-release instead of skipping it)
        return f"{major}.{minor}.{patch if match.group(4) else patch + 1}"
    if not VERSION_RE.match(bump):
        fail(f"Ungültige Version: {bump!r}")
    return bump


def main() -> None:
    """Bump, commit, tag and optionally push."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("bump", help="patch, minor, major, current oder X.Y.Z")
    parser.add_argument(
        "--push",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Commit und Tag pushen (Standard: --no-push)",
    )
    args = parser.parse_args()

    if git("rev-parse", "--abbrev-ref", "HEAD") != BRANCH:
        fail(f"Releases nur vom Branch {BRANCH!r} aus.")
    if git("status", "--porcelain"):
        fail("Arbeitsverzeichnis ist nicht sauber. Erst committen oder stashen.")

    text = MANIFEST.read_text(encoding="utf-8")
    current = json.loads(text)["version"]
    version = next_version(current, args.bump)
    tag = f"v{version}"

    if git("tag", "--list", tag):
        fail(f"Tag {tag} existiert bereits.")

    changed: list[Path] = []
    if changelog.section(version) is None:
        released = changelog.versions()
        try:
            changelog.release(
                version, released[0] if released else None, dt.date.today()
            )
        except ValueError as err:
            fail(str(err))
        changed.append(changelog.CHANGELOG)
        print(f"CHANGELOG.md: Abschnitt [{version}] erzeugt.")

    if version != current:
        new_text, count = re.subn(
            r'("version"\s*:\s*")[^"]*(")', rf"\g<1>{version}\g<2>", text, count=1
        )
        if count != 1:
            git("checkout", "--", *(str(path) for path in changed))
            fail("Versionsfeld im Manifest nicht gefunden.")
        MANIFEST.write_text(new_text, encoding="utf-8")
        changed.append(MANIFEST)
        print(f"Version {current} -> {version}.")

    if changed:
        git("add", *(str(path.relative_to(ROOT)) for path in changed))
        git("commit", "-m", f"Release {tag}", capture=False)
    else:
        print(f"Version {version} ist schon vorbereitet, nur Tag wird erstellt.")

    git("tag", "-a", tag, "-m", tag)
    print(f"Tag {tag} erstellt.")

    if args.push:
        git("push", "--atomic", "origin", BRANCH, tag, capture=False)
        print(
            f"{BRANCH} und {tag} gepusht. Der Release-Workflow läuft jetzt auf GitHub."
        )
    else:
        print(f"Zum Veröffentlichen: git push --atomic origin {BRANCH} {tag}")
        print(
            f"Rückgängig machen:   git tag -d {tag}"
            + (" && git reset --hard HEAD~1" if changed else "")
        )


if __name__ == "__main__":
    main()
