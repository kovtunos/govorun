"""Single-origin localhost API and built frontend."""

from contextlib import asynccontextmanager
from pathlib import Path
import re
import sqlite3
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt
from starlette.datastructures import Headers
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import storage
from .segmentation import spoken_sentence, validate_stress
from .tts import VOICES, synthesize

LOOPBACK_AUTHORITY = re.compile(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]+)?", re.IGNORECASE)


def loopback_authority(value: str, *, origin: bool = False) -> bool:
    try:
        parsed = urlsplit(value if origin else "http://" + value)
        port = parsed.port
    except ValueError:
        return False
    return bool(parsed.scheme in {"http", "https"} and LOOPBACK_AUTHORITY.fullmatch(parsed.netloc)
                and not parsed.path and not parsed.query and not parsed.fragment
                and (port is None or 0 < port <= 65535))


class LocalhostOnlyMiddleware(TrustedHostMiddleware):
    """TrustedHost validation, including bracketed IPv6, and browser CSRF guard."""

    async def __call__(self, scope, receive, send):
        if scope["type"] not in {"http", "websocket"}:
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        hosts = headers.getlist("host")
        if len(hosts) != 1 or not loopback_authority(hosts[0]):
            return await JSONResponse({"detail": "Разрешён только локальный адрес сервера."}, 400)(scope, receive, send)
        origins = headers.getlist("origin")
        if scope.get("method") not in {"GET", "HEAD", "OPTIONS"} and origins:
            if len(origins) != 1 or not loopback_authority(origins[0], origin=True):
                return await JSONResponse({"detail": "Запрос с внешнего сайта запрещён."}, 403)(scope, receive, send)

        async def no_store(message):
            if message["type"] == "http.response.start" and scope["path"].startswith("/api/"):
                message["headers"] = [(key, value) for key, value in message.get("headers", [])
                                      if key.lower() != b"cache-control"] + [(b"cache-control", b"no-store")]
            await send(message)

        # Starlette's standard host parser splits at ':', so handle verified IPv6 here.
        if urlsplit("http://" + hosts[0]).hostname == "::1":
            return await self.app(scope, receive, no_store)
        return await super().__call__(scope, receive, no_store)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ArticleCreate(Input):
    text: str = ""
    title: str = ""


class ArticleVersion(Input):
    revision: Annotated[StrictInt, Field(ge=1)]


class CleanupUndo(ArticleVersion):
    snapshot: str
    confirm: StrictBool = False


class ArticleUpdate(ArticleVersion):
    text: str = ""
    title: str = ""


class SettingsUpdate(Input):
    voice: str = "xenia"
    speed: Annotated[float, Field(strict=True, ge=0.75, le=2, allow_inf_nan=False)] = 1
    last_article_id: Annotated[StrictInt, Field(ge=1)] | None = None


class PositionUpdate(Input):
    position: StrictInt
    revision: Annotated[StrictInt, Field(ge=1)]


class CorrectionUpdate(Input):
    start: Annotated[StrictInt, Field(ge=0)]
    end: Annotated[StrictInt, Field(gt=0)]
    stressed: str
    scope: Literal["local", "global"]
    revision: Annotated[StrictInt, Field(ge=1)]


class DictionaryUpdate(Input):
    word: str
    stressed: str


class PronunciationUpdate(Input):
    source: str
    replacement: str


class DictionaryTransfer(Input):
    format: Literal["govorun-dictionaries"]
    version: Annotated[StrictInt, Field(ge=1, le=1)]
    stress: list[DictionaryUpdate]
    replacements: list[PronunciationUpdate]


class Preview(Input):
    text: str
    voice: str


def require_voice(voice: str) -> None:
    if voice not in {item["id"] for item in VOICES}:
        raise HTTPException(422, "Неизвестный голос. Выберите голос из настроек.")


def wav(text: str, voice: str) -> Response:
    require_voice(voice)
    if not text.strip():
        raise HTTPException(422, "Нет текста для озвучивания.")
    try:
        audio = synthesize(text, voice)
    except RuntimeError as error:
        raise HTTPException(503, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except Exception as error:
        raise HTTPException(503, f"Ошибка локального синтеза речи: {error}") from error
    if audio is None:
        return Response(status_code=204, headers={"Cache-Control": "no-store"})
    return Response(audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})


def create_app(data_dir: Path | str | None = None, frontend_dir: Path | str | None = None) -> FastAPI:
    database = (Path(data_dir) if data_dir is not None else storage.data_directory()) / "govorun.sqlite3"
    frontend = (Path(frontend_dir) if frontend_dir is not None
                else Path(__file__).resolve().parents[1] / "frontend" / "dist").resolve()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        storage.initialize(database)
        yield

    application = FastAPI(title="Говорун", lifespan=lifespan, docs_url=None, redoc_url=None)
    application.state.database = database
    application.add_middleware(LocalhostOnlyMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]"])

    @application.exception_handler(storage.StorageError)
    async def storage_error(request: Request, error: storage.StorageError):
        return JSONResponse({"detail": error.detail}, status_code=error.status)

    @application.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError):
        if request.url.path == "/api/dictionaries/import":
            return JSONResponse(
                {"detail": "Некорректный файл словарей. Требуются формат govorun-dictionaries, "
                           "целочисленная версия 1 и массивы stress и replacements с текстовыми полями "
                           "word/stressed и source/replacement, без пропущенных или лишних полей."},
                status_code=422,
            )
        return await request_validation_exception_handler(request, error)

    def get_db():
        connection = storage.connect(database)
        try:
            yield connection
        finally:
            connection.close()

    @application.get("/api/bootstrap")
    def bootstrap(db: sqlite3.Connection = Depends(get_db)):
        return {"settings": storage.get_settings(db), "voices": VOICES}

    @application.patch("/api/settings")
    def settings(body: SettingsUpdate, db: sqlite3.Connection = Depends(get_db)):
        changes = body.model_dump(exclude_unset=True)
        if "voice" in changes:
            require_voice(changes["voice"])
        return storage.update_settings(db, changes)

    @application.get("/api/articles")
    def articles(q: str = "", db: sqlite3.Connection = Depends(get_db)):
        return storage.list_articles(db, q)

    @application.post("/api/articles", status_code=201)
    def create(body: ArticleCreate, db: sqlite3.Connection = Depends(get_db)):
        return storage.create_article(db, body.text, body.title)

    @application.get("/api/articles/{article_id}")
    def article(article_id: int, db: sqlite3.Connection = Depends(get_db)):
        return storage.get_article(db, article_id)

    @application.patch("/api/articles/{article_id}")
    def update(article_id: int, body: ArticleUpdate, db: sqlite3.Connection = Depends(get_db)):
        changes = body.model_dump(exclude_unset=True, exclude={"revision"})
        return storage.update_article(db, article_id, body.revision, changes)

    @application.post("/api/articles/{article_id}/cleanup")
    def clean(article_id: int, body: ArticleVersion, db: sqlite3.Connection = Depends(get_db)):
        return storage.clean_article(db, article_id, body.revision)

    @application.post("/api/articles/{article_id}/cleanup/undo")
    def undo_clean(article_id: int, body: CleanupUndo, db: sqlite3.Connection = Depends(get_db)):
        return storage.undo_cleanup(db, article_id, body.revision, body.snapshot, body.confirm)

    @application.get("/api/articles/{article_id}/cleanup/changes")
    def clean_changes(article_id: int, db: sqlite3.Connection = Depends(get_db)):
        return storage.cleanup_changes(db, article_id)

    @application.delete("/api/articles/{article_id}", status_code=204)
    def delete(article_id: int, db: sqlite3.Connection = Depends(get_db)):
        storage.delete_article(db, article_id)
        return Response(status_code=204)

    @application.put("/api/articles/{article_id}/position")
    def position(article_id: int, body: PositionUpdate, db: sqlite3.Connection = Depends(get_db)):
        return storage.update_position(db, article_id, body.position, body.revision)

    @application.put("/api/articles/{article_id}/corrections")
    def correction(article_id: int, body: CorrectionUpdate, db: sqlite3.Connection = Depends(get_db)):
        return storage.put_correction(db, article_id, **body.model_dump())

    @application.delete("/api/articles/{article_id}/corrections/{start}")
    def clear_correction(article_id: int, start: int, revision: Annotated[int, Query(ge=1)],
                         db: sqlite3.Connection = Depends(get_db)):
        return storage.delete_correction(db, article_id, start, revision)

    @application.get("/api/dictionary")
    def dictionary(q: str = "", db: sqlite3.Connection = Depends(get_db)):
        return storage.list_dictionary(db, q)

    @application.put("/api/dictionary")
    def dictionary_put(body: DictionaryUpdate, db: sqlite3.Connection = Depends(get_db)):
        return storage.put_dictionary(db, body.word, body.stressed)

    @application.delete("/api/dictionary/{word}", status_code=204)
    def dictionary_delete(word: str, db: sqlite3.Connection = Depends(get_db)):
        storage.delete_dictionary(db, word)
        return Response(status_code=204)

    @application.get("/api/pronunciations")
    def pronunciations(q: str = "", db: sqlite3.Connection = Depends(get_db)):
        return storage.list_pronunciations(db, q)

    @application.post("/api/pronunciations", status_code=201)
    def pronunciation_create(body: PronunciationUpdate, db: sqlite3.Connection = Depends(get_db)):
        return storage.create_pronunciation(db, body.source, body.replacement)

    @application.put("/api/pronunciations/{pronunciation_id}")
    def pronunciation_update(pronunciation_id: int, body: PronunciationUpdate,
                             db: sqlite3.Connection = Depends(get_db)):
        return storage.update_pronunciation(db, pronunciation_id, body.source, body.replacement)

    @application.delete("/api/pronunciations/{pronunciation_id}", status_code=204)
    def pronunciation_delete(pronunciation_id: int, db: sqlite3.Connection = Depends(get_db)):
        storage.delete_pronunciation(db, pronunciation_id)
        return Response(status_code=204)

    @application.get("/api/dictionaries/export")
    def dictionaries_export(db: sqlite3.Connection = Depends(get_db)):
        return JSONResponse(
            storage.export_dictionaries(db),
            headers={"Content-Disposition": "attachment; filename=govorun-dictionaries.json"},
        )

    @application.post("/api/dictionaries/import")
    def dictionaries_import(body: DictionaryTransfer, db: sqlite3.Connection = Depends(get_db)):
        return storage.import_dictionaries(
            db,
            [item.model_dump() for item in body.stress],
            [item.model_dump() for item in body.replacements],
        )

    @application.get("/api/articles/{article_id}/audio/{sentence_index}")
    def audio(article_id: int, sentence_index: int, revision: Annotated[int, Query(ge=1)],
              voice: str = "xenia", db: sqlite3.Connection = Depends(get_db)):
        selected = storage.get_article(db, article_id)
        if selected["revision"] != revision:
            raise HTTPException(409, "Статья изменилась. Загрузите актуальный текст перед озвучиванием.")
        if not 0 <= sentence_index < len(selected["sentences"]):
            raise HTTPException(422, "Предложение для озвучивания не найдено.")
        return wav(spoken_sentence(selected["sentences"][sentence_index], storage.list_pronunciations(db)), voice)

    @application.post("/api/preview")
    def preview(body: Preview):
        try:
            validate_stress(body.text.replace("+", ""), body.text)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        return wav(body.text, body.voice)

    @application.get("/{path:path}", include_in_schema=False)
    def frontend_file(path: str):
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "API-маршрут не найден.")
        requested = (frontend / path).resolve()
        if not requested.is_relative_to(frontend):
            raise HTTPException(404, "Файл не найден.")
        if requested.is_file():
            return FileResponse(requested)
        index = frontend / "index.html"
        if index.is_file() and not Path(path).suffix:
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        if not index.is_file():
            raise HTTPException(503, "Интерфейс не собран. Выполните npm ci и npm run build в frontend/.")
        raise HTTPException(404, "Файл не найден.")

    return application


app = create_app()
