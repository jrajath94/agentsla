"""Keep ordinary CI checking the latest release's tagged source and metadata."""

from pathlib import Path

from scripts.check_release import validate_history


def test_repository_release_history() -> None:
    validate_history(Path(__file__).resolve().parents[2])
