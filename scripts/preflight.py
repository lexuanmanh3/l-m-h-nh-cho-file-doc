"""Read-only application integration checks; never print credentials."""
import json
import sys

import google.auth
from google.auth.exceptions import DefaultCredentialsError

from app.config import Environment
from app.main import services


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    report = {"api_image_tested": False, "cloud_deployed": False, "checks": []}
    try:
        _, project = google.auth.default()
        report["checks"].append({"service": "Google ADC", "ok": True, "project": project})
    except DefaultCredentialsError:
        report["checks"].append({"service": "Google ADC", "ok": False, "reason": "Chưa đăng nhập ADC"})
    engine = services(Environment())
    for name in ["google", "openai", "canva"]:
        try:
            engine.vault.read(getattr(engine.settings(), name + "_secret"))
            report["checks"].append({"service": name, "secret_accessible": True})
        except Exception as exc:
            report["checks"].append({"service": name, "secret_accessible": False, "error_type": type(exc).__name__})
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
