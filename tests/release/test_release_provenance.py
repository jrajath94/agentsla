"""Use actual commit and annotated-tag objects to check release validation."""

from pathlib import Path

import pytest

from scripts.check_release import git, validate_history, validate_release


def write_metadata(repo: Path, version: str, tag: str) -> None:
    (repo / "pyproject.toml").write_text(f'[project]\nversion = "{version}"\n', encoding="utf-8")
    (repo / "CHANGELOG.md").write_text(f"# Changelog\n\n## [{tag}]\n", encoding="utf-8")


@pytest.fixture
def released_repo(tmp_path: Path) -> Path:
    repo = tmp_path
    git(repo, "init", "-b", "main")
    git(repo, "config", "user.email", "tests@example.com")
    git(repo, "config", "user.name", "Release Tests")
    git(repo, "config", "commit.gpgsign", "false")
    git(repo, "config", "tag.gpgSign", "false")
    write_metadata(repo, "1.2.0", "v1.2.0")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "release")
    git(repo, "tag", "-a", "v1.2.0", "-m", "release")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    return repo


def advance_main(repo: Path) -> str:
    git(repo, "commit", "--allow-empty", "-m", "ordinary merge")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    return git(repo, "rev-parse", "HEAD")


def test_ordinary_main_and_pr_can_advance_past_release(released_repo: Path) -> None:
    advance_main(released_repo)
    validate_history(released_repo)

    git(released_repo, "switch", "-c", "feature")
    git(released_repo, "commit", "--allow-empty", "-m", "ordinary PR")
    validate_history(released_repo)


@pytest.mark.parametrize("sha_ref", ["v1.2.0", "v1.2.0^{commit}"])
def test_release_accepts_exact_annotated_tag_or_commit_sha(released_repo: Path, sha_ref: str) -> None:
    event_sha = git(released_repo, "rev-parse", sha_ref)
    assert validate_release(released_repo, "refs/tags/v1.2.0", event_sha) == "v1.2.0"


def test_release_retry_can_build_existing_tag_after_main_advances(released_repo: Path) -> None:
    advance_main(released_repo)
    git(released_repo, "checkout", "--detach", "v1.2.0")
    assert validate_release(released_repo, "refs/tags/v1.2.0", git(released_repo, "rev-parse", "HEAD")) == "v1.2.0"


def test_release_rejects_mismatched_event_sha(released_repo: Path) -> None:
    wrong_sha = advance_main(released_repo)
    git(released_repo, "checkout", "--detach", "v1.2.0")
    with pytest.raises(ValueError, match="must match the event SHA"):
        validate_release(released_repo, "refs/tags/v1.2.0", wrong_sha)


def test_release_rejects_mismatched_checkout(released_repo: Path) -> None:
    event_sha = git(released_repo, "rev-parse", "HEAD")
    advance_main(released_repo)
    with pytest.raises(ValueError, match="must match the event SHA"):
        validate_release(released_repo, "refs/tags/v1.2.0", event_sha)


def test_release_rejects_event_tag_object_from_another_tag(released_repo: Path) -> None:
    git(released_repo, "tag", "-a", "other", "-m", "unrelated annotation")
    other_sha = git(released_repo, "rev-parse", "refs/tags/other")
    with pytest.raises(ValueError, match="must match the event SHA"):
        validate_release(released_repo, "refs/tags/v1.2.0", other_sha)


def test_release_rejects_branch_ref(released_repo: Path) -> None:
    with pytest.raises(ValueError, match="require a tag ref"):
        validate_release(released_repo, "refs/heads/main", git(released_repo, "rev-parse", "HEAD"))


def test_history_and_release_reject_mismatched_tag_metadata(released_repo: Path) -> None:
    bad_sha = advance_main(released_repo)
    git(released_repo, "tag", "v1.3.0")
    with pytest.raises(ValueError, match="does not match pyproject version"):
        validate_history(released_repo)
    with pytest.raises(ValueError, match="does not match pyproject version"):
        validate_release(released_repo, "refs/tags/v1.3.0", bad_sha)


def test_release_rejects_correct_tag_outside_main(released_repo: Path) -> None:
    git(released_repo, "switch", "-c", "feature")
    write_metadata(released_repo, "1.3.0", "v1.3.0")
    git(released_repo, "commit", "-am", "new release outside main")
    git(released_repo, "tag", "v1.3.0")
    with pytest.raises(ValueError, match="reachable from origin/main"):
        validate_release(released_repo, "refs/tags/v1.3.0", git(released_repo, "rev-parse", "HEAD"))


def test_history_requires_consistent_current_metadata(released_repo: Path) -> None:
    write_metadata(released_repo, "1.3.0", "v1.2.0")
    with pytest.raises(ValueError, match="does not match pyproject version"):
        validate_history(released_repo)
