import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.core import db  # noqa: E402
from app.study import importer  # noqa: E402


@pytest.fixture(scope="session")
def seeded(tmp_path_factory):
    p = tmp_path_factory.mktemp("db") / "seed.db"
    con = db.connect(p)
    with con:
        importer.run(con, db.CONTENT / "tracker.xlsx")
    con.close()
    return p


@pytest.fixture
def dbfile(seeded, tmp_path, monkeypatch):
    p = tmp_path / "t.db"
    p.write_bytes(seeded.read_bytes())
    monkeypatch.setenv("PREP_DB", str(p))
    return p


@pytest.fixture
def con(dbfile):
    c = db.connect(dbfile)
    yield c
    c.close()
