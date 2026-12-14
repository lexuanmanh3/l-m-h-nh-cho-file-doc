"""Local Google OAuth with PKCE, browser-bound state and verified OpenID identity."""
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from urllib.parse import urlsplit

from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2 import id_token
from google_auth_oauthlib.flow import InstalledAppFlow

from app.workspace import SCOPES

LOGIN_SCOPES = SCOPES + ["openid", "https://www.googleapis.com/auth/userinfo.email",
                         "https://www.googleapis.com/auth/userinfo.profile"]
COOKIE = "snapsave_google_login"
LIFETIME = 600


class LoginError(ValueError):
    pass


def client_config(value):
    try:
        raw = json.loads(value)
        data = raw.get("installed", {})
        client_id, client_secret = data.get("client_id", ""), data.get("client_secret", "")
        if not isinstance(client_id, str) or not re.fullmatch(
                r"[A-Za-z0-9_-]{10,200}\.apps\.googleusercontent\.com", client_id):
            raise ValueError
        if not isinstance(client_secret, str) or not 5 <= len(client_secret) <= 500:
            raise ValueError
        # Do not trust endpoints or redirect URIs supplied by an uploaded JSON file.
        if data.get("auth_uri", "https://accounts.google.com/o/oauth2/auth") not in {
                "https://accounts.google.com/o/oauth2/auth", "https://accounts.google.com/o/oauth2/v2/auth"}:
            raise ValueError
        if data.get("token_uri", "https://oauth2.googleapis.com/token") not in {
                "https://oauth2.googleapis.com/token", "https://accounts.google.com/o/oauth2/token"}:
            raise ValueError
        return {"installed": {"client_id": client_id, "client_secret": client_secret,
                              "auth_uri": "https://accounts.google.com/o/oauth2/v2/auth",
                              "token_uri": "https://oauth2.googleapis.com/token"}}
    except (ValueError, AttributeError, TypeError):
        raise LoginError("Chọn file JSON OAuth client loại Desktop app tải từ Google; không dùng file service account") from None


def verify_identity(token, client_id):
    def transport(*args, **kwargs):
        kwargs["timeout"] = 15
        return GoogleRequest()(*args, **kwargs)
    return id_token.verify_oauth2_token(token, transport, audience=client_id)


class GoogleLogin:
    def __init__(self, engine, flow_factory=None, verify=None, clock=None):
        self.engine = engine
        self.flow_factory = flow_factory or InstalledAppFlow.from_client_config
        self.verify = verify or verify_identity
        self.clock = clock or time.time
        self.lock = threading.Lock()
        self.pending = None
        self.epoch = 0
        self.last_error = ""

    def configure(self, value):
        config = client_config(value)
        with self.lock:
            self.engine.vault.write(self.engine.settings().google_client_secret, json.dumps(config))
            self.pending = None
            self.epoch += 1
            self.last_error = ""

    def status(self):
        settings = self.engine.settings()
        configured, record = False, {}
        try:
            client_config(self.engine.vault.read(settings.google_client_secret))
            configured = True
        except Exception:
            pass
        try:
            record = json.loads(self.engine.vault.read(settings.google_secret))
        except Exception:
            pass
        connected = isinstance(record, dict) and all(record.get(k) for k in (
            "client_id", "client_secret", "refresh_token"))
        account = record.get("account", {}) if connected else {}
        if not isinstance(account, dict):
            account = {}
        # Whitelist profile fields; never serialize a token or client secret.
        return {"enabled": True, "client_configured": configured, "connected": bool(connected),
                "account": {key: account[key] for key in ("email", "name") if key in account},
                "error": self.last_error}

    def start(self, base_url):
        parsed = urlsplit(base_url)
        if (parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or
                not parsed.port or parsed.path != "/" or parsed.query or parsed.fragment):
            raise LoginError("Mở dashboard bằng địa chỉ http://127.0.0.1 và cổng của ứng dụng để đăng nhập")
        settings = self.engine.settings()
        try:
            config = client_config(self.engine.vault.read(settings.google_client_secret))
        except Exception:
            raise LoginError("Cần thiết lập OAuth Desktop client một lần trước khi đăng nhập Google") from None
        with self.lock:
            self.epoch += 1
            flow = self.flow_factory(config, scopes=LOGIN_SCOPES, redirect_uri=base_url,
                                     autogenerate_code_verifier=True)
            nonce, cookie = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            url, state = flow.authorization_url(access_type="offline", prompt="consent select_account", nonce=nonce)
            if urlsplit(url).hostname != "accounts.google.com" or urlsplit(url).scheme != "https":
                raise LoginError("Địa chỉ đăng nhập Google không hợp lệ")
            self.pending = {"flow": flow, "state": state, "cookie_hash": hashlib.sha256(cookie.encode()).digest(),
                            "nonce": nonce, "expires": self.clock() + LIFETIME, "base_url": base_url,
                            "secret_name": settings.google_secret, "epoch": self.epoch,
                            "client_id": config["installed"]["client_id"],
                            "client_secret": config["installed"]["client_secret"]}
            self.last_error = ""
        return url, cookie

    def complete(self, parameters, cookie, base_url):
        with self.lock:
            pending = self.pending
            if (not pending or not cookie or
                    not hmac.compare_digest(str(parameters.get("state", "")).encode(), pending["state"].encode()) or
                    not hmac.compare_digest(hashlib.sha256(cookie.encode()).digest(), pending["cookie_hash"]) or
                    base_url != pending["base_url"]):
                raise LoginError("Phiên đăng nhập không khớp trình duyệt; hãy bấm Đăng nhập Google lại")
            self.pending = None  # Consume before network I/O: no replay or duplicate token exchange.
        try:
            if self.clock() >= pending["expires"]:
                raise LoginError("Phiên đăng nhập đã hết 10 phút; hãy đăng nhập lại")
            if parameters.get("error"):
                raise LoginError("Bạn đã hủy hoặc chưa cấp quyền Google; có thể bấm Đăng nhập Google để thử lại")
            code = parameters.get("code", "")
            if not code or len(code) > 4096:
                raise LoginError("Google chưa trả mã đăng nhập hợp lệ")
            flow = pending["flow"]
            token = flow.fetch_token(code=code, timeout=30)
            claims = self.verify(token.get("id_token", ""), pending["client_id"])
            if (claims.get("email_verified") is not True or not claims.get("sub") or
                    not isinstance(claims.get("email"), str) or "@" not in claims["email"] or
                    not hmac.compare_digest(str(claims.get("nonce", "")), pending["nonce"])):
                raise LoginError("Không xác minh được tài khoản Google; hãy đăng nhập lại")
            granted = token.get("scope", LOGIN_SCOPES)
            granted = set(granted.split() if isinstance(granted, str) else granted)
            if not set(SCOPES).issubset(granted):
                raise LoginError("Chưa cấp đủ quyền Sheets, Docs và Drive; hãy đăng nhập lại và chọn đủ quyền")
            refresh_token = token.get("refresh_token")
            if not refresh_token:
                raise LoginError("Google chưa cấp quyền kết nối lâu dài; hãy đăng nhập và chấp thuận lại")
            record = {"client_id": pending["client_id"], "client_secret": pending["client_secret"],
                      "refresh_token": refresh_token, "granted_scopes": sorted(granted),
                      "account": {"email": claims["email"][:320], "name": str(claims.get("name", ""))[:200]}}
            with self.lock:
                if self.epoch != pending["epoch"] or self.engine.settings().google_secret != pending["secret_name"]:
                    raise LoginError("Cấu hình đã thay đổi trong lúc đăng nhập; vui lòng thử lại")
                self.engine.vault.write(pending["secret_name"], json.dumps(record))
                self.last_error = ""
            return record["account"]
        except Exception as exc:
            message = str(exc) if isinstance(exc, LoginError) else "Đăng nhập Google chưa thành công; kiểm tra client, mạng và thử lại"
            with self.lock:
                self.last_error = message
            raise LoginError(message) from None

    def disconnect(self):
        with self.lock:
            self.pending = None
            self.epoch += 1
            self.engine.configure(self.engine.settings().model_copy(update={"auto_scan_enabled": False}))
            self.engine.vault.write(self.engine.settings().google_secret, json.dumps({"disconnected": True}))
            self.last_error = ""
