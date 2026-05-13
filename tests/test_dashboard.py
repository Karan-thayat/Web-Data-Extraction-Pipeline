from dataclasses import replace

from streamlit.testing.v1 import AppTest

import config.settings
import database.db_manager
from config.settings import ROOT
from database.db_manager import Database


def test_operator_flow(tmp_path, server, books, monkeypatch):
    url, routes, _ = server
    source = replace(books, url=url + "/catalogue", request_delay=0, retries=0)
    monkeypatch.setattr(config.settings, "ROOT", tmp_path)
    monkeypatch.setattr(config.settings, "load_sources", lambda: {"books": source})
    monkeypatch.setattr(database.db_manager, "Database", lambda: Database(tmp_path))
    app = AppTest.from_file(str(ROOT / "dashboard.py")).run(timeout=10)
    assert not app.exception
    app.button[0].click().run(timeout=10)
    assert not app.exception
    assert any(button.label == "Resume job" for button in app.button)
    routes["/catalogue"] = (
        200,
        '<article class="product_pod"><h3><a href="/item">Book</a></h3><p class="price_color">£2</p></article>',
    )
    next(b for b in app.button if b.label == "Resume job").click().run(timeout=10)
    assert not app.exception
    assert [tab.label for tab in app.tabs] == ["Overview", "Data quality", "Verification", "Job history"]
    assert any(b.label == "Prepare Excel workbook" for b in app.button)
    next(b for b in app.button if b.label == "Prepare Excel workbook").click().run(timeout=10)
    assert not app.exception
    assert app.session_state["workbook"][1].startswith(b"PK")
