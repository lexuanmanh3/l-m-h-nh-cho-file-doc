import json
import re
import os
import time
import uuid
from pathlib import Path


def windows_crypt(data, decrypt=False):
    """DPAPI CurrentUser; never persist plaintext or use machine-wide protection."""
    if os.name != "nt":
        raise ValueError("Kho khóa local cần Windows DPAPI; bản Cloud dùng Secret Manager")
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]

    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    output = Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                   ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if not fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(output)):
        raise ValueError("Không mã hóa/giải mã được khóa bằng tài khoản Windows hiện tại")
    try:
        return ctypes.string_at(output.data, output.size)
    finally:
        kernel.LocalFree(output.data)


class LocalVault:
    def __init__(self, root):
        self.root = Path(root).resolve()

    def folder(self, name):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", name):
            raise ValueError("Tên secret không hợp lệ")
        folder = (self.root / name).resolve()
        if not folder.is_relative_to(self.root):
            raise ValueError("Đường dẫn kho khóa không hợp lệ")
        return folder

    def read(self, name):
        versions = sorted(self.folder(name).glob("*.dpapi"))
        if not versions:
            raise ValueError("Chưa lưu tài khoản/khóa cho " + name)
        return windows_crypt(versions[-1].read_bytes(), decrypt=True).decode("utf-8")

    def write(self, name, value):
        if not value or len(value.encode()) > 60000:
            raise ValueError("Secret rỗng hoặc quá dài")
        encrypted = windows_crypt(value.encode())
        folder = self.folder(name)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{time.time_ns():020d}-{uuid.uuid4().hex}.dpapi"
        # Publish only a completely written encrypted version.
        pending = path.with_suffix(".pending")
        with pending.open("xb") as output:
            output.write(encrypted)
            output.flush()
            os.fsync(output.fileno())
        pending.rename(path)


class SecretVault:
    def __init__(self, project):
        self.project = project

    def client(self):
        from google.cloud import secretmanager
        if not self.project:
            raise ValueError("Cần GOOGLE_CLOUD_PROJECT và đăng nhập Google Cloud để dùng Secret Manager")
        return secretmanager.SecretManagerServiceClient()

    def path(self, name):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", name):
            raise ValueError("Tên secret không hợp lệ")
        return f"projects/{self.project}/secrets/{name}"

    def read(self, name):
        result = self.client().access_secret_version(request={"name": self.path(name) + "/versions/latest"})
        return result.payload.data.decode("utf-8")

    def write(self, name, value):
        from google.api_core.exceptions import NotFound
        if not value or len(value.encode()) > 60000:
            raise ValueError("Secret rỗng hoặc quá dài")
        client, path = self.client(), self.path(name)
        try:
            client.get_secret(request={"name": path})
        except NotFound:
            raise ValueError("Secret chưa được tạo. Chạy bước bootstrap Secret Manager trong README") from None
        client.add_secret_version(request={"parent": path, "payload": {"data": value.encode()}})


def validate_secret_input(kind, value):
    if kind == "google":
        data = json.loads(value)
        if not all(data.get(k) for k in ["client_id", "client_secret", "refresh_token"]):
            raise ValueError("Google OAuth JSON cần client_id, client_secret, refresh_token")
        return json.dumps({k: data[k] for k in ["client_id", "client_secret", "refresh_token"]})
    if kind == "canva":
        data = json.loads(value)
        if not data.get("access_token"):
            raise ValueError("Canva JSON cần access_token; thêm client_id, client_secret, refresh_token để làm mới")
        return json.dumps({k: v for k, v in data.items() if k in {
            "access_token", "refresh_token", "client_id", "client_secret", "expires_at"}})
    if kind == "openai" and len(value.strip()) >= 20:
        return value.strip()
    raise ValueError("Secret không hợp lệ")
