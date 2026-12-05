"""Security checks for the manually dispatched release workflow."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("version", "accepted"),
    [
        ("v1.2.3", True),
        ("1.2.3", False),
        ("v1.2.3$(touch injected)", False),
        ("v1.2.3; touch injected", False),
    ],
)
def test_release_version_validation(tmp_path: Path, version: str, accepted: bool) -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text())
    steps = workflow["jobs"]["release"]["steps"]
    script = next(step["run"] for step in steps if step.get("name") == "Validate release version")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    result = subprocess.run(
        ["bash", "-e", "-c", script],
        cwd=tmp_path,
        env={**os.environ, "RELEASE_VERSION": version},
        capture_output=True,
        check=False,
    )
    assert (result.returncode == 0) is accepted
    assert not (tmp_path / "injected").exists()
    assert "${{ inputs.version }}" not in script
