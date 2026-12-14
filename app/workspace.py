import hashlib
import io
import json
import re
import unicodedata
from urllib.parse import urlparse

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseUpload

from app.media import digest, validate

SCOPES = ["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/documents.readonly",
          "https://www.googleapis.com/auth/drive"]


def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def column_letter(index):
    result = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        result = chr(65 + remainder) + result
    return result


def sheet_header(cells):
    header = {}
    for index, cell in enumerate(cells):
        name = normalize(cell.get("formattedValue", ""))
        if name:
            header[name] = -1 if name in header else index
    return header


def resolve_column(reference, header):
    if not reference:
        return None
    if re.fullmatch(r"@[A-Z]{1,3}", reference):
        number = 0
        for char in reference[1:]:
            number = number * 26 + ord(char) - 64
        if number > 18278:
            raise ValueError("Cột nằm ngoài giới hạn Google Sheet")
        return number - 1
    name = normalize(reference)
    if name not in header:
        raise ValueError("Thiếu cột " + reference)
    if header[name] < 0:
        raise ValueError("Tên cột trùng nhau; hãy chọn theo chữ cái cột: " + reference)
    return header[name]


def cell_url(cell):
    links = [run.get("chip", {}).get("richLinkProperties", {}).get("uri")
             for run in cell.get("chipRuns", [])]
    links += [cell.get("hyperlink")]
    links += [run.get("format", {}).get("link", {}).get("uri") for run in cell.get("textFormatRuns", [])]
    formula = cell.get("userEnteredValue", {}).get("formulaValue", "")
    match = re.match(r'^=HYPERLINK\(\s*"([^"]+)"', formula, re.I)
    links += [match.group(1) if match else None, cell.get("formattedValue"),
              cell.get("userEnteredValue", {}).get("stringValue")]
    unique = list(dict.fromkeys(link for link in links if isinstance(link, str) and link.startswith("https://")))
    if len(unique) > 1:
        raise ValueError("Ô có nhiều liên kết khác nhau, cần chọn một Doc hoặc folder")
    return unique[0] if unique else ""


def resource_id(url, kind):
    parsed = urlparse(url)
    host = "docs.google.com" if kind == "doc" else "drive.google.com"
    pattern = r"^/document/d/([\w-]+)(?:/|$)" if kind == "doc" else r"^/drive/(?:u/\d+/)?folders/([\w-]+)(?:/|$)"
    match = re.match(pattern, parsed.path)
    if parsed.scheme != "https" or parsed.hostname != host or not match:
        raise ValueError("Link Google Doc hoặc folder không hợp lệ")
    return match.group(1)


def document_text(document):
    paragraphs = []

    def elements(items):
        for item in items:
            if "paragraph" in item:
                paragraph = item["paragraph"]
                text = "".join(e.get("textRun", {}).get("content", "") for e in paragraph.get("elements", []))
                if text.strip():
                    paragraphs.append({"text": text.strip(),
                                       "style": paragraph.get("paragraphStyle", {}).get("namedStyleType", "")})
            for row in item.get("table", {}).get("tableRows", []):
                for cell in row.get("tableCells", []):
                    elements(cell.get("content", []))
            elements(item.get("tableOfContents", {}).get("content", []))

    def tabs(items):
        for tab in items:
            elements(tab.get("documentTab", {}).get("body", {}).get("content", []))
            tabs(tab.get("childTabs", []))

    if document.get("tabs"):
        tabs(document["tabs"])
    else:
        elements(document.get("body", {}).get("content", []))
    if not paragraphs:
        raise ValueError("Google Doc không có nội dung văn bản")
    text = "\n".join(p["text"] for p in paragraphs)
    if len(text) > 80000:
        raise ValueError("Bài vượt 80.000 ký tự; hãy chia bài trước khi xử lý")
    return {"text": text, "paragraphs": paragraphs, "source_hash": digest(text.encode()),
            "title": document.get("title", ""), "revision": document.get("revisionId", "")}


class Workspace:
    def __init__(self, settings, vault):
        self.settings, self.vault = settings, vault

    def api(self, service, version):
        data = json.loads(self.vault.read(self.settings.google_secret))
        if not all(data.get(key) for key in ("client_id", "client_secret", "refresh_token")):
            raise ValueError("Chưa đăng nhập Google hoặc đã ngắt kết nối; đăng nhập lại trong dashboard")
        credentials = Credentials(token=None, refresh_token=data["refresh_token"],
                                  token_uri="https://oauth2.googleapis.com/token", client_id=data["client_id"],
                                  client_secret=data["client_secret"], scopes=SCOPES)
        import httplib2
        from google_auth_httplib2 import AuthorizedHttp
        http = AuthorizedHttp(credentials, http=httplib2.Http(timeout=60))
        return build(service, version, http=http, cache_discovery=False)

    def sheet_properties(self):
        api = self.api("sheets", "v4").spreadsheets()
        metadata = api.get(spreadsheetId=self.settings.spreadsheet_id,
                           fields="sheets.properties").execute(num_retries=3)
        return [sheet["properties"] for sheet in metadata.get("sheets", [])
                if sheet["properties"].get("sheetType", "GRID") == "GRID"]

    def schema(self, sheet_name=""):
        tabs = self.sheet_properties()
        if not tabs:
            raise ValueError("Google Sheet chưa có tab dữ liệu")
        name = sheet_name or self.settings.sheet_name
        matches = [tab for tab in tabs if tab["title"] == name]
        if not matches and not sheet_name:
            matches = tabs[:1]
        if len(matches) != 1:
            raise ValueError("Không tìm thấy đúng tab Google Sheet")
        props = matches[0]
        title = props["title"].replace("'", "''")
        result = self.api("sheets", "v4").spreadsheets().get(
            spreadsheetId=self.settings.spreadsheet_id, ranges=[f"'{title}'!1:1"],
            fields="sheets(data(rowData.values(formattedValue)))").execute(num_retries=3)
        data = result.get("sheets", [{}])[0].get("data", [{}])[0].get("rowData", [])
        cells = data[0].get("values", []) if data else []
        header = sheet_header(cells)
        width = props["gridProperties"]["columnCount"]
        columns = [{"value": "@" + column_letter(index), "letter": column_letter(index),
                    "name": cells[index].get("formattedValue", "") if index < len(cells) else ""}
                   for index in range(min(width, max(len(cells), 26)))]
        configured = {}
        for key in ("doc_column", "folder_column", "check_column", "content_check_column", "image_count_column"):
            try:
                index = resolve_column(getattr(self.settings, key), header)
                configured[key] = "@" + column_letter(index) if index is not None and index < width else ""
            except ValueError:
                configured[key] = ""
        return {"tabs": [{"name": tab["title"], "id": tab["sheetId"]} for tab in tabs],
                "sheet_name": props["title"], "columns": columns, "configured_columns": configured}

    def column_mapping(self, header, width):
        columns = {}
        for key in ("doc_column", "folder_column", "check_column", "content_check_column", "image_count_column"):
            index = resolve_column(getattr(self.settings, key), header)
            if index is not None and index >= width:
                raise ValueError("Cột đã chọn nằm ngoài tab: " + getattr(self.settings, key))
            columns[key] = index
        selected = [index for index in columns.values() if index is not None]
        if len(selected) != len(set(selected)):
            raise ValueError("Mỗi mục phải chọn một cột khác nhau")
        return columns

    def sheet(self):
        matches = [props for props in self.sheet_properties() if props["title"] == self.settings.sheet_name]
        if len(matches) != 1:
            raise ValueError("Không tìm thấy đúng tab Google Sheet")
        props = matches[0]
        last = min(props["gridProperties"]["rowCount"], self.settings.max_rows)
        width = min(props["gridProperties"]["columnCount"], 18278)
        last_column = column_letter(width - 1)
        title = self.settings.sheet_name.replace("'", "''")
        api = self.api("sheets", "v4").spreadsheets()
        data = api.get(spreadsheetId=self.settings.spreadsheet_id, ranges=[f"'{title}'!A1:{last_column}{last}"],
                       fields="sheets(data(startRow,rowData.values(formattedValue,userEnteredValue,hyperlink,"
                              "textFormatRuns,chipRuns)))").execute(num_retries=3)
        grid = data["sheets"][0]["data"][0].get("rowData", [])
        if not grid:
            raise ValueError("Sheet không có header")
        header = sheet_header(grid[0].get("values", []))
        columns = self.column_mapping(header, width)
        rows = []
        for index, row in enumerate(grid[1:], 2):
            cells = row.get("values", [])

            def cell(name, cells=cells):
                i = columns.get(name)
                if i is None:
                    return {}
                return cells[i] if 0 <= i < len(cells) else {}

            doc_link = ""
            try:
                doc_link = cell_url(cell("doc_column"))
                if not doc_link:
                    continue
                doc_id = resource_id(doc_link, "doc")
                folder_link = cell_url(cell("folder_column"))
                folder_id = resource_id(folder_link, "folder")
                error = None
            except ValueError as exc:
                doc_id, folder_id, folder_link, error = "", "", "", str(exc)
            rows.append({"row": index, "doc_id": doc_id, "doc_url": doc_link,
                         "folder_id": folder_id, "folder_url": folder_link,
                         "keyword": (cells[header["keywords"]].get("formattedValue", "")
                                     if 0 <= header.get("keywords", -1) < len(cells) else "") or
                                    cell("doc_column").get("formattedValue", ""),
                         "content_checked": (columns["content_check_column"] is None or
                                             cell("content_check_column").get("userEnteredValue", {}).get("boolValue") is True),
                         "image_checked": cell("check_column").get("userEnteredValue", {}).get("boolValue") is True,
                         "error": error})
        return props["sheetId"], header, rows

    def find(self, doc_id):
        sheet_id, header, rows = self.sheet()
        matches = [row for row in rows if row["doc_id"] == doc_id]
        if len(matches) != 1:
            raise ValueError("Doc bị thiếu hoặc xuất hiện nhiều lần trong Sheet; cần xử lý thủ công")
        return sheet_id, header, matches[0]

    def document(self, doc_id):
        return document_text(self.api("docs", "v1").documents().get(
            documentId=doc_id, includeTabsContent=True).execute(num_retries=3))

    def files(self, folder_id):
        api = self.api("drive", "v3").files()
        folder = api.get(fileId=folder_id, fields="id,mimeType,capabilities(canAddChildren)",
                         supportsAllDrives=True).execute(num_retries=3)
        if folder["mimeType"] != "application/vnd.google-apps.folder":
            raise ValueError("Cột Hình không trỏ đến folder")
        if not folder.get("capabilities", {}).get("canAddChildren"):
            raise ValueError("Tài khoản Google OAuth chưa có quyền upload vào folder")
        result, token = [], None
        while True:
            response = api.list(q=f"'{folder_id}' in parents and trashed=false", pageToken=token,
                                fields="nextPageToken,files(id,name,mimeType,size,appProperties)", pageSize=100,
                                supportsAllDrives=True, includeItemsFromAllDrives=True).execute(num_retries=3)
            result += response.get("files", [])
            token = response.get("nextPageToken")
            if not token:
                return result

    def new_file_id(self):
        return self.api("drive", "v3").files().generateIds(count=1, space="drive").execute(num_retries=3)["ids"][0]

    def upload(self, file_id, folder_id, name, data, properties):
        api = self.api("drive", "v3").files()
        body = {"id": file_id, "name": name, "parents": [folder_id], "mimeType": "image/webp",
                "description": properties.get("alt", ""),
                "appProperties": {key: value for key, value in properties.items() if key != "alt"}}
        try:
            api.create(body=body, media_body=MediaIoBaseUpload(io.BytesIO(data), mimetype="image/webp",
                                                             resumable=False),
                       fields="id", supportsAllDrives=True).execute(num_retries=0)
        except HttpError as exc:
            # A preallocated ID makes an uncertain create safe to reconcile without overwriting.
            if exc.resp.status not in [409, 429, 500, 502, 503, 504]:
                raise
            self.verify(file_id, folder_id, digest(data))
        self.verify(file_id, folder_id, digest(data))
        return {"id": file_id, "url": f"https://drive.google.com/file/d/{file_id}/view", "name": name}

    def verify(self, file_id, folder_id, sha256):
        api = self.api("drive", "v3").files()
        meta = api.get(fileId=file_id, fields="id,parents,mimeType,trashed,size,md5Checksum",
                       supportsAllDrives=True).execute(num_retries=3)
        if meta.get("trashed"):
            raise ValueError("Ảnh Drive đã nằm trong thùng rác; chưa thể duyệt")
        if meta.get("mimeType") != "image/webp":
            raise ValueError("Drive chưa trả về định dạng image/webp; chưa thể duyệt")
        parents = meta.get("parents")
        if parents and folder_id not in parents:
            raise ValueError("Ảnh Drive không nằm trong folder đích; chưa thể duyệt")
        if not parents:
            # Shared-folder parents can be omitted for the current account. A
            # folder-scoped listing must independently prove membership.
            token = None
            while True:
                page = api.list(q=f"'{folder_id}' in parents and trashed=false", pageToken=token,
                                fields="nextPageToken,files(id)", pageSize=100,
                                supportsAllDrives=True, includeItemsFromAllDrives=True).execute(num_retries=3)
                if any(item.get("id") == file_id for item in page.get("files", [])):
                    break
                token = page.get("nextPageToken")
                if not token:
                    raise ValueError("Chưa xác nhận được ảnh trong folder đích; kiểm tra quyền Google rồi thử lại")
        if int(meta.get("size", 0)) > 32 * 1024 * 1024:
            raise ValueError("Ảnh Drive vượt dung lượng cho phép")
        data = api.get_media(fileId=file_id, supportsAllDrives=True).execute(num_retries=3)
        validate(data)
        if digest(data) != sha256:
            raise ValueError("Checksum ảnh trên Drive không khớp")
        return meta

    def mark(self, doc_id, folder_id, source_hash, count, checked):
        sheet_id, header, row = self.find(doc_id)
        if row["folder_id"] != folder_id or not row["content_checked"]:
            raise ValueError("Folder hoặc trạng thái duyệt nội dung đã thay đổi")
        if self.document(doc_id)["source_hash"] != source_hash:
            raise ValueError("Nội dung Doc đã thay đổi; cần phân tích và duyệt lại")
        requests = []
        for reference, value in [(self.settings.check_column, {"boolValue": checked}),
                                 (self.settings.image_count_column, {"numberValue": count})]:
            column = resolve_column(reference, header)
            if column is None:
                continue
            requests.append({"updateCells": {"range": {"sheetId": sheet_id, "startRowIndex": row["row"] - 1,
                                                        "endRowIndex": row["row"], "startColumnIndex": column,
                                                        "endColumnIndex": column + 1},
                                              "rows": [{"values": [{"userEnteredValue": value}]}],
                                              "fields": "userEnteredValue"}})
        self.api("sheets", "v4").spreadsheets().batchUpdate(
            spreadsheetId=self.settings.spreadsheet_id, body={"requests": requests}).execute(num_retries=3)
        _, _, after = self.find(doc_id)
        if after["folder_id"] != folder_id or after["image_checked"] is not checked:
            raise ValueError("Sheet thay đổi đồng thời hoặc ghi checkbox chưa thành công")
        return after


def job_id(spreadsheet_id, doc_id, source_hash):
    return hashlib.sha256(json.dumps([spreadsheet_id, doc_id, source_hash]).encode()).hexdigest()[:40]
