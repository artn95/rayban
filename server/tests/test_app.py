import asyncio
import dataclasses
import hashlib

import pytest
from fastapi.testclient import TestClient

from glasses_server.app import create_app
from glasses_server.assistant import AssistantError

VIDEO = b"video bytes" * 1000
SHA = hashlib.sha256(VIDEO).hexdigest()
TAKEN = "2026-12-22T08:00:00+10:00"


class FakeAssistant:
    def __init__(self):
        self.calls = []
        self.error = None

    async def answer(self, history, question, image=None):
        self.calls.append((history, question, image))
        if self.error:
            raise self.error
        return f"ответ {len(self.calls)}"


@pytest.fixture
def assistant():
    return FakeAssistant()


@pytest.fixture
def client(settings, assistant):
    app = create_app(settings, assistant)
    return TestClient(app, headers={"Authorization": f"Bearer {settings.api_token}"})


def upload(client, content=VIDEO, name="a.mp4", content_type="video/mp4", captured_at=TAKEN):
    return client.post(
        "/v1/media",
        files={"file": (name, content, content_type)},
        data={"captured_at": captured_at} if captured_at else {},
    )


def stored_files(tmp_path):
    return [p for d in ("media", "tmp") for p in (tmp_path / d).rglob("*") if p.is_file()]


@pytest.mark.parametrize("header", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": "t" * 32}])
@pytest.mark.parametrize(
    ("method", "path"),
    [("POST", "/v1/media"), ("GET", "/v1/media"), ("GET", f"/v1/media/{SHA}"), ("POST", "/v1/ask")],
)
def test_requires_token(settings, assistant, method, path, header):
    anonymous = TestClient(create_app(settings, assistant))
    assert anonymous.request(method, path, headers=header).status_code == 401
    assert anonymous.get("/health").status_code == 200


def test_body_is_not_read_without_a_token(settings, assistant):
    sent = []

    async def receive():
        raise AssertionError("the body was read")

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": "POST", "path": "/v1/media", "headers": []}
    asyncio.run(create_app(settings, assistant)(scope, receive, send))
    assert sent[0]["status"] == 401


@pytest.mark.parametrize("change", [{"api_token": "short"}, {"ai_model": ""}, {"ai_base_url": ""}])
def test_bad_settings_are_refused(settings, change):
    with pytest.raises(ValueError):
        dataclasses.replace(settings, **change)


def test_upload_list_and_download(client, tmp_path):
    response = upload(client)
    assert (response.status_code, response.json()) == (201, {"sha256": SHA, "status": "stored"})
    # 08:00 in Vladivostok is still the previous day in UTC.
    assert (tmp_path / "media/2026/12/21" / f"{SHA}.mp4").read_bytes() == VIDEO

    [item] = client.get("/v1/media").json()["items"]
    assert (item["sha256"], item["size"]) == (SHA, len(VIDEO))
    download = client.get(f"/v1/media/{SHA}")
    assert download.content == VIDEO
    assert download.headers["content-type"] == "video/mp4"
    assert client.get(f"/v1/media/{'0' * 64}").status_code == 404


def test_repeated_upload_is_stored_once(client, tmp_path):
    upload(client)
    again = upload(client, captured_at=None)
    assert again.json() == {"sha256": SHA, "status": "exists"}
    assert len(stored_files(tmp_path)) == 1
    assert len(client.get("/v1/media").json()["items"]) == 1


def test_type_is_guessed_from_the_name(client, tmp_path):
    upload(client, name="IMG_1.HEIC", content_type="application/octet-stream")
    assert [p.suffix for p in stored_files(tmp_path)] == [".heic"]


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ({"content": b"x" * 100_001}, 413),
        ({"content": b"x" * 200_000}, 413),
        ({"name": "a.html", "content_type": "text/html"}, 415),
        ({"captured_at": "2026-12-22T08:00:00"}, 422),
    ],
)
def test_bad_upload_leaves_nothing_behind(client, tmp_path, change, status):
    assert upload(client, **change).status_code == status
    assert stored_files(tmp_path) == []
    assert client.get("/v1/media").json()["items"] == []


def test_conversation_is_remembered(client, assistant):
    photo = {"image": ("a.jpg", b"jpeg", "image/jpeg")}
    first = client.post("/v1/ask", data={"question": "Что это?"}, files=photo).json()
    assert first["answer"] == "ответ 1"
    assert assistant.calls[0] == ([], "Что это?", ("image/jpeg", b"jpeg"))

    follow_up = {"question": "А сколько стоит?", "conversation_id": first["conversation_id"]}
    client.post("/v1/ask", data=follow_up)
    history, _, image = assistant.calls[1]
    assert history == [
        {"role": "user", "content": "[к вопросу было приложено фото] Что это?"},
        {"role": "assistant", "content": "ответ 1"},
    ]
    assert image is None

    client.post("/v1/ask", data={"question": "Новый разговор"})
    assert assistant.calls[2][0] == []


def test_ai_failure_is_reported_and_not_remembered(client, assistant):
    assistant.error = AssistantError("down")
    body = {"question": "Привет", "conversation_id": "c1"}
    assert client.post("/v1/ask", data=body).status_code == 502
    assistant.error = None
    client.post("/v1/ask", data=body)
    assert assistant.calls[-1][0] == []


def test_question_photo_type(client):
    heic = {"image": ("a.heic", b"x", "image/heic")}
    assert client.post("/v1/ask", data={"question": "?"}, files=heic).status_code == 415


def test_question_photo_size(settings, assistant):
    roomy = dataclasses.replace(settings, max_upload_bytes=10 * 1024 * 1024)
    headers = {"Authorization": f"Bearer {settings.api_token}"}
    client = TestClient(create_app(roomy, assistant), headers=headers)
    big = {"image": ("a.jpg", b"x" * (5 * 1024 * 1024 + 1), "image/jpeg")}
    assert client.post("/v1/ask", data={"question": "?"}, files=big).status_code == 413


def test_storage_works_without_an_ai_key(settings):
    app = create_app(dataclasses.replace(settings, ai_api_key=""))
    client = TestClient(app, headers={"Authorization": f"Bearer {settings.api_token}"})
    assert upload(client).status_code == 201
    assert client.post("/v1/ask", data={"question": "?"}).status_code == 503


def test_upload_stops_when_the_disk_is_nearly_full(settings, tmp_path):
    app = create_app(dataclasses.replace(settings, min_free_bytes=2**60))
    client = TestClient(app, headers={"Authorization": f"Bearer {settings.api_token}"})
    assert upload(client).status_code == 507
    assert stored_files(tmp_path) == []
    assert client.get("/v1/media").status_code == 200
