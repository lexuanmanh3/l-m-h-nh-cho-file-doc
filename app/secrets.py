import json
import re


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
