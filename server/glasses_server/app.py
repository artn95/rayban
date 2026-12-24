import logging
import mimetypes
import secrets
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Protocol

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi import Path as PathParam
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from starlette.datastructures import Headers

from .assistant import AssistantError, ChatAssistant
from .config import Settings
from .storage import EXTENSIONS, Storage, UploadTooLarge

log = logging.getLogger("uvicorn.error")

HISTORY_MESSAGES = 20
MAX_QUESTION_IMAGE_BYTES = 5 * 1024 * 1024
QUESTION_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
MULTIPART_OVERHEAD = 64 * 1024

Sha256 = Annotated[str, PathParam(pattern=r"^[0-9a-f]{64}$")]


class Assistant(Protocol):
    async def answer(
        self, history: list[dict], question: str, image: tuple[str, bytes] | None = None
    ) -> str: ...


class Gatekeeper:
    """Checks the token and the declared size before anything reads the request body.

    FastAPI parses form uploads before it runs dependencies, so checking there would let
    strangers fill the disk.
    """

    def __init__(
        self, app, token: str, max_body_bytes: int, data_dir: Path, min_free_bytes: int
    ) -> None:
        self.app = app
        self.expected = f"Bearer {token}".encode()
        self.max_body_bytes = max_body_bytes
        self.data_dir = data_dir
        self.min_free_bytes = min_free_bytes

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope["path"] == "/health":
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        given = headers.get("authorization", "").encode()
        if not secrets.compare_digest(given, self.expected):
            response = JSONResponse({"detail": "invalid token"}, status_code=401)
        elif (size := int(headers.get("content-length", 0))) > self.max_body_bytes:
            response = JSONResponse({"detail": "the file is too large"}, status_code=413)
        # An upload is briefly on disk twice: the parsed form and the stored copy.
        elif scope["method"] == "POST" and self.free_bytes() - 2 * size < self.min_free_bytes:
            response = JSONResponse({"detail": "not enough disk space"}, status_code=507)
        else:
            response = self.app
        await response(scope, receive, send)

    def free_bytes(self) -> int:
        return shutil.disk_usage(self.data_dir).free


def media_type(file: UploadFile) -> str:
    if file.content_type in EXTENSIONS:
        return file.content_type
    # Some clients send every file as application/octet-stream.
    return mimetypes.guess_type(file.filename or "")[0] or ""


def create_app(settings: Settings | None = None, assistant: Assistant | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    storage = Storage(settings.data_dir, settings.max_upload_bytes)
    if assistant is None and settings.ai_api_key:
        assistant = ChatAssistant(settings)

    app = FastAPI(title="Glasses server", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(
        Gatekeeper,
        token=settings.api_token,
        max_body_bytes=settings.max_upload_bytes + MULTIPART_OVERHEAD,
        data_dir=settings.data_dir,
        min_free_bytes=settings.min_free_bytes,
    )

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.post("/v1/media", status_code=201)
    def upload(
        file: Annotated[UploadFile, File()],
        captured_at: Annotated[datetime | None, Form()] = None,
    ) -> dict:
        content_type = media_type(file)
        if content_type not in EXTENSIONS:
            raise HTTPException(415, f"unsupported file: {file.filename} ({file.content_type})")
        if captured_at and captured_at.tzinfo is None:
            raise HTTPException(422, "captured_at needs a time zone")
        try:
            sha256, is_new = storage.save(file.file, content_type, captured_at or datetime.now(UTC))
        except UploadTooLarge:
            raise HTTPException(413, "the file is too large") from None
        return {"sha256": sha256, "status": "stored" if is_new else "exists"}

    @app.get("/v1/media")
    def list_media(
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict:
        return {"items": storage.list_media(limit, offset)}

    @app.get("/v1/media/{sha256}")
    def download(sha256: Sha256) -> FileResponse:
        item = storage.find(sha256)
        if not item:
            raise HTTPException(404, "not found")
        return FileResponse(storage.root / item["path"], media_type=item["content_type"])

    @app.post("/v1/ask")
    async def ask(
        question: Annotated[str, Form(min_length=1, max_length=8000)],
        conversation_id: Annotated[str | None, Form(max_length=100)] = None,
        image: Annotated[UploadFile | None, File()] = None,
    ) -> dict:
        if assistant is None:
            raise HTTPException(503, "AI_API_KEY is not set, only storage works")
        picture = None
        if image:
            content_type = media_type(image)
            if content_type not in QUESTION_IMAGE_TYPES:
                raise HTTPException(415, "the photo must be JPEG, PNG or WebP")
            data = await image.read(MAX_QUESTION_IMAGE_BYTES + 1)
            if len(data) > MAX_QUESTION_IMAGE_BYTES:
                raise HTTPException(413, "the photo is larger than 5 MB")
            picture = (content_type, data)

        conversation_id = conversation_id or str(uuid.uuid4())
        history = await run_in_threadpool(storage.history, conversation_id, HISTORY_MESSAGES)
        try:
            answer = await assistant.answer(history, question, picture)
        except AssistantError as error:
            log.error("no answer from the AI service: %s", error)
            raise HTTPException(502, "the AI service gave no answer") from error

        # Photos are not kept in the history, only the fact that there was one.
        remembered = f"[к вопросу было приложено фото] {question}" if picture else question
        await run_in_threadpool(storage.add_exchange, conversation_id, remembered, answer)
        return {"conversation_id": conversation_id, "answer": answer}

    return app
