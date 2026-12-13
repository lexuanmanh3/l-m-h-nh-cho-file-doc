"""One-time local user OAuth consent; write the refresh token directly to Secret Manager."""
import argparse
import json

from google_auth_oauthlib.flow import InstalledAppFlow

from app.secrets import SecretVault
from app.workspace import SCOPES


def main():
    parser = argparse.ArgumentParser(description="Cấp quyền Google cho ứng dụng và lưu qua Secret Manager")
    parser.add_argument("--client-file", required=True, help="File OAuth Desktop client đã tải từ Google Cloud")
    parser.add_argument("--project", required=True)
    parser.add_argument("--secret", default="ai-image-google-oauth")
    args = parser.parse_args()
    flow = InstalledAppFlow.from_client_secrets_file(args.client_file, scopes=SCOPES)
    credentials = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    if not credentials.refresh_token:
        raise RuntimeError("Google chưa cấp refresh token; cần cấp quyền offline và consent lại")
    value = json.dumps({"client_id": credentials.client_id, "client_secret": credentials.client_secret,
                        "refresh_token": credentials.refresh_token})
    SecretVault(args.project).write(args.secret, value)
    print("Đã lưu Google OAuth vào Secret Manager. Không lưu token xuống ổ đĩa.")


if __name__ == "__main__":
    main()
