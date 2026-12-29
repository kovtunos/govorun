"""Offline Silero synthesis. The model is installed separately, never fetched at runtime."""
from __future__ import annotations

import io
import os
import re
from html import escape
from pathlib import Path
import threading
import textwrap
import wave

from .centuries import expand_centuries

VOICES = [
    {"id": "aidar", "name": "Айдар"},
    {"id": "baya", "name": "Байя"},
    {"id": "kseniya", "name": "Ксения"},
    {"id": "xenia", "name": "Ксения (альтернативный)"},
    {"id": "eugene", "name": "Евгений"},
]
MODEL_ID = "v5_6_ru"
SAMPLE_RATE = 48000
_lock = threading.Lock()
_model = None
_DASH = re.compile(r"[—–]|(?<!\S)-(?=\s|$)")
_DASH_PAUSE_MS = 250
_DECORATIVE_LINE = re.compile(r"([*\-—–_=~•·])(?:[ \t]*\1){2,}|[⁂⁎✽❦❧](?:[ \t]*[⁂⁎✽❦❧])*")
_LIST_MARKER = re.compile(r"^[ \t]*[•◦▪‣►][ \t]*")
_COPY_ARTIFACTS = str.maketrans({"\u200b": None, "\ufeff": None, "\u00ad": None, "\u00a0": " ", "\u202f": " "})
_FOOTNOTE_REFERENCE = re.compile(r"\[\^[^\[\]\s]+\]")
_OMISSION = re.compile(r"<[ \t]*(?:\.{3}|…)[ \t]*>|\[[ \t]*(?:\.{3}|…)[ \t]*\]")
# Keep leading numeric/operator comparisons, not just inline comparisons.
_QUOTE_MARKER = re.compile(r"^[ \t]*(?:>[ \t]*)+(?![> \t=+\-−\d])")


def _speech_inputs(text: str) -> list[dict[str, str]]:
    """Clean speech-only decoration; add SSML only for punctuation dashes."""
    text = _OMISSION.sub(" ", _FOOTNOTE_REFERENCE.sub(" ", text.translate(_COPY_ARTIFACTS)))
    lines = (_QUOTE_MARKER.sub("", line) for line in text.splitlines())
    text = "\n".join(
        _LIST_MARKER.sub("", line) for line in lines
        if not _DECORATIVE_LINE.fullmatch(line.strip())
    )
    chunks = textwrap.wrap(expand_centuries(text), width=500, break_long_words=False, break_on_hyphens=False)
    if any(len(chunk) > 500 for chunk in chunks):
        raise ValueError("Слово длиннее 500 символов: проверь пробелы в тексте")
    normalized = " ".join(chunks)
    pauses = []
    for match in _DASH.finditer(normalized):
        left, right = match.start() - 1, match.end()
        while left >= 0 and normalized[left].isspace():
            left -= 1
        while right < len(normalized) and normalized[right].isspace():
            right += 1
        if left < 0 or right >= len(normalized):
            continue
        number_start = right + 1 if normalized[right] in "+-−" else right
        if normalized[left].isdigit() and number_start < len(normalized) and normalized[number_start].isdigit():
            continue
        pauses.append(match.start())

    spans = []
    offset = 0
    for chunk in chunks:
        spans.append([offset, offset + len(chunk)])
        offset += len(chunk) + 1
    # Silero discards a break before the first word. A dash at a chunk
    # boundary therefore belongs to the end of the previous chunk.
    for index in range(1, len(spans)):
        start = spans[index][0]
        if start in pauses:
            previous = index - 1
            while previous > 0 and spans[previous][0] == spans[previous][1]:
                previous -= 1
            spans[previous][1] = start + 1
            spans[index][0] += 1

    inputs = []
    for start, end in spans:
        if start == end:
            continue
        positions = [position for position in pauses if start <= position < end]
        if not positions:
            inputs.append({"text": normalized[start:end]})
            continue
        parts = ["<speak>"]
        cursor = start
        for position in positions:
            parts.append(escape(normalized[cursor:position], quote=False))
            parts.append(f'<break time="{_DASH_PAUSE_MS}ms"/>')
            cursor = position + 1
        parts.append(escape(normalized[cursor:end], quote=False))
        parts.append("</speak>")
        inputs.append({"ssml_text": "".join(parts)})
    return inputs


def model_path() -> Path:
    data = Path(os.environ.get("GOVORUN_DATA_DIR", Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "govorun"))
    return Path(os.environ.get("GOVORUN_MODEL", data / "models" / f"{MODEL_ID}.pt"))


def synthesize(text: str, voice: str) -> bytes | None:
    """Return mono PCM16 WAV, or None for decoration; serialize model calls."""
    global _model
    if voice not in {item["id"] for item in VOICES}:
        raise ValueError("Неизвестный голос")
    if not text.strip():
        raise ValueError("Нет текста для озвучивания")
    inputs = _speech_inputs(text)
    if not inputs:
        return None
    with _lock:
        import torch

        if _model is None:
            path = model_path()
            if not path.is_file():
                raise RuntimeError("Модель Silero не установлена. Запусти .venv/bin/python scripts/download_model.py из папки Говоруна.")
            torch.set_num_threads(min(4, os.cpu_count() or 1))
            _model = torch.package.PackageImporter(str(path)).load_pickle("tts_models", "model")
            _model.to(torch.device("cpu"))
        # Limit each model call without splitting words or stress markers.
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as output, torch.inference_mode():
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(SAMPLE_RATE)
            for speech_input in inputs:
                audio = _model.apply_tts(
                    **speech_input,
                    speaker=voice,
                    sample_rate=SAMPLE_RATE,
                    put_accent=True,
                    put_yo=True,
                    put_stress_homo=True,
                    put_yo_homo=True,
                )
                pcm = audio.detach().cpu().clamp_(-1, 1).mul_(32767).to(torch.int16).numpy().tobytes()
                output.writeframes(pcm)
        return buffer.getvalue()
