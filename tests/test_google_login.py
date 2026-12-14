import base64
import hashlib
import json
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from app.config import Environment
from app.google_login import COOKIE, LOGIN_SCOPES, GoogleLogin, LoginError
from app.main import create_app
from app.workspace import SCOPES

BASE = "http://127.0.0.1:8788/"
CLIENT = {"installed": {"client_id": "506206845420-unit-test.apps.googleusercontent.com",
                        "client_secret": "non-sensitive-unit-test-client"}}


def configured(system):
    login = GoogleLogin(system.engine)
    login.configure(json.dumps(CLIENT))
    return login


def attach_fake_provider(login, token_update=None, claim_update=None):
    calls = []
    nonce = {}

    def factory(config, **kwargs):
        class Flow:
            def authorization_url(self, **params):
                nonce["value"] = params["nonce"]
                return "https://accounts.google.com/o/oauth2/v2/auth?state=unit-state", "unit-state"

            def fetch_token(self, **params):
                calls.append(params)
                return {"refresh_token": "not-a-real-refresh-token", "id_token": "unit-id-token",
                        "scope": " ".join(LOGIN_SCOPES)} | (token_update or {})
        assert kwargs["autogenerate_code_verifier"] is True
        assert kwargs["redirect_uri"] == BASE
        return Flow()

    def verify(token, audience):
        assert token == "unit-id-token"
        assert audience == CLIENT["installed"]["client_id"]
        return {"sub": "unit-subject", "email": "reviewer@example.com", "email_verified": True,
                "name": "Người kiểm thử", "nonce": nonce["value"]} | (claim_update or {})

    login.flow_factory, login.verify = factory, verify
    return calls


def test_real_authorization_url_uses_s256_pkce_state_nonce_and_loopback(system):
    login = configured(system)
    url, cookie = login.start(BASE)
    parsed = urlsplit(url)
    query = parse_qs(parsed.query)
    assert parsed.scheme == "https" and parsed.hostname == "accounts.google.com"
    assert query["redirect_uri"] == [BASE]
    assert query["access_type"] == ["offline"]
    assert query["code_challenge_method"] == ["S256"]
    verifier = login.pending["flow"].code_verifier
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert query["code_challenge"] == [challenge]
    assert query["state"] == [login.pending["state"]] and query["nonce"] == [login.pending["nonce"]]
    assert len(cookie) >= 40 and set(SCOPES).issubset(query["scope"][0].split())


def test_login_stores_verified_identity_once_and_keeps_tokens_private(system):
    login = configured(system)
    calls = attach_fake_provider(login)
    _, cookie = login.start(BASE)
    assert login.complete({"state": "unit-state", "code": "unit-code"}, cookie, BASE)["email"] == "reviewer@example.com"
    assert len(calls) == 1
    assert "not-a-real-refresh-token" not in json.dumps(login.status())
    assert login.status()["account"]["email"] == "reviewer@example.com"
    with pytest.raises(LoginError):
        login.complete({"state": "unit-state", "code": "unit-code"}, cookie, BASE)
    assert len(calls) == 1


@pytest.mark.parametrize("case", ["wrong_state", "wrong_cookie", "wrong_origin", "expired", "cancelled"])
def test_login_rejects_invalid_sessions_before_token_exchange(system, case):
    login = configured(system)
    calls = attach_fake_provider(login)
    _, cookie = login.start(BASE)
    params, origin = {"state": "unit-state", "code": "unit-code"}, BASE
    if case == "wrong_state":
        params["state"] = "forged"
    elif case == "wrong_cookie":
        cookie = "forged"
    elif case == "wrong_origin":
        origin = "http://127.0.0.1:9999/"
    elif case == "expired":
        login.pending["expires"] = 0
    else:
        params["error"] = "access_denied"
    with pytest.raises(LoginError):
        login.complete(params, cookie, origin)
    assert not calls and not login.status()["connected"]


@pytest.mark.parametrize("token_update,claim_update", [
    ({"refresh_token": None}, {}), ({"scope": "openid"}, {}),
    ({}, {"nonce": "wrong"}), ({}, {"email_verified": False}), ({}, {"sub": ""})])
def test_login_requires_offline_scopes_and_verified_matching_identity(system, token_update, claim_update):
    login = configured(system)
    attach_fake_provider(login, token_update, claim_update)
    _, cookie = login.start(BASE)
    with pytest.raises(LoginError):
        login.complete({"state": "unit-state", "code": "unit-code"}, cookie, BASE)
    assert not login.status()["connected"]


def test_client_upload_rejects_web_service_account_and_untrusted_endpoints(system):
    login = configured(system)
    for value in [{"web": CLIENT["installed"]}, {"type": "service_account"},
                  {"installed": CLIENT["installed"] | {"token_uri": "https://evil.example/token"}}]:
        with pytest.raises(LoginError):
            login.configure(json.dumps(value))
    with pytest.raises(LoginError):
        login.start("http://evil.example/")


def test_callback_cookie_csrf_routes_redaction_and_disconnect(system):
    with TestClient(create_app(Environment(), system.engine), base_url=BASE) as client:
        login = client.app.state.google_login
        calls = attach_fake_provider(login)
        headers = {"X-App-Request": "1"}
        assert client.post("/api/google/login").status_code == 403
        assert client.post("/api/google/client", json={"value": json.dumps(CLIENT)}).status_code == 403
        assert client.post("/api/google/client", headers=headers, json={"value": json.dumps(CLIENT)}).status_code == 200
        response = client.post("/api/google/login", headers=headers)
        assert response.status_code == 200
        assert "HttpOnly" in response.headers["set-cookie"] and "SameSite=lax" in response.headers["set-cookie"]
        assert client.cookies.get(COOKIE)
        response = client.get("/?state=unit-state&code=unit-code", follow_redirects=False)
        assert response.status_code == 303 and response.headers["location"] == "/#google=connected"
        assert "unit-code" not in response.text
        state = client.get("/api/state").json()
        assert state["reviewer"] == "reviewer@example.com"
        assert "not-a-real-refresh-token" not in json.dumps(state)
        assert "non-sensitive-unit-test-client" not in json.dumps(state)
        assert client.post("/api/google/disconnect", headers=headers).status_code == 200
        assert not login.status()["connected"]
        assert not system.engine.settings().auto_scan_enabled
        assert len(calls) == 1
        assert not system.workspace.marks


def test_callback_failure_never_echoes_provider_secrets_or_exception_details(system):
    login = configured(system)
    attach_fake_provider(login)
    _, cookie = login.start(BASE)

    def broken(**kwargs):
        raise RuntimeError("provider-private-token-must-not-leak")
    login.pending["flow"].fetch_token = broken
    with pytest.raises(LoginError) as exc:
        login.complete({"state": "unit-state", "code": "unit-code"}, cookie, BASE)
    assert "provider-private" not in str(exc.value) + json.dumps(login.status())


def test_disconnecting_during_token_exchange_cannot_reconnect_a_stale_callback(system):
    login = configured(system)
    attach_fake_provider(login)
    _, cookie = login.start(BASE)
    original = login.pending["flow"].fetch_token

    def delayed(**kwargs):
        token = original(**kwargs)
        login.disconnect()
        return token
    login.pending["flow"].fetch_token = delayed
    with pytest.raises(LoginError, match="Cấu hình đã thay đổi"):
        login.complete({"state": "unit-state", "code": "unit-code"}, cookie, BASE)
    assert not login.status()["connected"]


def test_callback_redacts_codes_before_access_logging(system):
    app = create_app(Environment(), system.engine)
    observed_queries = []

    async def observer(scope, receive, send):
        await app(scope, receive, send)
        if scope.get("path") == "/":
            observed_queries.append(scope.get("query_string"))

    with TestClient(observer, base_url=BASE) as client:
        login = app.state.google_login
        login.configure(json.dumps(CLIENT))
        attach_fake_provider(login)
        client.post("/api/google/login", headers={"X-App-Request": "1"})
        response = client.get("/?state=unit-state&code=private-code", follow_redirects=False)
        assert response.status_code == 303
        assert observed_queries == [b""]


def test_validation_does_not_return_secret_inputs_and_production_disables_local_login(system):
    with TestClient(create_app(Environment(), system.engine), base_url=BASE) as client:
        response = client.post("/api/google/client", headers={"X-App-Request": "1"},
                               json={"value": {"secret": "must-not-echo"}})
        assert response.status_code == 422 and "must-not-echo" not in response.text
    env = Environment(app_env="production", service_role="worker")
    with TestClient(create_app(env, system.engine)) as client:
        assert client.post("/api/google/login").status_code == 404
