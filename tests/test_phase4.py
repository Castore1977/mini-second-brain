import pytest
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def test_serve_index_html():
    response = client.get("/")
    assert response.status_code == 200
    assert "Mini Second Brain" in response.text
    assert "view-ingest" in response.text
    assert "view-vault" in response.text
    assert "view-graph" in response.text
    assert "view-chat" in response.text

def test_serve_static_files():
    res_css = client.get("/static/styles.css")
    assert res_css.status_code == 200
    assert "Linear Glass UI" in res_css.text

    res_js = client.get("/static/app.js")
    assert res_js.status_code == 200
    assert "setupGraphPhysics" in res_js.text
