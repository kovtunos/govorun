import pytest

from govorun import storage
from govorun.segmentation import segment, spoken_sentence, validate_stress


@pytest.fixture
def db(tmp_path):
    database = tmp_path / "govorun.sqlite3"
    storage.initialize(database)
    connection = storage.connect(database)
    yield connection
    connection.close()


def test_titles_drafts_and_manual_rename(db):
    draft = storage.create_article(db)
    assert draft["sentences"] == []
    article = storage.update_article(db, draft["id"], draft["revision"], {"text": "\nПервая строка\nТекст."})
    assert article["title"] == "Первая строка"
    renamed = storage.update_article(db, article["id"], article["revision"], {"title": "Моё название"})
    edited = storage.update_article(db, article["id"], renamed["revision"], {"text": "Другая строка."})
    assert edited["title"] == "Моё название"
    automatic = storage.update_article(db, article["id"], edited["revision"], {"title": ""})
    assert automatic["title"] == "Другая строка."


def test_position_revisions_and_first_changed_sentence(db):
    article = storage.create_article(db, "Первое предложение. Второе предложение. Третье предложение.")
    article_id, revision = article["id"], article["revision"]
    assert storage.update_position(db, article_id, 100, revision) == {"position": 3}
    assert storage.get_article(db, article_id)["revision"] == revision
    unchanged = storage.update_article(db, article_id, revision, {"text": article["text"]})
    assert unchanged["position"] == 3
    renamed = storage.update_article(db, article_id, revision, {"title": "Название"})
    assert renamed["position"] == 3
    edited = storage.update_article(db, article_id, renamed["revision"], {
        "text": "Первое предложение. Изменённое предложение. Третье предложение.",
    })
    assert edited["position"] == 1
    with pytest.raises(storage.StorageError) as error:
        storage.update_article(db, article_id, revision, {"text": "Потерянная правка."})
    assert error.value.status == 409
    with pytest.raises(storage.StorageError) as error:
        storage.update_position(db, article_id, 0, revision)
    assert error.value.status == 409
    assert storage.update_position(db, article_id, -20, edited["revision"]) == {"position": 0}
    shortened = storage.update_article(db, article_id, edited["revision"], {"text": "Первое предложение."})
    assert shortened["position"] == 1
    cleared = storage.update_article(db, article_id, shortened["revision"], {"text": " \n "})
    assert cleared["sentences"] == []
    assert cleared["position"] == 0
    assert storage.list_articles(db)[0]["sentence_count"] == 0


def test_whitespace_only_edit_preserves_position(db):
    article = storage.create_article(db, "Первое предложение. Второе предложение.")
    storage.update_position(db, article["id"], 1, article["revision"])
    updated = storage.update_article(db, article["id"], article["revision"], {
        "text": "\nПервое предложение.\nВторое предложение.\n",
    })
    assert updated["position"] == 1


def test_occurrence_priority_case_and_dictionary_survives_delete(db):
    article = storage.create_article(db, "Замок закрыт. Замок открыт.")
    article_id = article["id"]
    storage.put_dictionary(db, "ЗАМОК", "зам+ок")
    corrected = storage.put_correction(db, article_id, 0, 5, "з+амок", "local", article["revision"])
    assert corrected["text"] == article["text"]
    first = corrected["sentences"][0]["tokens"][0]
    second = corrected["sentences"][1]["tokens"][0]
    assert (first["stressed"], first["scope"]) == ("З+амок", "local")
    assert (second["stressed"], second["scope"]) == ("Зам+ок", "global")
    assert spoken_sentence(corrected["sentences"][0]) == "З+амок закрыт."
    global_edit = storage.put_correction(db, article_id, 0, 5, "зам+ок", "global", corrected["revision"])
    assert global_edit["sentences"][0]["tokens"][0]["scope"] == "local"
    cleared = storage.delete_correction(db, article_id, 0, global_edit["revision"])
    assert cleared["sentences"][0]["tokens"][0]["scope"] == "global"
    storage.update_settings(db, {"last_article_id": article_id})
    storage.delete_article(db, article_id)
    assert storage.get_settings(db)["last_article_id"] is None
    assert storage.list_dictionary(db, "ЗАМ") == [{"word": "замок", "stressed": "зам+ок"}]


def test_remap_unchanged_occurrences_and_drop_changed_words(db):
    text = "Замок закрыт. Другой замок открыт."
    article = storage.create_article(db, text)
    article = storage.put_correction(db, article["id"], 0, 5, "з+амок", "local", article["revision"])
    second = text.index("замок")
    article = storage.put_correction(db, article["id"], second, second + 5, "зам+ок", "local", article["revision"])
    prefix = "Вступление. "
    article = storage.update_article(db, article["id"], article["revision"], {"text": prefix + text})
    words = [token for sentence in article["sentences"] for token in sentence["tokens"] if token["scope"] == "local"]
    assert [(word["start"], word["stressed"]) for word in words] == [
        (len(prefix), "З+амок"), (len(prefix) + second, "зам+ок"),
    ]
    article = storage.update_article(db, article["id"], article["revision"], {
        "text": article["text"].replace("Замок", "Замочек", 1),
    })
    words = [token for sentence in article["sentences"] for token in sentence["tokens"] if token["scope"] == "local"]
    assert len(words) == 1
    assert words[0]["text"] == "замок"
    assert words[0]["start"] == len(prefix) + second + 2


def test_word_boundary_expansion_drops_local_override(db):
    article = storage.create_article(db, "Лес шумит.")
    article = storage.put_correction(db, article["id"], 0, 3, "л+ес", "local", article["revision"])
    article = storage.update_article(db, article["id"], article["revision"], {"text": "Лесник шумит."})
    assert all(token["scope"] is None for sentence in article["sentences"] for token in sentence["tokens"])


@pytest.mark.parametrize("stressed", ["замок", "+замок", "з+ам+ок", "з+амочек", "замок+"])
def test_stress_validation(stressed):
    with pytest.raises(ValueError):
        validate_stress("замок", stressed)


def test_offsets_are_unicode_codepoints_and_tokens_cover_sentences():
    text = "🌲 Ёлка, ёлка! Тихий лес."
    sentences = segment(text)
    for sentence in sentences:
        assert "".join(token["text"] for token in sentence["tokens"]) == sentence["text"]
        for token in sentence["tokens"]:
            assert text[token["start"]:token["end"]] == token["text"]
    first_word = next(token for token in sentences[0]["tokens"] if token["word"])
    assert first_word["start"] == 2
    assert validate_stress("Ёлка", "+Ёлка") == "+ёлка"


def test_search_and_settings_persist_after_reopen(tmp_path):
    database = tmp_path / "govorun.sqlite3"
    storage.initialize(database)
    connection = storage.connect(database)
    article = storage.create_article(connection, "Содержание бережно сохранено.", "Русское НАЗВАНИЕ")
    storage.update_settings(connection, {"voice": "aidar", "speed": 1.25, "last_article_id": article["id"]})
    storage.update_position(connection, article["id"], 1, article["revision"])
    connection.close()
    reopened = storage.connect(database)
    try:
        assert storage.get_settings(reopened) == {"voice": "aidar", "speed": 1.25, "last_article_id": article["id"]}
        assert storage.get_article(reopened, article["id"])["position"] == 1
        assert storage.list_articles(reopened, "название")[0]["id"] == article["id"]
        assert storage.list_articles(reopened, "БЕРЕЖНО")[0]["id"] == article["id"]
        assert storage.list_articles(reopened, "нет такого слова") == []
    finally:
        reopened.close()


def test_invalid_span_is_rejected_without_revision_change(db):
    article = storage.create_article(db, "Замок закрыт.")
    with pytest.raises(storage.StorageError) as error:
        storage.put_correction(db, article["id"], 1, 5, "ам+ок", "local", article["revision"])
    assert error.value.status == 422
    assert storage.get_article(db, article["id"])["revision"] == article["revision"]
