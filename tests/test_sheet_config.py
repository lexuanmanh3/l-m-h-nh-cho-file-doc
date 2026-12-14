from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.workspace import Workspace, column_letter
from conftest import FakeVault


class SheetAPI:
    def __init__(self, headers, cells, title="Bài viết"):
        self.headers = headers
        self.cells = cells
        self.calls = []
        self.writes = []
        self.title = title

    def spreadsheets(self):
        return self

    def get(self, **kwargs):
        self.calls.append(kwargs)
        if "ranges" not in kwargs:
            payload = {"sheets": [{"properties": {"title": self.title, "sheetId": 27,
                       "gridProperties": {"rowCount": 2, "columnCount": len(self.headers)}}}]}
        else:
            rows = [{"values": [{"formattedValue": name} for name in self.headers]}]
            if not kwargs["ranges"][0].endswith("!1:1"):
                rows.append({"values": self.cells})
            payload = {"sheets": [{"data": [{"rowData": rows}]}]}
        return SimpleNamespace(execute=lambda **unused: payload)

    def batchUpdate(self, **kwargs):
        for request in kwargs["body"]["requests"]:
            update = request["updateCells"]
            self.writes.append(update)
            self.cells[update["range"]["startColumnIndex"]] = update["rows"][0]["values"][0]
        return SimpleNamespace(execute=lambda **unused: {})


def custom_workspace():
    headers = [""] * 40
    headers[0], headers[35], headers[38] = "Nội dung", "Nơi lưu ảnh", "Xong"
    cells = [{} for _ in headers]
    cells[0] = {"hyperlink": "https://docs.google.com/document/d/doc-id/edit"}
    cells[35] = {"hyperlink": "https://drive.google.com/drive/folders/folder-id"}
    cells[38] = {"userEnteredValue": {"boolValue": False}}
    settings = Settings(sheet_name="Bài viết", doc_column="@A", folder_column="@AJ", check_column="@AM",
                        content_check_column="", image_count_column="")
    workspace = Workspace(settings, FakeVault())
    api = SheetAPI(headers, cells)
    workspace.api = lambda *unused: api
    return workspace, api


def test_sheet_url_normalization_and_column_validation():
    ident = Settings().spreadsheet_id
    assert Settings(spreadsheet_id=f" https://docs.google.com/spreadsheets/d/{ident}/edit#gid=5 ").spreadsheet_id == ident
    with pytest.raises(ValueError):
        Settings(spreadsheet_id=f"https://docs.google.com.evil.example/spreadsheets/d/{ident}/edit")
    with pytest.raises(ValueError, match="khác nhau"):
        Settings(doc_column="@B", folder_column="@B")
    with pytest.raises(ValueError):
        Settings(check_column=" ")


def test_custom_columns_beyond_ag_and_optional_checks():
    workspace, api = custom_workspace()
    sheet_id, _, rows = workspace.sheet()
    assert sheet_id == 27
    assert rows[0]["doc_id"] == "doc-id"
    assert rows[0]["folder_id"] == "folder-id"
    assert rows[0]["content_checked"] is True
    assert rows[0]["image_checked"] is False
    assert api.calls[-1]["ranges"] == ["'Bài viết'!A1:AN2"]
    assert column_letter(18277) == "ZZZ"


def test_mark_only_writes_selected_check_column():
    workspace, api = custom_workspace()
    workspace.document = lambda unused: {"source_hash": "source-hash"}
    row = workspace.mark("doc-id", "folder-id", "source-hash", 3, True)
    assert row["image_checked"] is True
    assert len(api.writes) == 1
    assert api.writes[0]["range"] == {"sheetId": 27, "startRowIndex": 1, "endRowIndex": 2,
                                       "startColumnIndex": 38, "endColumnIndex": 39}
    assert api.writes[0]["rows"][0]["values"][0] == {"userEnteredValue": {"boolValue": True}}


def test_schema_reads_only_header_and_escapes_tab_names():
    workspace, api = custom_workspace()
    api.title = "Bài 'mới'"
    result = workspace.schema()
    assert result["sheet_name"] == "Bài 'mới'"
    assert result["tabs"] == [{"name": "Bài 'mới'", "id": 27}]
    assert result["columns"][35] == {"value": "@AJ", "letter": "AJ", "name": "Nơi lưu ảnh"}
    assert result["configured_columns"]["check_column"] == "@AM"
    assert api.calls[-1]["ranges"] == ["'Bài ''mới'''!1:1"]
    assert "doc-id" not in str(result)


def test_content_gate_and_count_can_use_custom_headers():
    workspace, api = custom_workspace()
    api.headers[1], api.headers[2] = "Đã duyệt bài", "Số hình"
    api.cells[1] = {"userEnteredValue": {"boolValue": False}}
    workspace.settings = workspace.settings.model_copy(update={"content_check_column": "Đã duyệt bài",
                                                               "image_count_column": "Số hình"})
    assert workspace.sheet()[2][0]["content_checked"] is False
    api.cells[1] = {"userEnteredValue": {"boolValue": True}}
    workspace.document = lambda unused: {"source_hash": "source-hash"}
    workspace.mark("doc-id", "folder-id", "source-hash", 4, True)
    assert [write["range"]["startColumnIndex"] for write in api.writes] == [38, 2]
    assert api.cells[2]["userEnteredValue"] == {"numberValue": 4}


def test_duplicate_unused_headers_and_alias_collisions():
    workspace, api = custom_workspace()
    api.headers[3] = api.headers[4] = "Ghi chú"
    assert len(workspace.sheet()[2]) == 1
    workspace.settings = workspace.settings.model_copy(update={"check_column": "Nơi lưu ảnh"})
    with pytest.raises(ValueError, match="khác nhau"):
        workspace.sheet()


def test_schema_endpoint_uses_unsaved_source_without_changing_settings(system):
    previous = system.engine.settings().model_dump()
    observed = []

    def workspace_factory(settings):
        def schema(name):
            observed.append((settings.spreadsheet_id, name))
            return {"tabs": [{"name": "Tab mới", "id": 9}], "sheet_name": "Tab mới", "columns": []}
        return SimpleNamespace(schema=schema)

    system.engine.workspace_factory = workspace_factory
    ident = "another-spreadsheet-id-123"
    with TestClient(create_app(engine=system.engine)) as client:
        url = "/api/sheets/schema"
        body = {"spreadsheet_id": f"https://docs.google.com/spreadsheets/d/{ident}/edit", "sheet_name": "Tab mới"}
        assert client.post(url, json=body).status_code == 403
        result = client.post(url, headers={"X-App-Request": "1"}, json=body)
        assert result.status_code == 200
        assert result.json()["sheet_name"] == "Tab mới"
    assert observed == [(ident, "Tab mới")]
    assert system.engine.settings().model_dump() == previous
