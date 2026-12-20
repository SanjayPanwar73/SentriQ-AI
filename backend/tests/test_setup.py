import base64
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

from dotenv import dotenv_values

SETUP = Path(__file__).resolve().parents[2] / "scripts" / "setup.py"


def run_setup(destination):
    return subprocess.run(
        [sys.executable, str(SETUP), "--output", str(destination)],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True,
    ).stdout


def test_generates_an_isolated_compose_environment(tmp_path):
    destination = tmp_path / "ci" / "compose.env"
    output = run_setup(destination)
    generated = dotenv_values(destination)
    assert generated["APP_ENV"] == "development"
    assert not generated["DATABASE_URL"]
    assert not generated["REDIS_URL"]
    assert len(generated["JWT_SECRET_KEY"]) >= 32
    assert len(base64.urlsafe_b64decode(generated["ENCRYPTION_KEY"])) == 32
    assert re.fullmatch(r"[0-9a-f]{48}", generated["POSTGRES_PASSWORD"])
    for key in ("JWT_SECRET_KEY", "ENCRYPTION_KEY", "POSTGRES_PASSWORD"):
        assert generated[key] not in output
    if os.name != "nt":
        assert stat.S_IMODE(destination.stat().st_mode) == 0o600


def test_setup_preserves_the_existing_file(tmp_path):
    destination = tmp_path / "compose.env"
    fixture = b"# User configuration\nAPP_ENV=development\n"
    destination.write_bytes(fixture)

    run_setup(destination)

    assert destination.read_bytes() == fixture
