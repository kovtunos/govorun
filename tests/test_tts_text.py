import pytest

from xml.etree import ElementTree as ET

from govorun.segmentation import segment, spoken_sentence
from govorun.tts import _speech_inputs


def speech_events(text):
    """Decode the actual synthesis input as spoken text and pause durations."""
    events = []
    for speech_input in _speech_inputs(text):
        if "text" in speech_input:
            events.append(speech_input["text"])
            continue
        root = ET.fromstring(speech_input["ssml_text"])
        if root.text:
            events.append(root.text)
        for child in root:
            assert child.tag == "break"
            events.append(int(child.attrib["time"].removesuffix("ms")))
            if child.tail:
                events.append(child.tail)
    return events


@pytest.mark.parametrize(("source", "expected"), [
    ("В XVII веке.", "В семнадцатом веке."),
    ("С конца XVII века.", "С конца семнадцатого века."),
    ("К XVII веку.", "К семнадцатому веку."),
    ("Между II и III веком.", "Между II и третьим веком."),
    ("Наступил XXI век.", "Наступил двадцать первый век."),
    ("В XL веке до н. э.", "В сороковом веке до н. э."),
    ("В CIII веке.", "В сто третьем веке."),
])
def test_century_case_at_synthesis_input(source, expected):
    assert speech_events(source) == [expected]


def test_ambiguous_or_malformed_centuries_are_not_repaired():
    source = "XII1 века, IIX века, xii века, MIX42 века, XVII глава, XIV в., XVII вековой, XVII век+ами."
    assert speech_events(source) == [source]


@pytest.mark.parametrize("source", [
    "При Николае II век пара подходил к концу.",
    "Память о Петре I век+ами сохранялась.",
])
def test_regnal_numbers_do_not_become_centuries(source):
    assert speech_events(source) == [source]


def test_century_expansion_keeps_sentence_offsets_and_stress_overrides():
    source = "Предисловие. В XVII веке стоял замок."
    sentence = segment(source, dictionary={"веке": "в+еке", "замок": "з+амок"})[1]
    assert speech_events(spoken_sentence(sentence)) == ["В семнадцатом в+еке стоял з+амок."]
    assert source[sentence["start"]:sentence["end"]] == sentence["text"] == "В XVII веке стоял замок."


def test_century_expands_before_model_chunks_are_sized():
    prefix = "Слово " * 82
    chunks = speech_events(prefix + "в XVII веке.")
    assert " ".join(chunks) == prefix + "в семнадцатом веке."
    assert all(len(chunk) <= 500 for chunk in chunks)


def test_typographic_dashes_and_separate_hyphen_create_pauses():
    source = "Первое — пояснение, второе–уточнение, третье - вывод."
    events = speech_events(source)
    assert [event for event in events if isinstance(event, int)] == [250, 250, 250]
    assert "".join(event for event in events if isinstance(event, str)) == source.replace("—", "").replace("–", "").replace(" - ", "  ")


def test_word_hyphens_dates_and_signed_numeric_ranges_are_unchanged():
    source = "По-русски, кто-то, 2026-11-07, 10–20, 10 — 20 и от -10 – -5 градусов."
    assert speech_events(source) == [source]


def test_dialogue_markers_do_not_add_leading_or_trailing_silence():
    source = "— Привет. До встречи —"
    assert speech_events(source) == [source]


def test_parenthetical_dashes_preserve_word_order_and_explicit_stress():
    source = "Это — з+амок, а не зам+ок — сказал он."
    assert speech_events(source) == ["Это ", 250, " з+амок, а не зам+ок ", 250, " сказал он."]


def test_xml_like_text_is_literal_not_user_supplied_ssml():
    source = 'Если a < b & c > d — это <break time="9s"/> текст.'
    events = speech_events(source)
    assert [event for event in events if isinstance(event, int)] == [250]
    assert "".join(event for event in events if isinstance(event, str)) == source.replace("—", "")


def test_dash_at_long_sentence_chunk_boundary_keeps_its_pause():
    prefix = "Слово " * 83 + "мы"
    source = prefix + " — продолжение предложения."
    events = speech_events(source)
    pause = events.index(250)
    assert "".join(events[:pause]).rstrip().endswith("мы")
    assert "".join(events[pause + 1:]).lstrip() == "продолжение предложения."
    assert events.count(250) == 1


def test_numeric_range_across_chunk_boundary_does_not_become_a_pause():
    prefix = "Слово " * 83 + "10"
    source = prefix + " – 20 градусов."
    events = speech_events(source)
    assert all(isinstance(event, str) for event in events)
    assert " ".join(events) == source


@pytest.mark.parametrize("separator", [
    "***", "* * *", "⁂", "⁎", "✽", "❦", "❧",
    "---", "———", "–––", "___", "===", "~~~", "•••", "···", "• • •",
])
def test_decorative_lines_leave_no_speech_input(separator):
    assert speech_events(f" \t{separator}\t ") == []
    assert speech_events(f"Первое.\n{separator}\nВторое.") == ["Первое. Второе."]


@pytest.mark.parametrize("marker", ["•", "◦", "▪", "‣", "►"])
def test_list_markers_do_not_remove_list_text_or_inline_symbols(marker):
    assert speech_events(f"  {marker} Первый пункт.\n{marker}Второй пункт.") == [
        "Первый пункт. Второй пункт."
    ]
    assert speech_events(f"Первое {marker} второе.") == [f"Первое {marker} второе."]


def test_invisible_copy_artifacts_are_cleaned_without_changing_stress():
    assert speech_events("\ufeffЗ+амок\u00a0и\u202fсло\u00adво\u200b.") == ["З+амок и слово."]
    assert speech_events("\ufeff\u200b\u00ad") == []


def test_meaningful_symbols_and_inline_stars_are_not_decoration():
    source = "З+амок: + − × / % № ₽ $ € @ # * … 2*3 и *** внутри фразы."
    assert speech_events(source) == [source]
    for source in ["*", "**", "-", "—", "_", "=", "~", "...", "…", "2*3"]:
        assert speech_events(source) == [source]


def test_long_decorative_line_is_removed_before_model_length_check():
    assert speech_events("*" * 1000 + "\nПродолжение.") == ["Продолжение."]


def test_long_non_decorative_word_still_reports_an_error():
    with pytest.raises(ValueError):
        speech_events("а" * 501)


@pytest.mark.parametrize("reference", ["[^3]", "[^note]", "[^примечание]"])
def test_footnote_references_are_not_speech_or_spoken_numbers(reference):
    assert speech_events(reference) == []
    assert "".join(speech_events(f"Пример исправлен.{reference}\nСледующий абзац.")).split() == [
        "Пример", "исправлен.", "Следующий", "абзац."
    ]
    assert speech_events(f"Первое{reference}второе.") == ["Первое второе."]


def test_footnote_cleanup_preserves_quote_text_and_comparisons():
    source = "> Цитата.[^3]\n\nЗначение a > b, [3] и з+амок."
    assert "".join(speech_events(source)).split() == [
        "Цитата.", "Значение", "a", ">", "b,", "[3]", "и", "з+амок."
    ]


@pytest.mark.parametrize("marker", ["<...>", "<…>", "[...]", "[…]", "< ... >", "[ … ]"])
def test_omission_markers_leave_only_surrounding_words(marker):
    assert speech_events(marker) == []
    assert "".join(speech_events(f"Начало{marker}конец.")).split() == ["Начало", "конец."]


@pytest.mark.parametrize("source", ["> Цитата.", "  >Цитата.", ">> Цитата.", "> > Цитата."])
def test_leading_quote_markers_preserve_quoted_text(source):
    assert speech_events(source) == ["Цитата."]


@pytest.mark.parametrize("source", [">", "> >", "> ***", "> <...>", "> [...]"])
def test_empty_or_decorative_quotes_have_no_speech(source):
    assert speech_events(source) == []


def test_quote_and_omission_cleanup_preserves_comparisons_and_bracketed_text():
    for source in [
        "a > b, a < b, <текст>, [текст], [3] и <break/>.",
        "> 5", "> -5", "> +5", "> −5", ">= 5", ">> 5",
    ]:
        assert speech_events(source) == [source]
