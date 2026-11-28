"""Content-Length validation and installation-token propagation."""

import json
import socket

import requests

import repovet.app_server as app_server
from tests.test_app_server import running_server, sign  # noqa: F401  (fixture re-export)


def _raw_post(base_url: str, content_length: str, body: bytes = b"") -> int:
    host, port = base_url.removeprefix("http://").split(":")
    with socket.create_connection((host, int(port)), timeout=5) as s:
        head = (
            f"POST /webhook HTTP/1.1\r\nHost: x\r\nContent-Length: {content_length}\r\n"
            "X-GitHub-Event: ping\r\nConnection: close\r\n\r\n"
        )
        s.sendall(head.encode() + body)
        return int(s.recv(4096).split(b" ", 2)[1])


def test_non_numeric_content_length_is_400(running_server):  # noqa: F811
    base_url, _ = running_server
    assert _raw_post(base_url, "abc") == 400


def test_negative_content_length_is_400(running_server):  # noqa: F811
    base_url, _ = running_server
    assert _raw_post(base_url, "-1") == 400


def test_oversized_content_length_is_413_without_reading_body(running_server):  # noqa: F811
    base_url, _ = running_server
    assert _raw_post(base_url, str(1024 * 1024 * 1024)) == 413


def test_pull_request_scan_uses_the_installation_token(running_server, monkeypatch):  # noqa: F811
    base_url, _ = running_server
    seen = {}

    monkeypatch.setattr(app_server, "create_app_jwt", lambda *_: "jwt")
    monkeypatch.setattr(app_server, "get_installation_token", lambda *_: "inst-token-1")

    def fake_build_run_scan(cache, token):
        seen["token"] = token
        return lambda raw_target: "scan result"

    monkeypatch.setattr(app_server, "build_run_scan", fake_build_run_scan)
    posted = {}
    monkeypatch.setattr(
        "repovet.app_webhook.post_issue_comment",
        lambda client, repo, number, text: posted.update(repo=repo, number=number),
    )

    body = json.dumps(
        {
            "action": "opened",
            "installation": {"id": 7},
            "repository": {"full_name": "acme/lib"},
            "pull_request": {"number": 3},
        }
    ).encode()
    response = requests.post(
        f"{base_url}/webhook",
        data=body,
        headers={"X-Hub-Signature-256": sign(body), "X-GitHub-Event": "pull_request"},
        timeout=5,
    )
    assert response.json()["action"] == "commented"
    assert seen["token"] == "inst-token-1"
    assert posted == {"repo": "acme/lib", "number": 3}
