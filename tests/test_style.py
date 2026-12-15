import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import style
from app.config import Environment
from app.main import create_app


def picture(color, size=(1200, 675)):
    out = io.BytesIO()
    exif = Image.Exif()
    exif[0x0131] = "Some editor"
    Image.new("RGB", size, color).save(out, format="JPEG", exif=exif.tobytes())
    return out.getvalue()


def test_add_list_clear_and_palette(tmp_path):
    style.add_image(tmp_path, picture("navy"))
    style.add_image(tmp_path, picture((180, 220, 250), (3000, 2000)))
    paths = style.list_images(tmp_path)
    assert [p.name for p in paths] == ["style-1.png", "style-2.png"]
    with Image.open(paths[1]) as image:
        assert max(image.size) == 1600 and "exif" not in image.info
    colors = style.palette(paths)
    assert len(colors) == 2 and colors[0].startswith(("#000", "#010")) and colors[0].endswith(("80", "7f", "81"))
    request = style.style_request(paths, "nhãn bo tròn")
    assert "2 ảnh mẫu" in request and colors[0] in request and "nhãn bo tròn" in request
    style.add_image(tmp_path, picture("red"))
    with pytest.raises(ValueError):
        style.add_image(tmp_path, picture("green"))
    with pytest.raises(ValueError):
        style.clear(tmp_path) or style.add_image(tmp_path, b"not an image")
    assert style.list_images(tmp_path) == []
    assert style.style_request([], "") == ""


def test_style_api(system, tmp_path):
    env = Environment(data_dir=str(tmp_path))
    with TestClient(create_app(env, system.engine)) as client:
        headers = {"X-App-Request": "1", "Content-Type": "application/octet-stream"}
        assert client.post("/api/style", content=picture("navy"), headers=headers).json()["saved"] == "style-1.png"
        listing = client.get("/api/style").json()
        assert listing["images"] == ["style-1.png"] and listing["palette"]
        import os
        big = io.BytesIO()
        Image.frombytes("RGB", (1200, 675), os.urandom(1200 * 675 * 3)).save(big, format="PNG")
        assert len(big.getvalue()) > 400000
        assert client.post("/api/style", content=big.getvalue(), headers=headers).status_code == 200
        assert client.get("/api/style/style-1.png").headers["content-type"] == "image/png"
        assert client.get("/api/style/../secrets").status_code == 404
        assert client.post("/api/style", content=b"junk", headers=headers).status_code == 400
        assert client.delete("/api/style", headers={"X-App-Request": "1"}).json()["cleared"]
        assert client.get("/api/style").json()["images"] == []


def test_describe_locally_and_reply_text(tmp_path):
    from app.browser_ai import reply_text
    style.add_image(tmp_path, picture((240, 245, 255)))
    text = style.describe_locally(style.list_images(tmp_path))
    assert text.startswith("Nền sáng, khung ngang") and "#" in text
    before = "Lịch sử cũ\nMessage\nCall"
    after = "Lịch sử cũ\nYêu cầu (Mã yêu cầu: REQ-1)\nNền xanh nhạt, chữ navy.\nMessage\nCall"
    assert reply_text(before, after, "REQ-1") == "Nền xanh nhạt, chữ navy."


def test_style_describe_falls_back_locally_and_saves(system, tmp_path):
    env = Environment(data_dir=str(tmp_path))
    with TestClient(create_app(env, system.engine)) as client:
        headers = {"X-App-Request": "1"}
        assert client.post("/api/style/describe", headers=headers).status_code == 400
        client.post("/api/style", content=picture("navy"), headers={**headers,
                    "Content-Type": "application/octet-stream"})
        data = client.post("/api/style/describe", headers=headers).json()
        assert data["source"] == "local" and data["description"].startswith("Nền tối")
        assert system.engine.settings().style_description == data["description"]
