from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture()
def isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data_dir = tmp_path / "ca_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("COURSE_ASSISTANT_DATA", str(data_dir))
    from app.db import init_db

    init_db()
    return data_dir


@pytest.fixture()
def client(isolated_data_dir: Path):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as tc:
        yield tc
