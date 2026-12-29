from copy import deepcopy

from fastapi.testclient import TestClient
import pytest

from govorun.app import create_app
from govorun.segmentation import pronunciation_key, segment, spoken_sentence


def render(text, entries):
    return " ".join(spoken_sentence(sentence, entries) for sentence in segment(text))


@pytest.mark.parametrize("text, expected", [
    ("И т.д. Потом продолжим.", "И так далее Потом продолжим."),
    ("И Т. Д. Потом продолжим.", "И так далее Потом продолжим."),
    ("Это т.\u00a0д., а не конец.", "Это так далее, а не конец."),
])
def test_abbreviation_case_and_internal_spacing(text, expected):
    assert render(text, [{"source": "т.д.", "replacement": "так далее"}]) == expected
    assert pronunciation_key(" Т. Д. ") == pronunciation_key("т.д.")


def test_whole_words_and_distinct_alphabets():
    text = "СССР и ссср, проСССРский, СССР_архив, CCCР."
    assert render(text, [{"source": "СССР", "replacement": "эс эс эс эр"}]) == (
        "эс эс эс эр и эс эс эс эр, проСССРский, СССР_архив, CCCР."
    )
    assert pronunciation_key("CCCР") != pronunciation_key("СССР")


def test_longest_match_is_used_once_without_cascading():
    entries = [
        {"source": "кот", "replacement": "лев"},
        {"source": "кот в доме", "replacement": "тигр"},
        {"source": "тигр", "replacement": "зебра"},
    ]
    assert render("Кот в доме и кот.", entries) == "тигр и лев."


def test_local_stress_beats_replacement_and_replacement_beats_global_stress():
    text = "Сад тих. 🌲 Замок виден. Замок закрыт."
    start = text.index("Замок")
    sentences = segment(text, {(start, start + 5): "з+амок"}, {"замок": "зам+ок"})
    original = deepcopy(sentences)
    entries = [{"source": "замок", "replacement": "крепость"}]
    assert [spoken_sentence(sentence, entries) for sentence in sentences] == [
        "Сад тих.", "🌲 З+амок виден.", "крепость закрыт.",
    ]
    assert sentences == original
    assert spoken_sentence(sentences[2]) == "Зам+ок закрыт."


def test_local_stress_protects_a_matching_phrase():
    text = "Старый замок виден."
    start = text.index("замок")
    sentence = segment(text, {(start, start + 5): "з+амок"})[0]
    assert spoken_sentence(sentence, [{"source": "старый замок", "replacement": "дворец"}]) == "Старый з+амок виден."


def test_dictionary_sources_are_literal_not_regular_expressions():
    assert render("a+b и aaab.", [{"source": "a+b", "replacement": "а плюс бэ"}]) == "а плюс бэ и aaab."


def test_edit_conflicts_are_atomic_and_dictionary_does_not_rewrite_articles(tmp_path):
    with TestClient(create_app(tmp_path), base_url="http://localhost:8235") as client:
        article = client.post("/api/articles", json={"text": "СССР и т.д. Продолжение."}).json()
        response = client.post("/api/pronunciations", json={"source": " т.д. ", "replacement": " так далее "})
        assert response.status_code == 201
        first = response.json()
        assert (first["source"], first["replacement"]) == ("т.д.", "так далее")
        assert client.post("/api/pronunciations", json={"source": "Т. Д.", "replacement": "дубль"}).status_code == 409
        second = client.post("/api/pronunciations", json={"source": "CCCР", "replacement": "эс эс эс эр"}).json()
        updated = client.put(f"/api/pronunciations/{second['id']}", json={"source": "СССР", "replacement": "советский союз"})
        assert updated.status_code == 200
        assert updated.json()["source"] == "СССР"
        assert client.get("/api/pronunciations", params={"q": "СОВЕТСКИЙ"}).json() == [updated.json()]
        assert client.put(f"/api/pronunciations/{second['id']}", json={"source": "Т. Д.", "replacement": "конфликт"}).status_code == 409
        assert client.get("/api/pronunciations", params={"q": "СССР"}).json() == [updated.json()]
        assert client.delete(f"/api/pronunciations/{first['id']}").status_code == 204
        assert client.get(f"/api/articles/{article['id']}").json() == article
        assert client.get("/api/dictionary").json() == []


@pytest.mark.parametrize("source,replacement", [(" ", "текст"), ("текст", "\n")])
def test_empty_entries_are_rejected_without_persisting(tmp_path, source, replacement):
    with TestClient(create_app(tmp_path), base_url="http://localhost:8235") as client:
        assert client.post("/api/pronunciations", json={"source": source, "replacement": replacement}).status_code == 422
        assert client.get("/api/pronunciations").json() == []


def test_entries_and_existing_articles_survive_application_restart(tmp_path):
    with TestClient(create_app(tmp_path), base_url="http://localhost:8235") as client:
        article = client.post("/api/articles", json={"text": "Текст и т.д."}).json()
        entry = client.post("/api/pronunciations", json={"source": "т.д.", "replacement": "так далее"}).json()
    with TestClient(create_app(tmp_path), base_url="http://localhost:8235") as client:
        assert client.get("/api/pronunciations").json() == [entry]
        assert client.get(f"/api/articles/{article['id']}").json() == article
        assert client.delete(f"/api/pronunciations/{entry['id']}").status_code == 204
        assert client.delete(f"/api/pronunciations/{entry['id']}").status_code == 404
        assert client.put(f"/api/pronunciations/{entry['id']}", json={"source": "т.д.", "replacement": "так далее"}).status_code == 404
