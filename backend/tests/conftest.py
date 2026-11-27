from __future__ import annotations
import os
import tempfile
from pathlib import Path

import pytest

# 必须在导入 app 之前指向独立临时库（config 在导入期定库路径）
_TMP = Path(tempfile.mkdtemp(prefix="podrift_test_"))
os.environ["PODRIFT_DB"] = str(_TMP / "test.db")

from app.config import DB_PATH  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed_if_empty  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture()
def client():
    # 每用例一座新舱：删库重播种，夹具互不串味
    for suffix in ("", "-wal", "-shm"):
        p = DB_PATH.parent / (DB_PATH.name + suffix)
        if p.exists():
            p.unlink()
    seed_if_empty()
    with TestClient(app) as c:
        yield c
