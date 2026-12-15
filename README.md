# SnapSave AI Image Automation

Ứng dụng hỗ trợ local + ChatGPT hoặc OpenAI API, xử lý ảnh độc lập từ Google Docs, quản lý tiến độ và duyệt ảnh bằng dashboard tiếng Việt. Google Sheet SnapSave và tab `key blog` đã được đặt làm cấu hình mặc định.

**Trạng thái: bản triển khai ban đầu, chưa được xác nhận production. Chưa chạy OpenAI Image API hoặc triển khai Google Cloud thật.** Kiểm thử giả lập không thay thế kiểm thử API thực tế. Xem [TESTING.md](TESTING.md).

Repository ban đầu trống; mã nguồn được xây dựng mới theo yêu cầu. Không có bản MVP cũ để kế thừa.

## Chức năng

- Đọc Link Doc và Hình từ smart chip, hyperlink, HYPERLINK hoặc URL thuần trong Google Sheets. Tìm cột theo header, không phụ thuộc vị trí cột.
- Đọc toàn bộ các tab, tab con và bảng trong Google Docs.
- Dùng AI phân tích nội dung để quyết định số lượng ảnh: một thumbnail và các ảnh minh họa có lý do riêng. Không ép mọi bài có cùng số ảnh; có giới hạn tối đa tùy chọn.
- Mỗi ảnh được tạo bằng một yêu cầu `images/generations` riêng với `n=1`. Prompt cấm collage, grid, split-screen và nhiều panel. Không có thao tác chia hoặc cắt ảnh tổng hợp. Khi tỷ lệ nguồn khác 16:9, giữ toàn bộ ảnh và thêm nền để đạt tỷ lệ đầu ra.
- Pillow mã hóa WebP với `quality=95`, kích thước 1200 × 675 px. Trường `encoder_quality` ghi lại cấu hình mã hóa; không dùng nó để suy đoán chất lượng của file cũ.
- Upload vào folder thực tế trong cột Hình. Dùng Drive file ID cấp trước, tên file có version ID, kiểm tra lại bytes, checksum, MIME và folder sau upload. Không dùng `files.update` hoặc `files.delete` cho ảnh.
- Giữ phiên bản ảnh cũ, preview, ALT, lý do tạo ảnh, prompt, lịch sử duyệt, nhật ký tác vụ và sổ dự phòng API.
- Có chế độ tự quét Sheet: nhận bài đã Check Content, chưa Check hình, tự đọc Doc và đưa vào pipeline tạo ảnh. Mặc định tắt; phạm vi ban đầu chỉ gồm 4 dòng chạy thử. Không tự duyệt ảnh.
- Không dùng Canva. Mỗi ảnh được dựng lại từ dữ liệu điểm ảnh rồi lưu WebP, không mang theo metadata của file nguồn (EXIF, XMP, ICC, C2PA). Việc này chỉ xóa metadata trong file, không bảo đảm công cụ nhận diện ảnh AI không phát hiện.
- Tên file theo slug của ảnh: `slug.webp`; phiên bản tạo lại là `slug-2.webp`, `slug-3.webp`. Nếu folder đã có file trùng tên, số tiếp theo được dùng.
- Chỉ ghi boolean `TRUE` vào Check hình và cập nhật SL Ảnh sau khi toàn bộ phiên bản đang chọn đã được người dùng duyệt, file trên Drive đã được kiểm tra lại và nguồn Doc/folder vẫn khớp.

## Chạy local + ChatGPT

Trong **Cài đặt**, dán link Google Sheet, bấm **Lấy tab & cột**, chọn tab rồi chọn **Cột link Doc**, **Cột folder ảnh**, **Cột check hoàn tất** và **AI tạo ảnh**. Bấm **Lưu cấu hình** một lần. Danh sách tab/cột được đọc từ Sheet thật; cột check được tích sau khi ảnh đã được duyệt và kiểm tra trên Drive. **Tùy chọn thêm** chứa cột duyệt nội dung và cột số lượng ảnh nếu Sheet có sử dụng. Có thể bỏ hai cột này bằng lựa chọn **Không dùng**. Các bài đã tiếp nhận giữ cấu hình cũ; cấu hình mới áp dụng cho bài tiếp nhận sau đó.

Yêu cầu Windows và Python 3.14. Giải nén project rồi mở **start-local.cmd**. Lần đầu script cài dependencies, khởi động dịch vụ chỉ ở `127.0.0.1:8788` và mở dashboard. Dữ liệu nằm trong `data/`, không được commit. Nếu đã có môi trường:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8788
```

Bản local mới mặc định chọn **ChatGPT**. Cấu hình cũ được giữ nguyên, có thể đổi trong dashboard. Chế độ được cố định cho từng bài lúc tiếp nhận, không thay chế độ tác vụ API đã có. Cloud dùng chế độ API.

1. Đọc bài từ Sheet khi đã kết nối Google, hoặc nhập bản nháp với nội dung và đúng link Doc/folder khi chưa kết nối.
2. Chọn **Lấy prompt phân tích bài**, dán vào ChatGPT. ChatGPT quyết định số ảnh theo nội dung và trả JSON. Dán JSON vào ô kế hoạch rồi chọn **Nhận kế hoạch ảnh**.
3. Với mỗi ô, lấy **Prompt ảnh này**, gửi riêng trong ChatGPT và tải ảnh xuống. Chọn file, xác nhận ảnh được tạo độc lập. Mỗi ô nhận một ảnh; ảnh trùng checksum với ô khác bị chặn.
4. Ứng dụng xuất WebP 1200 × 675, quality 95, giữ toàn bộ khung ảnh; xem trước hoặc tải WebP ngay trên máy. Muốn ảnh khác, chọn **Tạo phiên bản mới** rồi tạo riêng trong ChatGPT; bản cũ được giữ.
5. Cấu hình Google OAuth và chọn **Chạy tác vụ local tiếp theo** để upload. Bản nháp phải khớp nguồn Sheet/Doc và quyền folder hiện tại. Sau upload, duyệt từng ảnh và chạy tác vụ cuối để kiểm tra rồi tích Check hình.

Đây là luồng có bước chuyển dữ liệu giữa ChatGPT và dashboard. Ứng dụng không lấy cookie hoặc dùng endpoint riêng của ChatGPT, không tự dùng phiên đăng nhập ChatGPT như API. Không cần OpenAI key/ngân sách API; giới hạn tạo ảnh phụ thuộc gói ChatGPT. Kết nối Google Drive trong cuộc trò chuyện không cấp credential cho ứng dụng local. Xem [SETUP.md](SETUP.md).

Local dùng SQLite/ổ đĩa. Khóa OAuth/API được mã hóa bằng **Windows DPAPI CurrentUser**; không cần gcloud, ADC, Secret Manager hoặc Cloud Billing để chạy dashboard/chuẩn hóa ảnh local. File DPAPI chỉ giải mã được bởi tài khoản Windows hiện tại trên máy đó. Cloud vẫn dùng Secret Manager, không lưu khóa plaintext. Không đưa chế độ development lên Internet.

## ChatGPT tự động (trình duyệt riêng)

Trong **Cài đặt → AI tạo ảnh**, chọn thẻ **ChatGPT tự động** và bấm **Lưu cấu hình**. Bấm **Đăng nhập ChatGPT**: một cửa sổ Chrome bình thường (không bật chế độ điều khiển tự động) mở ra với profile riêng `data/browser/chatgpt`. Chọn Tiếp tục với Google, đăng nhập Gmail, rồi **đóng cửa sổ đó** và bấm **Kiểm tra**. Phiên được giữ trong profile; từ lần sau ứng dụng tự mở profile này để làm việc.

Ở chế độ này ứng dụng tự xử lý các bài đã tiếp nhận (không cần bật tự quét): gửi prompt phân tích bài, nhận kế hoạch JSON, mở chat mới cho từng ảnh, tải ảnh về, chuyển WebP không metadata, đặt tên theo slug và upload. Không dùng ngân sách OpenAI API và không dùng proxy.

Rủi ro: tự động hóa giao diện ChatGPT trái điều khoản của OpenAI, tài khoản có thể bị hạn chế. Gặp captcha, chưa đăng nhập hoặc giao diện ChatGPT thay đổi, tác vụ dừng với lỗi rõ ràng; xử lý rồi bấm **Thử lại**. Khi giao diện đổi cần cập nhật selector trong `app/browser_ai.py`.

start-local.cmd so sánh phiên bản máy chủ đang chạy với `pyproject.toml`; nếu đang chạy bản cũ (ví dụ sau khi chép code mới đè lên), nó tự tắt bản cũ rồi chạy bản mới.

## Chọn bài và chạy hàng loạt

Ở trang **Bài viết & hình ảnh**, khung **Chọn bài làm hình** tự tải danh sách bài trên Sheet (bấm **Tải danh sách bài** để làm mới). Tích các bài cần làm (hoặc **Chọn tất cả bài sẵn sàng**), bấm **Làm hình N bài đã chọn**. Ứng dụng tự làm lần lượt từ bài cũ nhất, không cần bấm từng bài. Với ChatGPT/Muse tự động, ứng dụng làm 2 bài cùng lúc trong 2 tab của cùng cửa sổ Chrome; đổi trong Cài đặt → Tùy chọn thêm → **Số bài làm cùng lúc** (đặt 1 nếu trang AI báo giới hạn). Bài chưa duyệt nội dung, đã Check hình hoặc link lỗi không chọn được.

## Muse tự động (qua proxy)

Chọn thẻ **Muse tự động**, dán **Địa chỉ Muse** (trang chat mới) và **Proxy 9proxy** dạng `socks5://127.0.0.1:PORT` (bật 9proxy trước), bấm **Lưu cấu hình**, rồi **Đăng nhập Muse**. Cửa sổ Chrome riêng (profile `data/browser/muse`) mở qua proxy; đăng nhập, đóng cửa sổ, bấm **Kiểm tra**. Ứng dụng không dựa vào cấu trúc HTML riêng của Muse: nó gõ vào ô nhập tin nhắn, nhấn Enter, chờ trang ngừng thay đổi rồi lấy JSON kế hoạch (đối tượng cuối cùng có danh sách `images`) hoặc ảnh lớn mới xuất hiện. **Kiểu đơn giản** (mặc định bật): với mỗi bài, ứng dụng gửi một tin gồm tiêu đề, toàn bộ nội dung bài và câu yêu cầu (mặc định "bạn làm cho mình bộ hình này theo style mẫu"), chờ đến khi trang ngừng thay đổi 90 giây, rồi lấy toàn bộ ảnh mới theo thứ tự: ảnh đầu là thumbnail. Vị trí đặt và alt được đọc từ các dòng dạng `1. Thumbnail — đặt đầu bài. Alt: ...`; tên file là slug của alt.

**Ảnh mẫu phong cách**: tải 1–3 ảnh mẫu trong khung Muse. Ảnh được lưu sạch metadata trong `data/style`. Mỗi bài, ứng dụng đính kèm các ảnh mẫu qua nút đính kèm của Muse và thêm vào tin nhắn yêu cầu làm đúng phong cách của ảnh mẫu, các màu chủ đạo rút từ ảnh mẫu và mô tả phong cách nếu có. Ảnh mẫu không bao giờ bị lấy nhầm làm kết quả. Nút **Lấy phong cách** gửi ảnh mẫu cho Muse và nhờ mô tả phong cách (màu, bố cục, kiểu chữ, kiểu minh họa); mô tả được lưu vào ô Mô tả phong cách, sửa được, và dùng cho mọi bài. Nếu chưa hỏi được Muse, ứng dụng tạo mô tả cơ bản từ màu và độ sáng của ảnh mẫu. Đổi phong cách: Xóa ảnh mẫu, tải ảnh khác rồi bấm Lấy phong cách. Tắt kiểu đơn giản để quay lại cách phân tích bài rồi tạo từng ảnh. Proxy chỉ áp dụng cho Muse, không áp dụng cho ChatGPT. Muse có thể cấm tự động hóa; tài khoản có thể bị hạn chế.

## Google OAuth và tùy chọn API

Google My Drive dùng OAuth của tài khoản có quyền đọc Sheet/Docs và ghi vào folder ảnh. Bản local có nút **Đăng nhập Google**: thiết lập OAuth Desktop client một lần bằng file JSON, rồi chọn tài khoản/cấp quyền trên trang Google và tự quay về dashboard. Email được xác minh qua OpenID; token/client được mã hóa DPAPI. Có PKCE, state gắn với cookie, nonce và thời hạn 10 phút; không ghi mã callback vào access log. Có thể đổi tài khoản hoặc ngắt kết nối trên máy, không xóa ảnh/tiến độ. Đăng nhập là kết nối Google cho ứng dụng local; dashboard vẫn chỉ truy cập qua loopback, Cloud vẫn dùng IAP. Xem SETUP. OAuth Testing có thể hết hạn; cần hoàn thiện consent trước khi vận hành lâu dài.

OpenAI API chỉ cần khi chọn cách tạo ảnh **OpenAI API**. Nhập key trực tiếp trong dashboard, cấu hình model và ngân sách. Không gửi khóa qua chat hoặc GitHub.

Trên Cloud, script bootstrap tạo các secret rỗng `ai-image-google-oauth`, `ai-image-openai`, cấp quyền tối thiểu cho runtime. Chạy OAuth với `--project YOUR_PROJECT_ID` để lưu refresh token vào Secret Manager. Các giá trị nhập từ dashboard Cloud tạo phiên bản secret mới. Không sử dụng service account key JSON dài hạn.

## Ngân sách và retry

Phần này áp dụng cho chế độ OpenAI API. ChatGPT nhận ảnh không gọi API hoặc đặt chỗ ngân sách. Ngân sách mặc định bằng 0 để chặn các lượt gọi trả phí trước khi cấu hình. Nhập hạn mức tháng và mức dự phòng cho từng lượt phân tích/tạo ảnh, tính bằng USD. Các giá trị được lưu bằng số nguyên micro USD; sổ tháng tính theo Asia/Bangkok.

Firestore transaction đặt chỗ ngân sách trước khi gửi API. Việc giảm hạn mức áp dụng ngay cho tác vụ đã xếp hàng. Sổ dự phòng sử dụng mức do quản trị viên nhập, **không phải hóa đơn OpenAI thực tế và không đảm bảo hóa đơn không vượt ngân sách khi mức dự phòng bị đặt thấp**. Cần đối chiếu bảng giá hiện hành, độ dài prompt, quality/size/model và cấu hình hạn mức tại nhà cung cấp. Usage và request ID của các phản hồi thành công được giữ cùng biên nhận ảnh/kế hoạch.

- HTTP 429: thử lại qua hàng đợi, hoàn lại dự phòng của lượt OpenAI bị từ chối.
- Timeout, mất kết nối hoặc HTTP 5xx sau POST: đánh dấu `needs_reconcile`; giữ dự phòng và không tự tạo lại. Quản trị viên đối soát request, usage và Cloud Tasks trước khi quyết định tạo phiên bản mới có phí.
- Worker chết sau khi đã lưu ảnh nguồn: có thể phục hồi từ ảnh nguồn mà không gọi lại Image API.
- Lỗi Google/Drive đã biết kết quả: nút Thử lại tạo một task mới và dùng lại artifact/file ID đã lưu; không tạo ảnh AI lần nữa nếu đã có artifact.
- Outbox tồn tại cùng job trước khi gửi Cloud Tasks. Scheduler quét bài mới khi được bật và gửi lại các outbox pending mỗi 5 phút. Quét có lease để tránh hai worker nhận cùng lượt, cursor để tiếp tục theo lô và nhật ký lỗi từng dòng. Tác vụ cạn retry hoặc mất lease được phục hồi thủ công bằng dashboard; không đoán kết quả của lượt trả phí.

## Bật chế độ tự động

1. Cấu hình Google OAuth trước. Với API, thêm OpenAI secret/ngân sách; chế độ ChatGPT không cần hai mục này. Nếu chưa có tài khoản Cloud/OpenAI, xem [SETUP.md](SETUP.md).
2. Trong Cấu hình & API, chọn **Tự quét bài đã Check Content, chưa Check hình, rồi tạo ảnh**. Giữ phạm vi **Chỉ 4 bài chạy thử** cho lần đầu; sau khi nghiệm thu mới đổi sang tất cả bài đủ điều kiện.
3. Lưu cấu hình, chọn **Quét Sheet ngay** hoặc chờ lượt quét. Dashboard hiển thị trạng thái, thời điểm, số bài nhận và lỗi. Chưa đủ secret/ngân sách thì quét bị chặn trước khi nhận bài hoặc gọi API trả phí.
4. Chế độ API tự phân tích/tạo từng ảnh riêng, xuất WebP và upload. Chế độ ChatGPT tự tiếp nhận Doc rồi dừng ở Chờ kế hoạch ChatGPT để bạn chuyển prompt/kết quả. Bài đã có trong tiến độ sẽ được bỏ qua, kể cả bài đang lỗi để tránh tự tạo lại và mất phí trùng.
5. Duyệt ảnh trong dashboard. Chỉ sau khi mọi ảnh đang chọn đã được duyệt và kiểm tra lại, Check hình mới được tích. Chế độ tự động không tự tích Check Content hoặc tự đánh giá chất lượng bài thay người biên tập.

Mỗi lượt nhận tối đa 1–5 bài theo cấu hình. Phạm vi toàn bộ vẫn giới hạn bởi dòng cuối cần quét. Nếu Doc đã đổi nội dung trong một job hiện có, cần dùng thao tác lưu trữ/mở lại theo hướng dẫn thay vì tự ghi đè bản đã duyệt.

## Triển khai Google Cloud Run

Hai dịch vụ dùng cùng image: web qua IAP và worker riêng qua IAM/OIDC. Firestore giữ trạng thái; GCS private giữ artifact không ghi đè; Cloud Tasks thực hiện tác vụ từng ảnh. Runtime không được cấp quyền xóa object hoặc sửa/xóa ảnh Drive qua mã ứng dụng. Scheduler gọi worker để quét bài khi được bật và phục hồi outbox; không tự duyệt ảnh.

Trong Google Cloud Shell, đăng nhập tài khoản có quyền triển khai và bật billing. Chạy:

```bash
git clone https://github.com/lexuanmanh3/l-m-h-nh-cho-file-doc.git
cd l-m-h-nh-cho-file-doc
bash deploy/cloudrun.sh YOUR_PROJECT_ID asia-southeast1 YOUR_GOOGLE_EMAIL
```

Có thể bỏ tham số để script hỏi Project ID/Project Number và email. Script xác định Project ID từ tài nguyên Google, không coi chuỗi không rõ loại là API key. Nó tạo Firestore, bucket có versioning, queue, secret rỗng, service account, image container, web, worker và scheduler. IAM được thêm vào các tài nguyên cần thiết. Tài khoản triển khai cần quyền tạo/binding các tài nguyên này và quyền Cloud Build.

Dashboard không mở public: web dùng IAP và kiểm tra JWT/email allowlist; worker dùng IAM và kiểm tra OIDC đúng task service account. Lần bật IAP đầu tiên ở project cá nhân/không thuộc organization có thể cần thiết lập OAuth qua Cloud Console theo [hướng dẫn IAP cho Cloud Run](https://docs.cloud.google.com/run/docs/securing/identity-aware-proxy-cloud-run). Dừng tại lỗi cụ thể và hoàn tất bước này trước khi chạy lại; không bỏ IAP để né lỗi.

Các secret được tạo rỗng; mở dashboard sau triển khai để nhập giá trị. Nếu dùng tên secret khác, tạo và cấp quyền trên đúng tên đó. Script không tạo OAuth client thay người dùng.

**Chưa chạy script này trên Cloud thật.** Chỉ đưa vào vận hành sau khi hoàn tất checklist API dưới đây. Thử nghiệm Cloud đầu tiên phải được coi là staging; không gọi nó là production đã được xác minh.

## Chạy thử 4 bài SnapSave

Các dòng mặc định: `176, 181, 278, 283`. Tên và folder được đọc lại từ Sheet thật; không dựa vào cache cuộc trò chuyện.

1. Lưu secret, kiểm tra quyền Google.
2. Cấu hình đúng model, ngân sách và mức dự phòng.
3. Tiếp nhận 4 dòng. Ứng dụng yêu cầu Check Content là TRUE, Check hình chưa được tích và folder hợp lệ. AI quyết định số ảnh cho từng bài.
4. Local: dùng Chạy tác vụ local tiếp theo cho mỗi tác vụ. Cloud: Cloud Tasks xử lý độc lập.
5. Mở preview và Drive để kiểm tra từng ảnh, chữ và tính độc lập. Nếu chưa đạt, tạo lại riêng ảnh đó. Không cắt ảnh collage cũ để thay cho ảnh độc lập.
6. Duyệt từng ảnh. Task cuối đọc lại file Drive và nguồn Doc, sau đó mới tích Check hình. Số ảnh là số phiên bản đang chọn đã duyệt, không phải tổng số file cũ trong folder.
7. Đối chiếu log, request ID/usage, biên nhận GCS và trạng thái Sheet. Xác nhận quyền truy cập IAP và việc worker từ chối caller không đúng danh tính.

Nếu muốn tạo lại ảnh của bài đã hoàn tất, chọn Mở lại bài: checkbox phải được bỏ trước khi mở khóa chỉnh ảnh, toàn bộ ảnh đang chọn cần được duyệt lại. Nếu Doc đã đổi nội dung, lưu trữ bản cũ, bỏ Check hình trong Sheet nếu còn tích, rồi tiếp nhận bản mới. Toàn bộ file và lịch sử cũ được giữ.

## Kiểm thử và giới hạn còn lại

```bash
pip install -r requirements-dev.txt
ruff check app tests scripts
pytest -q --cov=app --cov-report=term-missing
python -m scripts.preflight
```

CI kiểm tra Python, lint, cú pháp script Cloud và build Docker. Không có secret trong CI, nên CI không tự gọi các API trả phí hay thay đổi Sheet.

Google Sheets không hỗ trợ compare-and-swap theo Doc ID cho thao tác sửa ô. Ứng dụng tìm lại dòng theo Doc ID, kiểm tra nguồn trước khi ghi và đọc lại sau khi ghi; vẫn cần tránh sắp xếp/sửa Sheet trong khoảng thao tác hoàn tất. Chưa thực hiện đánh giá hiệu năng tải lớn hoặc kiểm thử Firestore/GCS/Cloud Tasks trên Google Cloud thật. Dashboard hiện phù hợp nhóm vận hành nhỏ, liệt kê toàn bộ nhật ký; cần bổ sung phân trang khi dữ liệu tăng lớn. Mỗi slot giới hạn 8 phiên bản để giới hạn kích thước document Firestore.

Không có bộ phát hiện collage tự động có thể bảo đảm tuyệt đối. Ảnh được tạo độc lập bằng từng request; người duyệt chịu trách nhiệm kiểm tra ảnh có bị model tạo sai bố cục hay không và tạo lại nếu cần.

## Tài liệu API

- [OpenAI Image API](https://developers.openai.com/api/docs/guides/image-generation)
- [Google Sheets smart chips](https://developers.google.com/workspace/sheets/api/guides/chips)
- [Cloud Run với Cloud Tasks](https://docs.cloud.google.com/run/docs/triggering/using-tasks)
- [Xác minh JWT của IAP](https://docs.cloud.google.com/iap/docs/signed-headers-howto)
