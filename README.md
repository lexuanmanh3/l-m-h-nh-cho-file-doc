# SnapSave AI Image Automation

Ứng dụng tạo ảnh độc lập từ Google Docs, quản lý tiến độ và duyệt ảnh bằng dashboard tiếng Việt. Google Sheet SnapSave và tab `key blog` đã được đặt làm cấu hình mặc định.

**Trạng thái: bản triển khai ban đầu, chưa được xác nhận production. Chưa chạy OpenAI Image API, Canva API hoặc triển khai Google Cloud thật.** Kiểm thử giả lập không thay thế kiểm thử API thực tế. Xem [TESTING.md](TESTING.md).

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
- Tạo thiết kế Canva riêng cho từng ảnh khi bật Canva. Không sửa một thiết kế chung hoặc thêm trang vào design có sẵn.
- Chỉ ghi boolean `TRUE` vào Check hình và cập nhật SL Ảnh sau khi toàn bộ phiên bản đang chọn đã được người dùng duyệt, file trên Drive đã được kiểm tra lại và nguồn Doc/folder vẫn khớp.

## Chạy local

Yêu cầu Python 3.14. Chạy từ thư mục gốc repository:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8787
```

Mở http://127.0.0.1:8787. Local dùng SQLite và ổ đĩa cho tiến độ/ảnh; secret vẫn phải đi qua Secret Manager. Không đưa chế độ development lên Internet. Production khởi động thất bại nếu thiếu các tham số Cloud bắt buộc.

Khi bật chế độ tự động, bản local có vòng xử lý nền trong tiến trình FastAPI: quét khoảng mỗi 5 phút và lần lượt chạy tác vụ đang chờ, không cần bấm từng tác vụ. Phải giữ ứng dụng local chạy; khi tắt máy nó sẽ dừng. Bản Cloud dùng Cloud Scheduler/Cloud Tasks, không phụ thuộc vòng nền của web container.

Trong Cấu hình & API có thể đổi Spreadsheet ID, tên tab, phạm vi quét, model, chất lượng tạo, giới hạn ảnh, ngân sách và tên secret. Giá trị bí mật nhập qua dashboard được thêm trực tiếp thành phiên bản Secret Manager; không trả lại giá trị cho trình duyệt, lưu trong localStorage hoặc commit vào Git.

Google Cloud Project của phiên chạy là tham số triển khai `GOOGLE_CLOUD_PROJECT`, không phải API key. Hai chuỗi chưa xác định loại do người dùng cung cấp chưa được sử dụng hoặc ghi vào mã nguồn.

## Tài khoản Google và secret

Google Drive My Drive cần OAuth của người dùng có quyền truy cập Sheet, Docs và folder ảnh; tài khoản đó cũng phải có dung lượng lưu trữ. Service account thuần có thể gặp giới hạn quota Drive, vì vậy ứng dụng này sử dụng Google OAuth user refresh token cho Workspace và ADC/service account cho hạ tầng Cloud.

Tạo ba secret rỗng trong Secret Manager (script triển khai cũng tạo chúng):

```bash
gcloud secrets create ai-image-google-oauth --replication-policy=automatic
gcloud secrets create ai-image-openai --replication-policy=automatic
gcloud secrets create ai-image-canva --replication-policy=automatic
```

Tài khoản chạy local cần `gcloud auth application-default login`, Project ID trong `.env`, quyền đọc/thêm version trên đúng các secret này. Không dùng service account key JSON dài hạn.

Đối với Google OAuth, tạo OAuth Desktop client trên Google Cloud, bật Sheets/Docs/Drive APIs, cấu hình consent và thêm đúng tài khoản thử nghiệm nếu app đang ở chế độ Testing. Chạy trên máy local:

```bash
python -m scripts.google_oauth --client-file /duong-dan/oauth-client.json --project YOUR_PROJECT_ID
```

Script yêu cầu người dùng đăng nhập Google trong trình duyệt rồi lưu refresh token trực tiếp vào Secret Manager; không in token. Consent OAuth cần được cấu hình phù hợp trước khi vận hành lâu dài; token ở chế độ thử nghiệm có thể hết hạn. File OAuth client không được commit.

Hoặc nhập Google OAuth JSON vào dashboard với các trường `client_id`, `client_secret`, `refresh_token`. OpenAI là API key có billing và quyền sử dụng model đã chọn. Canva JSON gồm `access_token`; để làm mới tự động, thêm `refresh_token`, `client_id`, `client_secret`, `expires_at` (Unix seconds). Cần quyền upload asset và tạo design; hoàn tất luồng OAuth Canva của integration trước khi nhập token. Token xoay được lưu thành phiên bản Secret Manager mới.

Sau khi lưu secret, chọn **Kiểm tra kết nối**. Kết quả đọc secret chỉ chứng minh quyền Secret Manager, chưa chứng minh Image/Canva API thành công.

## Ngân sách và retry

Ngân sách mặc định bằng 0 để chặn các lượt gọi trả phí trước khi cấu hình. Nhập hạn mức tháng và mức dự phòng cho từng lượt phân tích/tạo ảnh, tính bằng USD. Các giá trị được lưu bằng số nguyên micro USD; sổ tháng tính theo Asia/Bangkok.

Firestore transaction đặt chỗ ngân sách trước khi gửi API. Việc giảm hạn mức áp dụng ngay cho tác vụ đã xếp hàng. Sổ dự phòng sử dụng mức do quản trị viên nhập, **không phải hóa đơn OpenAI thực tế và không đảm bảo hóa đơn không vượt ngân sách khi mức dự phòng bị đặt thấp**. Cần đối chiếu bảng giá hiện hành, độ dài prompt, quality/size/model và cấu hình hạn mức tại nhà cung cấp. Usage và request ID của các phản hồi thành công được giữ cùng biên nhận ảnh/kế hoạch.

- HTTP 429: thử lại qua hàng đợi, hoàn lại dự phòng của lượt OpenAI bị từ chối.
- Timeout, mất kết nối hoặc HTTP 5xx sau POST: đánh dấu `needs_reconcile`; giữ dự phòng và không tự tạo lại. Quản trị viên đối soát request, usage và Cloud Tasks trước khi quyết định tạo phiên bản mới có phí.
- Worker chết sau khi đã lưu ảnh nguồn: có thể phục hồi từ ảnh nguồn mà không gọi lại Image API.
- Lỗi Google/Drive đã biết kết quả: nút Thử lại tạo một task mới và dùng lại artifact/file ID đã lưu; không tạo ảnh AI lần nữa nếu đã có artifact.
- Outbox tồn tại cùng job trước khi gửi Cloud Tasks. Scheduler quét bài mới khi được bật và gửi lại các outbox pending mỗi 5 phút. Quét có lease để tránh hai worker nhận cùng lượt, cursor để tiếp tục theo lô và nhật ký lỗi từng dòng. Tác vụ cạn retry hoặc mất lease được phục hồi thủ công bằng dashboard; không đoán kết quả của lượt trả phí.

## Bật chế độ tự động

1. Cấu hình Google OAuth, OpenAI secret và ngân sách trước. Nếu chưa có tài khoản Cloud/OpenAI, xem [SETUP.md](SETUP.md).
2. Trong Cấu hình & API, chọn **Tự quét bài đã Check Content, chưa Check hình, rồi tạo ảnh**. Giữ phạm vi **Chỉ 4 bài chạy thử** cho lần đầu; sau khi nghiệm thu mới đổi sang tất cả bài đủ điều kiện.
3. Lưu cấu hình, chọn **Quét Sheet ngay** hoặc chờ lượt quét. Dashboard hiển thị trạng thái, thời điểm, số bài nhận và lỗi. Chưa đủ secret/ngân sách thì quét bị chặn trước khi nhận bài hoặc gọi API trả phí.
4. Ứng dụng tự đọc từng Doc, phân tích số lượng ảnh, tạo từng ảnh riêng, xuất WebP và upload vào đúng folder. Bài đã có trong tiến độ sẽ được bỏ qua, kể cả bài đang lỗi để tránh tự tạo lại và mất phí trùng.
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

Các secret được tạo rỗng; mở dashboard sau triển khai để nhập giá trị. Nếu dùng tên secret khác, tạo và cấp quyền trên đúng tên đó. Script không tạo OAuth client hoặc Canva integration thay người dùng.

**Chưa chạy script này trên Cloud thật.** Chỉ đưa vào vận hành sau khi hoàn tất checklist API dưới đây. Thử nghiệm Cloud đầu tiên phải được coi là staging; không gọi nó là production đã được xác minh.

## Chạy thử 4 bài SnapSave

Các dòng mặc định: `176, 181, 278, 283`. Tên và folder được đọc lại từ Sheet thật; không dựa vào cache cuộc trò chuyện.

1. Lưu secret, kiểm tra quyền Google; bật Canva nếu cần kiểm thử Canva trong pipeline.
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
- [Canva REST APIs](https://www.canva.dev/docs/apps/rest-apis/)
