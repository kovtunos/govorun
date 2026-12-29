"""Unicode-codepoint segmentation and pronunciation overrides."""

from difflib import SequenceMatcher
import re

from razdel import sentenize

WORD = re.compile(r"[А-Яа-яЁё]+\Z")
TOKEN = re.compile(r"[А-Яа-яЁё]+|[^А-Яа-яЁё]+")
VOWELS = frozenset("аеёиоуыэюя")


def _spans(text: str):
    # razdel can emit an empty sentinel for a blank draft.
    return (span for span in sentenize(text) if span.text.strip())


def validate_stress(word: str, stressed: str) -> str:
    """Return a casefolded override, rejecting altered words or invalid stress."""
    if not WORD.fullmatch(word):
        raise ValueError("Выберите русское слово целиком.")
    if stressed.count("+") != 1:
        raise ValueError("Укажите ровно одно ударение знаком + перед гласной.")
    position = stressed.index("+")
    if position + 1 >= len(stressed) or stressed[position + 1].casefold() not in VOWELS:
        raise ValueError("Знак + должен стоять непосредственно перед русской гласной.")
    if stressed.replace("+", "").casefold() != word.casefold():
        raise ValueError("Исправление не должно менять буквы исходного слова.")
    return stressed.casefold()


def apply_case(word: str, stressed: str) -> str:
    """Keep the source word's exact spelling/case, inserting only the stress mark."""
    position = stressed.index("+")
    return word[:position] + "+" + word[position:]


def segment(text: str, local: dict | None = None, dictionary: dict | None = None) -> list[dict]:
    local = local or {}
    dictionary = dictionary or {}
    sentences = []
    for index, sentence in enumerate(_spans(text)):
        tokens = []
        for match in TOKEN.finditer(sentence.text):
            word = match.group()
            start = sentence.start + match.start()
            end = sentence.start + match.end()
            is_word = bool(WORD.fullmatch(word))
            stressed = None
            scope = None
            if is_word:
                override = local.get((start, end))
                if override is not None:
                    stressed, scope = apply_case(word, override), "local"
                elif word.casefold() in dictionary:
                    stressed = apply_case(word, dictionary[word.casefold()])
                    scope = "global"
            tokens.append({"text": word, "start": start, "end": end, "word": is_word,
                           "stressed": stressed, "scope": scope})
        sentences.append({"index": index, "text": sentence.text, "start": sentence.start,
                          "end": sentence.stop, "tokens": tokens})
    return sentences


def word_at(text: str, start: int, end: int) -> str:
    for sentence in segment(text):
        for token in sentence["tokens"]:
            if token["start"] == start and token["end"] == end and token["word"]:
                return token["text"]
    raise ValueError("Выбранный диапазон больше не соответствует целому русскому слову.")


def remap_corrections(old: str, new: str, corrections: list[dict]) -> list[dict]:
    """Keep only whole, unchanged word spans moved by a text edit."""
    if not corrections:
        return []
    blocks = SequenceMatcher(None, old, new, autojunk=False).get_matching_blocks()
    words = {(token["start"], token["end"]) for sentence in segment(new)
             for token in sentence["tokens"] if token["word"]}
    remapped = []
    for correction in corrections:
        for block in blocks:
            if block.a <= correction["start"] and correction["end"] <= block.a + block.size:
                shift = block.b - block.a
                start, end = correction["start"] + shift, correction["end"] + shift
                if (start, end) in words:
                    remapped.append({"start": start, "end": end, "stressed": correction["stressed"]})
                break
    return remapped


def edited_position(old: str, new: str, position: int) -> int:
    before = [sentence.text for sentence in _spans(old)]
    after = [sentence.text for sentence in _spans(new)]
    if before == after:
        return min(position, len(after))
    first = 0
    while first < min(len(before), len(after)) and before[first] == after[first]:
        first += 1
    return min(first, len(after))


def pronunciation_key(source: str) -> str:
    """Ignore case and spaces after internal abbreviation dots, not alphabets."""
    return re.sub(r"(?<=\.)\s+(?=[^\W\d_])", "", source.strip()).casefold()


def spoken_sentence(sentence: dict, pronunciations: list[dict] | None = None) -> str:
    """Render speech overrides against original offsets; never rewrite the article."""
    if not pronunciations:
        return "".join(token["stressed"] or token["text"] for token in sentence["tokens"])

    entries = sorted(
        [(pronunciation_key(entry["source"]), entry["replacement"]) for entry in pronunciations],
        key=lambda entry: len(entry[0]), reverse=True,
    )
    patterns = []
    replacements = {}
    for index, (source, replacement) in enumerate(entries):
        parts = []
        for offset, character in enumerate(source):
            parts.append(re.escape(character))
            if character == "." and offset + 1 < len(source) and source[offset + 1].isalpha():
                parts.append(r"\s*")
        name = f"entry_{index}"
        patterns.append(f"(?P<{name}>{''.join(parts)})")
        replacements[name] = replacement
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(patterns) + r")(?!\w)", re.IGNORECASE)
    base = sentence["start"]
    local = [(token["start"] - base, token["end"] - base)
             for token in sentence["tokens"] if token["scope"] == "local"]
    edits = []
    for match in pattern.finditer(sentence["text"]):
        if any(start < match.end() and end > match.start() for start, end in local):
            continue
        edits.append((match.start(), match.end(), replacements[match.lastgroup]))

    # A replacement owns its source span. Global stress within it must not leak
    # into the replacement, while local stress has already protected its span.
    replacements_spans = [(start, end) for start, end, _ in edits]
    for token in sentence["tokens"]:
        if not token["stressed"]:
            continue
        start, end = token["start"] - base, token["end"] - base
        if not any(left < end and right > start for left, right in replacements_spans):
            edits.append((start, end, token["stressed"]))
    parts = []
    offset = 0
    for start, end, replacement in sorted(edits):
        parts.extend((sentence["text"][offset:start], replacement))
        offset = end
    parts.append(sentence["text"][offset:])
    return "".join(parts)
