import base64
import io
import json

import httpx
import pytest
from PIL import Image

from app.config import Settings
from app.media import LocalArtifacts, validate, webp
from app.providers import Ambiguous, OpenAIProvider, SafeRetry
from app.workspace import cell_url, document_text, resource_id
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
