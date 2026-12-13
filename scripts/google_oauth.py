"""One-time user OAuth consent; local DPAPI by default, optional Secret Manager."""
import argparse
import json

from google_auth_oauthlib.flow import InstalledAppFlow

from app.config import Environment
from app.secrets import LocalVault, SecretVault
from pathlib import Path
from app.workspace import SCOPES


def main():
    parser = argparse.ArgumentParser(description="Cấp quyền Google; lưu mã hóa local hoặc Secret Manager")
    parser.add_argument("--client-file", required=True, help="File OAuth Desktop client đã tải từ Google Cloud")
    parser.add_argument("--project", help="Chỉ dùng khi lưu trên Cloud Secret Manager")
    parser.add_argument("--secret", default="ai-image-google-oauth")
    args = parser.parse_args()
    flow = InstalledAppFlow.from_client_secrets_file(args.client_file, scopes=SCOPES)
    credentials = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    if not credentials.refresh_token:
        raise RuntimeError("Google chưa cấp refresh token; cần cấp quyền offline và consent lại")
    value = json.dumps({"client_id": credentials.client_id, "client_secret": credentials.client_secret,
                        "refresh_token": credentials.refresh_token})
    vault = SecretVault(args.project) if args.project else LocalVault(Path(Environment().data_dir) / "secrets")
    vault.write(args.secret, value)
    print("Đã lưu Google OAuth mã hóa. Không in hoặc lưu token dạng văn bản thuần.")


if __name__ == "__main__":
    main()
