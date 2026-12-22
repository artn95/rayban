"""Runs the real SDK against a local stand-in for the AI service."""

import asyncio
import dataclasses
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from glasses_server.assistant import AssistantError, ChatAssistant


def reply(content):
    message = {"role": "assistant", "content": content}
    choice = {"index": 0, "message": message, "finish_reason": "stop"}
    return {"id": "1", "object": "chat.completion", "created": 1, "model": "m", "choices": [choice]}


@pytest.fixture
def ask(settings):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, {k.lower(): v for k, v in self.headers.items()}, body))
            payload = json.dumps(self.server.reply).encode()
            self.send_response(self.server.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/v1"

    def run(body, *args, status=200):
        server.reply, server.status = body, status
        assistant = ChatAssistant(dataclasses.replace(settings, ai_base_url=url))
        return asyncio.run(assistant.answer(*args)), requests[-1]

    yield run
    server.shutdown()
    server.server_close()


def test_sends_history_and_photo(ask):
    history = [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}]
    answer, (path, headers, body) = ask(
        reply(" Это кот. "), history, "Кто это?", ("image/jpeg", b"img")
    )
    assert answer == "Это кот."
    assert path == "/v1/chat/completions"
    assert headers["authorization"] == "Bearer key"
    assert headers["openai-project"] == "folder"
    assert headers["x-data-logging-enabled"] == "false"
    assert body["model"] == "model"
    assert body["messages"][0]["role"] == "system"
    assert body["messages"][1:3] == history
    assert body["messages"][3]["content"] == [
        {"type": "text", "text": "Кто это?"},
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,aW1n"}},
    ]


@pytest.mark.parametrize(
    ("body", "status"),
    [(reply(None), 200), (reply(""), 200), (reply("x") | {"choices": []}, 200), ({}, 401)],
)
def test_no_usable_answer_is_an_error(ask, body, status):
    with pytest.raises(AssistantError):
        ask(body, [], "?", status=status)
