"""The container-credentials service's handler (tap#1499): token check, ECS response shape, no
credential or token in the logs, refresh before expiry. STS is stubbed; nothing reaches AWS."""

import json
import logging
import sys
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from creds_endpoint import CredentialCache, make_handler, serve  # noqa: E402

TOKEN = b"f" * 64
PATH = "/tap/creds"
SECRET = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
SESSION = "IQoJb3JpZ2luX2VjEXAMPLESESSIONTOKEN"


class FakeSts:
    def __init__(self, now):
        self.calls = 0
        self.now = now

    def __call__(self):
        self.calls += 1
        return {
            "AccessKeyId": f"ASIAEXAMPLE{self.calls:05d}",
            "SecretAccessKey": SECRET,
            "SessionToken": SESSION,
            "Expiration": self.now() + timedelta(hours=1),
        }


@pytest.fixture
def clock():
    state = {"t": datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)}
    return state


@pytest.fixture
def endpoint(clock):
    sts = FakeSts(lambda: clock["t"])
    cache = CredentialCache(sts, timedelta(minutes=5), now=lambda: clock["t"])
    server = serve("127.0.0.1", 0, make_handler(PATH, TOKEN, cache))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}", sts
    server.shutdown()


def _get(base, path=PATH, token=TOKEN):
    req = urllib.request.Request(base + path)
    if token is not None:
        req.add_header("Authorization", token.decode())
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


def test_the_right_token_gets_the_ecs_shape(endpoint):
    base, _ = endpoint
    status, body = _get(base)
    assert status == 200
    assert set(body) == {"AccessKeyId", "SecretAccessKey", "Token", "Expiration"}
    assert body["Token"] == SESSION and body["Expiration"] == "2026-12-04T13:00:00Z"


@pytest.mark.parametrize("token", [None, b"", b"f" * 63, b"g" * 64])
def test_a_missing_or_wrong_token_is_refused(endpoint, token):
    base, sts = endpoint
    status, body = _get(base, token=token)
    assert status == 401 and "AccessKeyId" not in body
    assert sts.calls == 0


def test_another_path_is_not_found(endpoint):
    base, _ = endpoint
    assert _get(base, path="/latest/meta-data/")[0] == 404


def test_credentials_are_cached_and_refreshed_before_expiry(endpoint, clock):
    base, sts = endpoint
    first = _get(base)[1]["AccessKeyId"]
    clock["t"] += timedelta(minutes=50)  # 10 minutes left: still cached
    assert _get(base)[1]["AccessKeyId"] == first and sts.calls == 1
    clock["t"] += timedelta(minutes=6)  # 4 minutes left: inside the refresh margin
    assert _get(base)[1]["AccessKeyId"] != first and sts.calls == 2


def test_nothing_secret_reaches_the_log(endpoint, caplog):
    base, _ = endpoint
    with caplog.at_level(logging.DEBUG):
        _get(base)
        _get(base, token=b"g" * 64)
    text = caplog.text
    assert text  # the request lines are logged
    for value in (SECRET, SESSION, TOKEN.decode(), "ASIAEXAMPLE"):
        assert value not in text


def test_an_sts_failure_is_logged_by_code_only(clock, caplog):
    class Denied(Exception):
        response = {"Error": {"Code": "AccessDenied", "Message": "secret-bearing text " + SECRET}}

    def assume():
        raise Denied("secret-bearing text " + SECRET)

    cache = CredentialCache(assume, timedelta(minutes=5), now=lambda: clock["t"])
    server = serve("127.0.0.1", 0, make_handler(PATH, TOKEN, cache))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with caplog.at_level(logging.DEBUG):
            status, _ = _get(f"http://127.0.0.1:{server.server_address[1]}")
    finally:
        server.shutdown()
    assert status == 502
    assert "AccessDenied" in caplog.text and SECRET not in caplog.text


def test_no_region_refuses_to_start(tmp_path, monkeypatch, caplog):
    import creds_endpoint

    class NoRegion:
        def get_config_variable(self, name):
            return None

        def create_client(self, *a, **k):
            raise AssertionError("no client may be created without a region")

    monkeypatch.setattr(creds_endpoint, "botocore_session", lambda: NoRegion())
    token = tmp_path / "token"
    token.write_text("f" * 64)
    argv = ["--bind", "127.0.0.1", "--port", "0", "--path", PATH, "--token-file", str(token),
            "--role-arn", "arn:aws-us-gov:iam::000000000000:role/x", "--session-name", "t",
            "--refresh-before-seconds", "300"]
    with caplog.at_level(logging.ERROR):
        assert creds_endpoint.main(argv) == 2
    assert "no AWS region" in caplog.text


def test_the_ruled_margin_reassumes_at_1800_seconds_left_and_not_before(clock):
    sts = FakeSts(lambda: clock["t"])  # one-hour credentials
    cache = CredentialCache(sts, timedelta(seconds=1800), now=lambda: clock["t"])
    first = cache.get()["AccessKeyId"]
    clock["t"] += timedelta(seconds=1799)  # 1801 s left: cached
    assert cache.get()["AccessKeyId"] == first and sts.calls == 1
    clock["t"] += timedelta(seconds=1)  # exactly 1800 s left: re-assumed
    assert cache.get()["AccessKeyId"] != first and sts.calls == 2
