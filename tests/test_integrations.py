import base64
import io
import json

import httpx
import pytest
from PIL import Image
from types import SimpleNamespace

from app.config import Settings
from app.media import LocalArtifacts, digest, validate, webp
from app.providers import Ambiguous, OpenAIProvider, SafeRetry
from app.workspace import Workspace, cell_url, document_text, resource_id
from conftest import FakeVault, png


def test_smart_chip_and_hyperlink_formula():
    url = "https://docs.google.com/document/d/doc-id/edit"
    assert cell_url({"formattedValue": "Tên bài", "chipRuns": [
        {"chip": {"richLinkProperties": {"uri": url}}}]}) == url
    assert cell_url({"userEnteredValue": {"formulaValue": '=HYPERLINK("' + url + '","Tên")'}}) == url
    assert resource_id(url, "doc") == "doc-id"
    with pytest.raises(ValueError):
        resource_id("https://docs.google.com.evil.example/document/d/id", "doc")
    with pytest.raises(ValueError):
        cell_url({"hyperlink": url, "chipRuns": [{"chip": {"richLinkProperties": {"uri": url + "2"}}}]})


def test_docs_nested_tabs_and_tables():
    def paragraph(text):
        return {"paragraph": {"elements": [{"textRun": {"content": text}}]}}
    document = {"title": "Bài", "tabs": [{"documentTab": {"body": {"content": [paragraph("Đầu bài")]}},
                 "childTabs": [{"documentTab": {"body": {"content": [{"table": {"tableRows": [
                     {"tableCells": [{"content": [paragraph("Trong bảng")]}]}]}}]}}}]}]}
    assert document_text(document)["text"] == "Đầu bài\nTrong bảng"


def test_bad_link_cell_is_recorded_per_row_without_blocking_next_article():
    headers = ["Keywords", "Link Doc", "Hình", "Check Content", "Check hình", "SL Ảnh"]
    doc = "https://docs.google.com/document/d/doc-id/edit"
    folder = "https://drive.google.com/drive/folders/folder-id"
    bad_doc = {"hyperlink": doc, "chipRuns": [{"chip": {"richLinkProperties": {"uri": doc + "2"}}}]}
    approved = {"userEnteredValue": {"boolValue": True}}
    metadata = {"sheets": [{"properties": {"title": "key blog", "sheetId": 1,
                                            "gridProperties": {"rowCount": 3, "columnCount": 6}}}]}
    grid = {"sheets": [{"data": [{"rowData": [
        {"values": [{"formattedValue": h} for h in headers]},
        {"values": [{"formattedValue": "Bài lỗi"}, bad_doc, {"hyperlink": folder}, approved]},
        {"values": [{"formattedValue": "Bài đúng"}, {"hyperlink": doc}, {"hyperlink": folder}, approved]}
    ]}]}]}

    class API:
        def spreadsheets(self):
            return self

        def get(self, **kwargs):
            payload = grid if "ranges" in kwargs else metadata
            return SimpleNamespace(execute=lambda **kwargs: payload)
    workspace = Workspace(Settings(), FakeVault())
    workspace.api = lambda *args: API()
    _, _, rows = workspace.sheet()
    assert rows[0]["error"]
    assert rows[1]["doc_id"] == "doc-id"
    assert rows[1]["error"] is None


def test_webp_full_image_and_no_overwrite(tmp_path):
    data = webp(png())
    checks = validate(data)
    assert (checks["width"], checks["height"]) == (1200, 675)
    with Image.open(io.BytesIO(data)) as image:
        assert image.format == "WEBP"
    store = LocalArtifacts(tmp_path)
    store.write("old.webp", data, "image/webp")
    store.write("old.webp", data, "image/webp")
    with pytest.raises(ValueError, match="ghi đè"):
        store.write("old.webp", b"different", "image/webp")
    with pytest.raises(ValueError):
        store.write("../outside", data, "image/webp")


@pytest.mark.parametrize("case", ["visible", "missing", "absent", "wrong", "trashed", "mime", "checksum"])
def test_drive_verification_requires_folder_membership_and_actual_bytes(case):
    data = webp(png())
    meta = {"id": "image-id", "mimeType": "image/webp", "trashed": False, "size": str(len(data))}
    if case != "missing" and case != "absent":
        meta["parents"] = ["other-folder" if case == "wrong" else "folder-id"]
    if case == "trashed":
        meta["trashed"] = True
    if case == "mime":
        meta["mimeType"] = "image/png"
    calls = []

    class API:
        def files(self):
            return self

        def get(self, **kwargs):
            assert kwargs["fileId"] == "image-id"
            return SimpleNamespace(execute=lambda **kwargs: meta)

        def list(self, **kwargs):
            calls.append("list")
            assert kwargs["q"] == "'folder-id' in parents and trashed=false"
            if not kwargs["pageToken"]:
                page = {"files": [{"id": "unrelated"}], "nextPageToken": "page-2"}
            else:
                page = {"files": [] if case == "absent" else [{"id": "image-id"}]}
            return SimpleNamespace(execute=lambda **kwargs: page)

        def get_media(self, **kwargs):
            calls.append("download")
            assert kwargs["fileId"] == "image-id"
            return SimpleNamespace(execute=lambda **kwargs: data)

    workspace = Workspace(Settings(), FakeVault())
    workspace.api = lambda *args: API()
    if case in {"visible", "missing"}:
        assert workspace.verify("image-id", "folder-id", digest(data)) == meta
        assert calls[-1] == "download"
    else:
        with pytest.raises(ValueError):
            workspace.verify("image-id", "folder-id", "bad-hash" if case == "checksum" else digest(data))
        assert ("download" in calls) == (case == "checksum")
    assert calls.count("list") == (2 if case in {"missing", "absent"} else 0)


def test_image_request_n_one_and_base64_decode():
    observed = []

    def handler(request):
        observed.append(json.loads(request.content))
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(png()).decode()}],
                                        "usage": {"output_tokens": 10}}, headers={"x-request-id": "request-1"})
    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = OpenAIProvider(Settings(), FakeVault(), client)
    result, meta = provider.generate({"prompt": "A standalone image about Reels"})
    assert result == png()
    assert observed[0]["n"] == 1
    assert "no collage" in observed[0]["prompt"]
    assert meta["request_id"] == "request-1"


@pytest.mark.parametrize("status,expected", [(429, SafeRetry), (503, Ambiguous)])
def test_provider_uncertainty_is_classified(status, expected):
    client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(status)))
    provider = OpenAIProvider(Settings(), FakeVault(), client)
    with pytest.raises(expected):
        provider.generate({"prompt": "A standalone scene"})


def test_webp_output_carries_no_source_metadata():
    import io

    from PIL import Image

    source = Image.new("RGB", (1600, 900), "teal")
    exif = Image.Exif()
    exif[0x0131] = "AI image generator"  # Software tag
    raw = io.BytesIO()
    source.save(raw, format="PNG", exif=exif.tobytes(),
                pnginfo=None, icc_profile=b"fake-icc-profile")
    data = webp(raw.getvalue())
    for marker in [b"EXIF", b"XMP ", b"ICCP", b"c2pa", b"AI image generator"]:
        assert marker not in data
    with Image.open(io.BytesIO(data)) as image:
        assert not image.info.get("exif") and not image.info.get("xmp") and not image.info.get("icc_profile")
