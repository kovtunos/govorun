import json

from fastapi.testclient import TestClient
import pytest

from govorun.app import create_app
from govorun.segmentation import spoken_sentence


def backup():
    return {
        "format": "govorun-dictionaries", "version": 1,
        "stress": [{"word": "замок", "stressed": "зам+ок"}],
        "replacements": [{"source": "т.д.", "replacement": "так далее"}],
    }


def test_transfer_preserves_destination_conflicts_ids_articles_and_local_stress(tmp_path):
    source_path, target_path = tmp_path / "source", tmp_path / "target"
    with TestClient(create_app(source_path), base_url="http://localhost:8235") as source, TestClient(create_app(target_path), base_url="http://localhost:8236") as target:
        source.post("/api/articles", json={"text": "Личная статья не должна попасть в файл."}).raise_for_status()
        for word, stressed in [("замок", "зам+ок"), ("проезд", "про+езд")]:
            source.put("/api/dictionary", json={"word": word, "stressed": stressed}).raise_for_status()
        for text, spoken in [("т.д.", "так далее"), ("СССР", "эс эс эс эр")]:
            source.post("/api/pronunciations", json={"source": text, "replacement": spoken}).raise_for_status()
        target.put("/api/dictionary", json={"word": "замок", "stressed": "з+амок"}).raise_for_status()
        target.post("/api/pronunciations", json={"source": "Т. Д.", "replacement": "и прочее"}).raise_for_status()
        existing = target.post("/api/pronunciations", json={"source": "др.", "replacement": "другие"}).json()
        article = target.post("/api/articles", json={"text": "Замок закрыт. Проезд закрыт. СССР, т. д."}).json()
        article = target.put(f"/api/articles/{article['id']}/corrections", json={
            "start": 0, "end": 5, "stressed": "з+амок", "scope": "local", "revision": article["revision"],
        }).json()
        target.put(f"/api/articles/{article['id']}/position", json={"position": 1, "revision": article["revision"]}).raise_for_status()
        response = source.get("/api/dictionaries/export")
        assert response.status_code == 200
        assert "attachment" in response.headers["content-disposition"]
        payload = json.loads(response.content)
        assert set(payload) == {"format", "version", "stress", "replacements"}
        assert all(set(row) == {"word", "stressed"} for row in payload["stress"])
        assert all(set(row) == {"source", "replacement"} for row in payload["replacements"])
        imported = target.post("/api/dictionaries/import", json=payload)
        assert imported.status_code == 200
        assert imported.json() == {"stress": {"added": 1, "skipped": 1}, "replacements": {"added": 1, "skipped": 1}}
        assert {row["word"]: row["stressed"] for row in target.get("/api/dictionary").json()} == {"замок": "з+амок", "проезд": "про+езд"}
        replacements = target.get("/api/pronunciations").json()
        assert existing in replacements
        assert {row["source"]: row["replacement"] for row in replacements} == {"Т. Д.": "и прочее", "СССР": "эс эс эс эр", "др.": "другие"}
        result = target.get(f"/api/articles/{article['id']}").json()
        assert (result["text"], result["revision"], result["position"]) == (article["text"], article["revision"], 1)
        assert result["sentences"][0]["tokens"][0]["scope"] == "local"
        assert [spoken_sentence(sentence, replacements) for sentence in result["sentences"]] == ["З+амок закрыт.", "Про+езд закрыт.", "эс эс эс эр, и прочее"]
        repeated = target.post("/api/dictionaries/import", json=payload)
        assert repeated.json() == {"stress": {"added": 0, "skipped": 2}, "replacements": {"added": 0, "skipped": 2}}
        expected = target.get("/api/dictionaries/export").json()
    with TestClient(create_app(target_path), base_url="http://localhost:8236") as reopened:
        assert reopened.get("/api/dictionaries/export").json() == expected
        assert reopened.get(f"/api/articles/{article['id']}").json()["position"] == 1


@pytest.mark.parametrize("invalid", [
    {"format": "other"},
    {"version": 2},
    {"version": True},
    {"version": "1"},
    {"stress": [{"word": "лес", "stressed": "л+ес"}, {"word": "камень", "stressed": "не+то"}]},
    {"stress": [{"word": "Замок", "stressed": "з+амок"}, {"word": "замок", "stressed": "зам+ок"}]},
    {"replacements": [{"source": "т.д.", "replacement": "так далее"}, {"source": "Т. Д.", "replacement": "прочее"}]},
    {"replacements": [{"source": "т.д.", "replacement": "так далее"}, {"source": " ", "replacement": "пусто"}]},
    {"replacements": [{"source": "т.д.", "replacement": "так далее"}, {"source": "др.", "replacement": "\n"}]},
    {"replacements": "not a list"},
    {"replacements": [{"source": "т.д.", "replacement": "так далее", "id": 999}]},
])
def test_invalid_backup_is_rejected_without_partial_import(tmp_path, invalid):
    with TestClient(create_app(tmp_path), base_url="http://localhost:8235") as client:
        client.put("/api/dictionary", json={"word": "сад", "stressed": "с+ад"}).raise_for_status()
        client.post("/api/pronunciations", json={"source": "п.", "replacement": "пункт"}).raise_for_status()
        before = client.get("/api/dictionaries/export").json()
        payload = backup()
        payload.update(invalid)
        response = client.post("/api/dictionaries/import", json=payload)
        assert response.status_code == 422, response.text
        assert client.get("/api/dictionaries/export").json() == before


def test_malformed_or_incomplete_json_is_rejected_and_empty_backup_is_valid(tmp_path):
    with TestClient(create_app(tmp_path), base_url="http://localhost:8235") as client:
        assert client.post("/api/dictionaries/import", content=b'{"format":', headers={"Content-Type": "application/json"}).status_code == 422
        assert client.post("/api/dictionaries/import", json={"version": 1}).status_code == 422
        payload = backup()
        payload["stress"], payload["replacements"] = [], []
        assert client.post("/api/dictionaries/import", json=payload).json() == {"stress": {"added": 0, "skipped": 0}, "replacements": {"added": 0, "skipped": 0}}
        assert client.get("/api/dictionaries/export").json() == payload
