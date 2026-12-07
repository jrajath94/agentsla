#!/usr/bin/env python3
"""Check release metadata and Git provenance for CI or a release event."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import tomllib
from pathlib import Path

STABLE_TAG = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
CHANGELOG_TAG = re.compile(r"^##\s+\[(v[0-9]+\.[0-9]+\.[0-9]+)\]", re.MULTILINE)
EVENT_SHA = re.compile(r"[a-fA-F0-9]{40}|[a-fA-F0-9]{64}")


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607 - require Git on PATH
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def version(tag: str) -> tuple[int, ...]:
    match = STABLE_TAG.fullmatch(tag)
    if not match:
        raise ValueError(f"expected a stable version tag (vX.Y.Z), got {tag!r}")
    return tuple(int(part) for part in match.groups())


def changelog_version(changelog: str) -> str:
    tags = CHANGELOG_TAG.findall(changelog)
    if not tags:
        raise ValueError("CHANGELOG.md has no stable version headings")
    return max(tags, key=version)


def validate_metadata(tag: str, pyproject: str, changelog: str) -> None:
    expected = tag.removeprefix("v")
    project_version = tomllib.loads(pyproject).get("project", {}).get("version")
    latest = changelog_version(changelog)
    if project_version != expected or latest != tag:
        raise ValueError(f"{tag} does not match pyproject version {project_version!r} and latest CHANGELOG version {latest!r}")


def validate_tag(repo: Path, tag: str) -> str:
    """Check the tag's own source snapshot and its reachability from main."""
    version(tag)
    commit = git(repo, "rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}")
    validate_metadata(
        tag,
        git(repo, "show", f"{commit}:pyproject.toml"),
        git(repo, "show", f"{commit}:CHANGELOG.md"),
    )
    try:
        git(repo, "merge-base", "--is-ancestor", commit, "refs/remotes/origin/main")
    except subprocess.CalledProcessError as exc:
        raise ValueError(f"{tag} must point to a commit reachable from origin/main") from exc
    return commit


def validate_history(repo: Path) -> None:
    """Allow main and PR heads to advance while preserving published evidence."""
    entries = (repo / "CHANGELOG.md").read_text(encoding="utf-8")
    current = changelog_version(entries)
    validate_metadata(current, (repo / "pyproject.toml").read_text(encoding="utf-8"), entries)
    tags = [tag for tag in git(repo, "tag", "--list").splitlines() if STABLE_TAG.fullmatch(tag)]
    if not tags:
        raise ValueError("no stable release tags found")
    latest = max(tags, key=version)
    validate_tag(repo, latest)
    if latest not in CHANGELOG_TAG.findall(entries):
        raise ValueError(f"current CHANGELOG.md must retain the latest release entry {latest}")


def validate_release(repo: Path, ref: str, event_sha: str) -> str:
    """Verify the release ref, event SHA, and checkout all identify the same commit."""
    if not ref.startswith("refs/tags/"):
        raise ValueError("release workflows require a tag ref")
    tag = ref.removeprefix("refs/tags/")
    version(tag)
    if not EVENT_SHA.fullmatch(event_sha):
        raise ValueError("release workflows require a full Git event SHA")

    tagged = validate_tag(repo, tag)
    tag_object = git(repo, "rev-parse", "--verify", ref)
    checkout = git(repo, "rev-parse", "--verify", "HEAD^{commit}")
    if event_sha.lower() not in (tag_object, tagged) or checkout != tagged:
        raise ValueError(f"release {tag} commit {tagged} must match the event SHA {event_sha} and checkout {checkout}")
    return tag


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("history", "release"))
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    repo = args.repo.resolve()
    try:
        if args.mode == "history":
            validate_history(repo)
        else:
            print(validate_release(repo, os.environ.get("GITHUB_REF", ""), os.environ.get("GITHUB_SHA", "")))
    except subprocess.CalledProcessError as exc:
        parser.exit(1, f"Release validation failed: {exc.stderr.strip() or exc}\n")
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Release validation failed: {exc}\n")


if __name__ == "__main__":
    main()
