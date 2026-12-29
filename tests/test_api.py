from urllib.parse import quote

from fastapi.testclient import TestClient
import pytest

from govorun.app import create_app


@pytest.fixture
def client(tmp_path):
    frontend = tmp_path / "dist"
    frontend.mkdir()
    (frontend / "index.html").write_text("<!doctype html><title>Говорун</title>", encoding="utf-8")
    (frontend / "asset.js").write_text("window.govorun = true;", encoding="utf-8")
    application = create_app(tmp_path / "data", frontend)
    with TestClient(application, base_url="http://localhost:8234") as browser:
        yield browser


def test_bootstrap_and_validated_settings(client):
    bootstrap = client.get("/api/bootstrap")
    assert bootstrap.status_code == 200
    assert bootstrap.headers["cache-control"] == "no-store"
    assert client.patch("/api/settings", json={"voice": "missing"}).status_code == 422
    for invalid in (0.5, 2.1, "1", None):
        assert client.patch("/api/settings", json={"speed": invalid}).status_code == 422
    changed = client.patch("/api/settings", json={"voice": "aidar", "speed": 1.5})
    assert changed.json()["voice"] == "aidar"
    assert client.get("/api/bootstrap").json()["settings"]["speed"] == 1.5
    assert client.patch("/api/settings", json={"last_article_id": 999}).status_code == 404


def test_article_revision_position_and_deletion(client):
    response = client.post("/api/articles", json={"text": "Первая фраза. Вторая фраза."})
    assert response.status_code == 201
    article = response.json()
    article_id, revision = article["id"], article["revision"]
    assert client.get("/api/articles", params={"q": "ВТОРАЯ"}).json()[0]["id"] == article_id
    position = client.put(f"/api/articles/{article_id}/position", json={"position": 100, "revision": revision})
    assert position.json() == {"position": 2}
    assert client.get(f"/api/articles/{article_id}").json()["revision"] == revision
    updated = client.patch(f"/api/articles/{article_id}", json={"title": "Заголовок", "revision": revision})
    assert updated.status_code == 200
    assert updated.json()["position"] == 2
    assert client.patch(f"/api/articles/{article_id}", json={"revision": revision, "text": "Старая правка."}).status_code == 409
    assert client.put(f"/api/articles/{article_id}/position", json={"position": 0, "revision": revision}).status_code == 409
    assert client.patch(f"/api/articles/{article_id}", json={"text": "Нет версии."}).status_code == 422
    assert client.patch(f"/api/articles/{article_id}", json={"revision": True}).status_code == 422
    client.patch("/api/settings", json={"last_article_id": article_id})
    deleted = client.delete(f"/api/articles/{article_id}")
    assert deleted.status_code == 204 and not deleted.content
    assert client.get(f"/api/articles/{article_id}").status_code == 404
    assert client.get("/api/bootstrap").json()["settings"]["last_article_id"] is None


def test_dictionary_and_occurrence_api(client):
    article = client.post("/api/articles", json={"text": "Замок закрыт. Замок открыт."}).json()
    article_id = article["id"]
    put = client.put("/api/dictionary", json={"word": "ЗАМОК", "stressed": "зам+ок"})
    assert put.json() == {"word": "замок", "stressed": "зам+ок"}
    assert client.get("/api/dictionary", params={"q": "ЗАМ"}).json() == [put.json()]
    correction = client.put(f"/api/articles/{article_id}/corrections", json={
        "start": 0, "end": 5, "stressed": "з+амок", "scope": "local", "revision": article["revision"],
    })
    assert correction.status_code == 200
    corrected = correction.json()
    assert corrected["text"] == article["text"]
    assert corrected["sentences"][0]["tokens"][0]["stressed"] == "З+амок"
    assert corrected["sentences"][1]["tokens"][0]["stressed"] == "Зам+ок"
    clear_url = f"/api/articles/{article_id}/corrections/0"
    assert client.delete(clear_url, params={"revision": article["revision"]}).status_code == 409
    cleared = client.delete(clear_url, params={"revision": corrected["revision"]}).json()
    assert cleared["sentences"][0]["tokens"][0]["scope"] == "global"
    assert client.put("/api/dictionary", json={"word": "замок", "stressed": "+замок"}).status_code == 422
    assert client.delete("/api/dictionary/" + quote("ЗАМОК", safe="")).status_code == 204
    assert client.get("/api/dictionary").json() == []


def test_audio_rejects_stale_or_invalid_requests(client):
    article = client.post("/api/articles", json={"text": "Тихий лес."}).json()
    audio = f"/api/articles/{article['id']}/audio/0"
    assert client.get(audio, params={"revision": article["revision"] + 1}).status_code == 409
    assert client.get(audio, params={"revision": article["revision"], "voice": "unknown"}).status_code == 422
    missing = f"/api/articles/{article['id']}/audio/100"
    assert client.get(missing, params={"revision": article["revision"]}).status_code == 422
    assert client.get(audio).status_code == 422
    assert client.post("/api/preview", json={"text": "л+ес", "voice": "unknown"}).status_code == 422
    assert client.post("/api/preview", json={"text": "лес", "voice": "xenia"}).status_code == 422
    assert client.get(audio, params={"revision": article["revision"] + 1}).headers["cache-control"] == "no-store"


@pytest.mark.parametrize("host", ["evil.example", "localhost.evil.example", "127.0.0.1.evil.example", "[::1]evil.example"])
def test_nonlocal_hosts_rejected(client, host):
    assert client.get("/api/bootstrap", headers={"host": host}).status_code == 400


@pytest.mark.parametrize("origin", ["https://evil.example", "null", "http://localhost.evil.example", "http://localhost@evil.example", "http://[::1]evil.example"])
def test_nonlocal_origins_rejected(client, origin):
    assert client.post("/api/articles", json={}, headers={"origin": origin}).status_code == 403
    assert client.get("/api/articles").json() == []


def test_loopback_ipv6_and_local_origin(client):
    assert client.get("/api/bootstrap", headers={"host": "[::1]:8234"}).status_code == 200
    assert client.post("/api/articles", json={}, headers={"origin": "http://[::1]:8234"}).status_code == 201


def test_static_frontend_and_api_fallback(client):
    assert client.get("/reading/123").status_code == 200
    assert client.get("/api/not-a-route").status_code == 404
    assert client.get("/missing.js").status_code == 404


@pytest.mark.parametrize("text", [
    "***", "* * *\n⁂\n———", "\ufeff\u200b\u00ad", "[^3]", "[^note]",
    "<...>", "<…>", "[...]", "[…]", ">", "> ***", "> <...>",
])
def test_decorative_audio_is_skipped_without_model_or_article_changes(client, monkeypatch, tmp_path, text):
    monkeypatch.setenv("GOVORUN_MODEL", str(tmp_path / "missing-model.pt"))
    article = client.post("/api/articles", json={"text": text}).json()
    assert article["sentences"]
    for sentence in article["sentences"]:
        response = client.get(
            f"/api/articles/{article['id']}/audio/{sentence['index']}",
            params={"revision": article["revision"]},
        )
        assert response.status_code == 204
        assert response.content == b""
        assert response.headers["cache-control"] == "no-store"
    assert client.get(f"/api/articles/{article['id']}").json() == article


@pytest.mark.parametrize("error,status", [
    (RuntimeError("Model unavailable"), 503),
    (ValueError("Invalid speech input"), 422),
    (Exception("Synthesis failed"), 503),
])
def test_real_synthesis_errors_are_not_reported_as_skips(client, monkeypatch, error, status):
    def fail(text, voice):
        raise error

    monkeypatch.setattr("govorun.app.synthesize", fail)
    article = client.post("/api/articles", json={"text": "Продолжение."}).json()
    response = client.get(
        f"/api/articles/{article['id']}/audio/0",
        params={"revision": article["revision"]},
    )
    assert response.status_code == status
    assert str(error) in response.json()["detail"]
