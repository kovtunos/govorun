"""Request-scoped SQLite persistence; write transactions serialize revision checks."""

from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import os
from pathlib import Path
import sqlite3

from .cleanup import clean_text
from .segmentation import edited_position, pronunciation_key, remap_corrections, segment, validate_stress, word_at


class StorageError(Exception):
    def __init__(self, status: int, detail: str):
        self.status = status
        self.detail = detail
        super().__init__(detail)


def data_directory() -> Path:
    if os.environ.get("GOVORUN_DATA_DIR"):
        return Path(os.environ["GOVORUN_DATA_DIR"]).expanduser()
    return Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share"))) / "govorun"


def connect(database: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(database, timeout=30, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.create_function("casefold", 1, str.casefold, deterministic=True)
    return connection


def initialize(database: Path) -> None:
    database.parent.mkdir(parents=True, exist_ok=True)
    connection = connect(database)
    try:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS articles (
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                manual_title INTEGER NOT NULL DEFAULT 0,
                text TEXT NOT NULL,
                position INTEGER NOT NULL DEFAULT 0,
                sentence_count INTEGER NOT NULL,
                revision INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS cleanup_revisions (
                article_id INTEGER PRIMARY KEY REFERENCES articles(id) ON DELETE CASCADE,
                original TEXT NOT NULL,
                cleaned_digest BLOB NOT NULL,
                snapshot TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))),
                cleaned_at TEXT
            );
            CREATE TABLE IF NOT EXISTS settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                voice TEXT NOT NULL DEFAULT 'xenia',
                speed REAL NOT NULL DEFAULT 1 CHECK (speed >= 0.75 AND speed <= 2),
                last_article_id INTEGER REFERENCES articles(id) ON DELETE SET NULL
            );
            INSERT OR IGNORE INTO settings (id) VALUES (1);
            CREATE TABLE IF NOT EXISTS dictionary (
                word TEXT PRIMARY KEY,
                stressed TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS pronunciations (
                id INTEGER PRIMARY KEY,
                source TEXT NOT NULL,
                replacement TEXT NOT NULL,
                source_key TEXT NOT NULL UNIQUE
            );
            CREATE TABLE IF NOT EXISTS corrections (
                article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
                start INTEGER NOT NULL,
                end INTEGER NOT NULL,
                stressed TEXT NOT NULL,
                PRIMARY KEY (article_id, start)
            );
            CREATE INDEX IF NOT EXISTS articles_updated ON articles(updated_at DESC);
        """)
        if not any(row["name"] == "cleaned_at" for row in connection.execute("PRAGMA table_info(cleanup_revisions)")):
            connection.execute("ALTER TABLE cleanup_revisions ADD COLUMN cleaned_at TEXT")
        connection.commit()
    finally:
        connection.close()


@contextmanager
def transaction(connection: sqlite3.Connection):
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        connection.rollback()
        raise
    else:
        connection.commit()


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def automatic_title(text: str) -> str:
    return next((line.strip()[:100] for line in text.splitlines() if line.strip()), "Новая статья")


def article_row(connection: sqlite3.Connection, article_id: int) -> sqlite3.Row:
    row = connection.execute("SELECT * FROM articles WHERE id = ?", (article_id,)).fetchone()
    if row is None:
        raise StorageError(404, "Статья не найдена.")
    return row


def check_revision(row: sqlite3.Row, revision: int) -> None:
    if row["revision"] != revision:
        raise StorageError(409, "Статья уже изменена. Откройте её заново, сохранив несохранённый текст.")


def get_settings(connection: sqlite3.Connection) -> dict:
    return dict(connection.execute("SELECT voice, speed, last_article_id FROM settings WHERE id = 1").fetchone())


def update_settings(connection: sqlite3.Connection, changes: dict) -> dict:
    with transaction(connection):
        if changes.get("last_article_id") is not None:
            article_row(connection, changes["last_article_id"])
        for field in ("voice", "speed", "last_article_id"):
            if field in changes:
                connection.execute(f"UPDATE settings SET {field} = ? WHERE id = 1", (changes[field],))
        return get_settings(connection)


def list_articles(connection: sqlite3.Connection, query: str = "") -> list[dict]:
    rows = connection.execute(
        "SELECT id, title, substr(text, 1, 180) AS preview, position, sentence_count, updated_at "
        "FROM articles WHERE instr(casefold(title), ?) > 0 OR instr(casefold(text), ?) > 0 "
        "ORDER BY updated_at DESC, id DESC", (query.casefold(), query.casefold()),
    )
    return [dict(row) for row in rows]


def get_article(connection: sqlite3.Connection, article_id: int) -> dict:
    own_snapshot = not connection.in_transaction
    if own_snapshot:
        connection.execute("BEGIN")
    try:
        row = article_row(connection, article_id)
        local = {(item["start"], item["end"]): item["stressed"] for item in connection.execute(
            "SELECT start, end, stressed FROM corrections WHERE article_id = ?", (article_id,)
        )}
        dictionary = dict(connection.execute("SELECT word, stressed FROM dictionary"))
        snapshot = connection.execute(
            "SELECT snapshot, cleaned_at FROM cleanup_revisions WHERE article_id = ?", (article_id,)
        ).fetchone()
        return {"id": row["id"], "title": row["title"], "text": row["text"],
                "cleanup_revision": snapshot["snapshot"] if snapshot else None,
                "cleanup_at": snapshot["cleaned_at"] if snapshot else None,
                "position": row["position"], "revision": row["revision"],
                "sentences": segment(row["text"], local, dictionary)}
    finally:
        if own_snapshot:
            connection.rollback()


def create_article(connection: sqlite3.Connection, text: str = "", title: str = "") -> dict:
    manual = bool(title.strip())
    with transaction(connection):
        cursor = connection.execute(
            "INSERT INTO articles (title, manual_title, text, sentence_count, updated_at) VALUES (?, ?, ?, ?, ?)",
            (title.strip() if manual else automatic_title(text), int(manual), text, len(segment(text)), timestamp()),
        )
        return get_article(connection, cursor.lastrowid)


def update_article(connection: sqlite3.Connection, article_id: int, revision: int, changes: dict) -> dict:
    with transaction(connection):
        row = article_row(connection, article_id)
        check_revision(row, revision)
        _apply_edit(connection, row, changes)
        return get_article(connection, article_id)


def _apply_edit(connection: sqlite3.Connection, row: sqlite3.Row, changes: dict) -> None:
    article_id = row["id"]
    text = changes.get("text", row["text"])
    title, manual = row["title"], row["manual_title"]
    if "title" in changes:
        manual = int(bool(changes["title"].strip()))
        title = changes["title"].strip() if manual else automatic_title(text)
    elif not manual:
        title = automatic_title(text)
    text_changed = text != row["text"]
    if not text_changed and title == row["title"] and manual == row["manual_title"]:
        return
    position, count = row["position"], row["sentence_count"]
    if text_changed:
        position = edited_position(row["text"], text, position)
        count = len(segment(text))
        corrections = [dict(item) for item in connection.execute(
            "SELECT start, end, stressed FROM corrections WHERE article_id = ?", (article_id,)
        )]
        if corrections:
            remapped = remap_corrections(row["text"], text, corrections)
            connection.execute("DELETE FROM corrections WHERE article_id = ?", (article_id,))
            connection.executemany(
                "INSERT INTO corrections (article_id, start, end, stressed) VALUES (?, ?, ?, ?)",
                [(article_id, item["start"], item["end"], item["stressed"]) for item in remapped],
            )
    connection.execute(
        "UPDATE articles SET text = ?, title = ?, manual_title = ?, position = ?, sentence_count = ?, "
        "revision = revision + 1, updated_at = ? WHERE id = ?",
        (text, title, manual, position, count, timestamp(), article_id),
    )


def clean_article(connection: sqlite3.Connection, article_id: int, revision: int) -> dict:
    with transaction(connection):
        row = article_row(connection, article_id)
        check_revision(row, revision)
        cleaned = clean_text(row["text"])
        if cleaned != row["text"]:
            connection.execute(
                "INSERT OR REPLACE INTO cleanup_revisions (article_id, original, cleaned_digest, cleaned_at) VALUES (?, ?, ?, ?)",
                (article_id, row["text"], sha256(cleaned.encode()).digest(), timestamp()),
            )
            _apply_edit(connection, row, {"text": cleaned})
        return get_article(connection, article_id)


def _cleanup_revision(connection: sqlite3.Connection, article_id: int) -> sqlite3.Row:
    snapshot = connection.execute(
        "SELECT original, cleaned_digest, snapshot FROM cleanup_revisions WHERE article_id = ?", (article_id,)
    ).fetchone()
    if snapshot is None:
        raise StorageError(404, "Нет сохранённой ревизии очистки.")
    return snapshot


def undo_cleanup(connection: sqlite3.Connection, article_id: int, revision: int, snapshot_id: str, confirm: bool) -> dict:
    with transaction(connection):
        row = article_row(connection, article_id)
        check_revision(row, revision)
        snapshot = _cleanup_revision(connection, article_id)
        if snapshot["snapshot"] != snapshot_id:
            raise StorageError(409, "Сохранённая ревизия очистки изменилась.")
        if not confirm and sha256(row["text"].encode()).digest() != snapshot["cleaned_digest"]:
            raise StorageError(412, "После очистки текст менялся.")
        _apply_edit(connection, row, {"text": snapshot["original"]})
        connection.execute("DELETE FROM cleanup_revisions WHERE article_id = ?", (article_id,))
        return get_article(connection, article_id)


def cleanup_changes(connection: sqlite3.Connection, article_id: int) -> dict:
    snapshot = _cleanup_revision(connection, article_id)
    original = snapshot["original"]
    changes = []
    cleaned = clean_text(original, changes=changes)
    if sha256(cleaned.encode()).digest() != snapshot["cleaned_digest"]:
        raise StorageError(409, "Правила очистки изменились. Исходная ревизия доступна для отмены.")
    return {"changes": changes}


def delete_article(connection: sqlite3.Connection, article_id: int) -> None:
    with transaction(connection):
        article_row(connection, article_id)
        connection.execute("DELETE FROM articles WHERE id = ?", (article_id,))


def update_position(connection: sqlite3.Connection, article_id: int, position: int, revision: int) -> dict:
    with transaction(connection):
        row = article_row(connection, article_id)
        check_revision(row, revision)
        position = max(0, min(position, row["sentence_count"]))
        connection.execute("UPDATE articles SET position = ? WHERE id = ?", (position, article_id))
        return {"position": position}


def put_correction(connection: sqlite3.Connection, article_id: int, start: int, end: int,
                   stressed: str, scope: str, revision: int) -> dict:
    with transaction(connection):
        row = article_row(connection, article_id)
        check_revision(row, revision)
        try:
            word = word_at(row["text"], start, end)
            stressed = validate_stress(word, stressed)
        except ValueError as error:
            raise StorageError(422, str(error)) from error
        if scope == "local":
            connection.execute(
                "INSERT INTO corrections (article_id, start, end, stressed) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(article_id, start) DO UPDATE SET end = excluded.end, stressed = excluded.stressed",
                (article_id, start, end, stressed),
            )
        elif scope == "global":
            connection.execute(
                "INSERT INTO dictionary (word, stressed) VALUES (?, ?) "
                "ON CONFLICT(word) DO UPDATE SET stressed = excluded.stressed", (word.casefold(), stressed),
            )
        else:
            raise StorageError(422, "Неизвестная область исправления.")
        connection.execute("UPDATE articles SET revision = revision + 1, updated_at = ? WHERE id = ?",
                           (timestamp(), article_id))
        return get_article(connection, article_id)


def delete_correction(connection: sqlite3.Connection, article_id: int, start: int, revision: int) -> dict:
    with transaction(connection):
        check_revision(article_row(connection, article_id), revision)
        deleted = connection.execute("DELETE FROM corrections WHERE article_id = ? AND start = ?", (article_id, start))
        if deleted.rowcount:
            connection.execute("UPDATE articles SET revision = revision + 1, updated_at = ? WHERE id = ?",
                               (timestamp(), article_id))
        return get_article(connection, article_id)


def list_dictionary(connection: sqlite3.Connection, query: str = "") -> list[dict]:
    return [dict(row) for row in connection.execute(
        "SELECT word, stressed FROM dictionary WHERE instr(word, ?) > 0 ORDER BY word", (query.casefold(),)
    )]


def put_dictionary(connection: sqlite3.Connection, word: str, stressed: str) -> dict:
    try:
        stressed = validate_stress(word, stressed)
    except ValueError as error:
        raise StorageError(422, str(error)) from error
    word = word.casefold()
    with transaction(connection):
        connection.execute("INSERT INTO dictionary (word, stressed) VALUES (?, ?) "
                           "ON CONFLICT(word) DO UPDATE SET stressed = excluded.stressed", (word, stressed))
    return {"word": word, "stressed": stressed}


def delete_dictionary(connection: sqlite3.Connection, word: str) -> None:
    with transaction(connection):
        deleted = connection.execute("DELETE FROM dictionary WHERE word = ?", (word.casefold(),))
        if not deleted.rowcount:
            raise StorageError(404, "Слово не найдено в словаре.")


def list_pronunciations(connection: sqlite3.Connection, query: str = "") -> list[dict]:
    return [dict(row) for row in connection.execute(
        "SELECT id, source, replacement FROM pronunciations "
        "WHERE instr(casefold(source), ?) > 0 OR instr(casefold(replacement), ?) > 0 "
        "ORDER BY source_key, id", (query.casefold(), query.casefold())
    )]


def pronunciation_values(source: str, replacement: str) -> tuple[str, str, str]:
    source, replacement = source.strip(), replacement.strip()
    if not source or not replacement:
        raise StorageError(422, "Укажите исходный текст и его произношение.")
    return source, replacement, pronunciation_key(source)


def create_pronunciation(connection: sqlite3.Connection, source: str, replacement: str) -> dict:
    source, replacement, key = pronunciation_values(source, replacement)
    with transaction(connection):
        try:
            cursor = connection.execute(
                "INSERT INTO pronunciations (source, replacement, source_key) VALUES (?, ?, ?)",
                (source, replacement, key),
            )
        except sqlite3.IntegrityError as error:
            raise StorageError(409, "Произношение для этого текста уже существует.") from error
        return {"id": cursor.lastrowid, "source": source, "replacement": replacement}


def update_pronunciation(connection: sqlite3.Connection, pronunciation_id: int,
                         source: str, replacement: str) -> dict:
    source, replacement, key = pronunciation_values(source, replacement)
    with transaction(connection):
        try:
            updated = connection.execute(
                "UPDATE pronunciations SET source = ?, replacement = ?, source_key = ? WHERE id = ?",
                (source, replacement, key, pronunciation_id),
            )
        except sqlite3.IntegrityError as error:
            raise StorageError(409, "Произношение для этого текста уже существует.") from error
        if not updated.rowcount:
            raise StorageError(404, "Произношение не найдено в словаре.")
        return {"id": pronunciation_id, "source": source, "replacement": replacement}


def delete_pronunciation(connection: sqlite3.Connection, pronunciation_id: int) -> None:
    with transaction(connection):
        deleted = connection.execute("DELETE FROM pronunciations WHERE id = ?", (pronunciation_id,))
        if not deleted.rowcount:
            raise StorageError(404, "Произношение не найдено в словаре.")


def export_dictionaries(connection: sqlite3.Connection) -> dict:
    own_snapshot = not connection.in_transaction
    if own_snapshot:
        connection.execute("BEGIN")
    try:
        return {
            "format": "govorun-dictionaries",
            "version": 1,
            "stress": list_dictionary(connection),
            "replacements": [dict(row) for row in connection.execute(
                "SELECT source, replacement FROM pronunciations ORDER BY source_key, id"
            )],
        }
    finally:
        if own_snapshot:
            connection.rollback()


def import_dictionaries(connection: sqlite3.Connection, stress: list[dict],
                        replacements: list[dict]) -> dict:
    stress_rows = []
    stress_keys = set()
    for index, item in enumerate(stress, 1):
        word = item["word"].casefold()
        try:
            stressed = validate_stress(item["word"], item["stressed"])
        except ValueError as error:
            raise StorageError(422, f"Словарь ударений, запись {index}: {error}") from error
        if word in stress_keys:
            raise StorageError(422, f"Словарь ударений: слово «{word}» повторяется в файле.")
        stress_keys.add(word)
        stress_rows.append((word, stressed))

    replacement_rows = []
    replacement_keys = set()
    for index, item in enumerate(replacements, 1):
        try:
            source, replacement, key = pronunciation_values(item["source"], item["replacement"])
        except StorageError as error:
            raise StorageError(422, f"Словарь замен, запись {index}: {error.detail}") from error
        if key in replacement_keys:
            raise StorageError(422, f"Словарь замен: исходный текст «{source}» повторяется в файле.")
        replacement_keys.add(key)
        replacement_rows.append((source, replacement, key))

    with transaction(connection):
        stress_added = connection.executemany(
            "INSERT OR IGNORE INTO dictionary (word, stressed) VALUES (?, ?)", stress_rows,
        ).rowcount
        replacements_added = connection.executemany(
            "INSERT OR IGNORE INTO pronunciations (source, replacement, source_key) VALUES (?, ?, ?)",
            replacement_rows,
        ).rowcount
    return {
        "stress": {"added": stress_added, "skipped": len(stress_rows) - stress_added},
        "replacements": {
            "added": replacements_added, "skipped": len(replacement_rows) - replacements_added,
        },
    }
