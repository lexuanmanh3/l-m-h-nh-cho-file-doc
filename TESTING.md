# Bằng chứng kiểm thử

Trạng thái ngày 15/12/2026: **chưa xác nhận production**.

## Chọn nhiều bài, làm 2 bài một lúc — 0.9.0

Dashboard có khung **Chọn bài làm hình**: đọc danh sách bài trên Sheet kèm trạng thái (sẵn sàng, chưa duyệt nội dung, đã Check hình, đang làm, link lỗi), tích nhiều bài rồi xếp hàng một lần; dòng lỗi được báo riêng, không chặn các dòng khác. Vòng chạy local có 2 làn: ở chế độ ChatGPT/Muse tự động, làn thứ hai mở tab riêng trong cùng cửa sổ Chrome (gắn vào qua cổng điều khiển cục bộ 127.0.0.1) và làm một bài khác cùng lúc; bài cũ nhất làm trước, một bài làm xong mới sang bài sau trong cùng làn, hai làn không bao giờ lấy cùng một tác vụ. Cài đặt "Số bài làm cùng lúc" (1 hoặc 2, mặc định 2). Test: danh sách bài và trạng thái, xếp hàng nhiều dòng có dòng lỗi, thứ tự chạy, làn 2 bỏ qua bài đang làm, 2 làn chạy cùng lúc trên 2 bài khác nhau (kể cả khi tranh cùng tác vụ), làn 2 nghỉ khi không ở chế độ trình duyệt, mỗi làn một luồng và một tab. Chạy bằng Chrome thật trên 2 trang Muse giả lập: 2 bài chạy song song trong 2 tab, mỗi bài nhận đúng 3/3 ảnh của mình, tổng 38 giây so với 36 giây cho một bài. 109 tests đạt. Chưa chạy với Muse/ChatGPT thật; chưa biết Muse có giới hạn số cuộc chat cùng lúc không.

## Nút Lấy phong cách — 0.8.1

Gửi ảnh mẫu cho Muse để mô tả phong cách, lưu vào cài đặt; dự phòng mô tả cục bộ từ màu/độ sáng. Test: mô tả cục bộ, tách trả lời khỏi phần cố định của trang, endpoint lưu vào cài đặt. Chạy bằng Chrome thật trên trang giả lập: đính kèm ảnh mẫu, nhận đúng câu mô tả, bỏ chữ cố định của trang. 101 tests đạt. Chưa chạy với Muse thật.

## Ảnh mẫu phong cách cho Muse — 0.8.0

Tải ảnh mẫu (tối đa 3, lưu PNG sạch metadata, tối đa 1600 px), rút màu chủ đạo, đính kèm vào mỗi yêu cầu Muse kèm câu yêu cầu làm đúng phong cách. Test: lưu/liệt kê/xóa, giới hạn 3 ảnh, file hỏng, màu chủ đạo, API (kể cả ảnh mẫu lớn hơn 400 KB). Chạy bằng Chrome thật với trang giả lập có ô chọn file hiển thị ảnh mẫu trên trang: ảnh mẫu được đính kèm, không bị lấy nhầm, lấy đúng 3/3 ảnh kết quả. 99 tests đạt. Chưa chạy với Muse thật (chưa biết chắc Muse có ô chọn file chuẩn).

## Muse kiểu đơn giản — 0.7.0

Gửi cả bài + 1 câu yêu cầu vào cuộc chat có style mẫu, lấy cả bộ ảnh trả về, đọc vị trí đặt/alt từ các dòng đánh số, đặt slug theo alt. Test: đọc caption, slug tiếng Việt, pipeline gửi đúng 1 lần và giữ đủ 3 ảnh với vai trò/tên file đúng. Chạy bằng Chrome thật trên trang giả lập trả chữ trước rồi 3 ảnh cách nhau 5 giây: lấy đủ 3 ảnh đúng thứ tự và đúng alt; kịch bản ảnh vẽ muộn của 0.6.1 vẫn đạt. 97 tests đạt. Chưa chạy với Muse thật.

## Muse: sửa gán sai ảnh — 0.6.1

Lần chạy thật đầu tiên trên máy người dùng (dòng 176): ảnh 1 hết thời gian chờ, Muse vẽ xong muộn và ảnh muộn bị gán cho ảnh 2; ảnh 2 và 3 trùng, ảnh 4 là ảnh của đề 3. Sửa: mỗi yêu cầu gắn một mã riêng và chỉ lấy ảnh nằm sau tin nhắn chứa mã đó; chờ ảnh cũ của trang tải xong (ổn định 5 giây) trước khi chụp danh sách; không bao giờ dùng lại ảnh (theo URL và SHA-256) đã lấy cho ô khác; kế hoạch chỉ đọc phần trả lời sau mã; thời gian chờ ảnh 15 phút, kế hoạch 10 phút, tải trang 90 giây; engine từ chối ảnh từ trình duyệt trùng SHA-256 với ảnh khác của cùng bài (kể cả sau khi khởi động lại), không lưu ảnh đó để lượt Thử lại tạo ảnh mới. Chạy lại bằng Chrome thật với trang giả lập tái hiện đúng tình huống (một cuộc trò chuyện chung, ảnh cũ tải chậm 3 giây, ảnh 1 trả muộn 25 giây sau khi đã hết giờ chờ): ảnh 2, 3, 4 đều đúng ảnh của đề mình. 94 tests đạt.

## Muse tự động qua proxy — 0.6.0

Thêm chế độ `muse_web` (profile riêng, proxy SOCKS5/HTTP cho cả cửa sổ đăng nhập lẫn chạy tự động). Đã chạy thử bằng Google Chrome thật với một trang chat giả lập khác cấu trúc ChatGPT: nhận kế hoạch và tải ảnh 1024×576 thành công. Chưa chạy với Muse thật và chưa thử qua 9proxy. 93 tests đạt trên Linux.

## Đăng nhập ChatGPT bằng Chrome thường, giao diện chọn AI, tự khởi động lại bản cũ — 0.5.1

Đăng nhập ChatGPT mở Chrome thường trên profile riêng (không cờ tự động hóa) để đăng nhập Google được; tác vụ tự động bị chặn khi cửa sổ đăng nhập còn mở. Bỏ proxy cho ChatGPT. Chế độ ChatGPT tự động tự xử lý bài đã tiếp nhận mà không cần bật tự quét. Launcher tắt máy chủ cũ khi phiên bản khác `pyproject.toml`. 91 tests đạt trên Linux; đã chụp màn hình phần chọn AI bằng Chrome. Chưa thử đăng nhập Google/ChatGPT thật và chưa chạy launcher mới trên Windows ngoài CI.

## ChatGPT tự động qua trình duyệt riêng — 0.5.0

Thêm chế độ `chatgpt_web` dùng Playwright với profile Chrome riêng và proxy tùy chọn. Test đơn vị: kiểm tra proxy, tách JSON từ trả lời chat, kiểm tra kế hoạch, pipeline đầy đủ ở chế độ này không đặt chỗ ngân sách API, lỗi captcha thành tác vụ failed để thử lại. 88 tests đạt trên Linux. Đã chạy thử module với Google Chrome thật trên Linux (Xvfb) và một trang giả lập có cùng selector ChatGPT: mở profile, nhận kế hoạch, tải ảnh, đóng rồi mở lại dùng tiếp profile. **Chưa chạy với chatgpt.com thật** (cần đăng nhập của người dùng), chưa chạy trên Windows và chưa thử qua proxy 9proxy.

## Bỏ Canva, WebP không metadata, tên file theo slug — 0.4.0

Bỏ toàn bộ bước Canva (pipeline, cấu hình, secret, dashboard). Cấu hình cũ còn `canva_enabled`/`canva_secret` vẫn đọc được và bỏ qua hai trường này. Ảnh WebP được dựng lại từ dữ liệu điểm ảnh, kiểm thử xác nhận file đầu ra không còn EXIF, XMP, ICC hay C2PA từ ảnh nguồn. Tên file Drive và file tải về là `slug.webp`, phiên bản tạo lại là `slug-2.webp`; tên trùng với file đã có trong folder được đẩy sang số tiếp theo. 83 tests đạt trên Linux (Python 3.13), 1 test DPAPI bỏ qua vì cần Windows. Chưa chạy lại trên Windows hoặc upload Drive thật với tên file mới.

## Cấu hình Sheet, tab, cột và AI — 0.3.2

81 kiểm thử Python đạt trên Windows, lint và cú pháp JavaScript đạt. Các ca mới xác minh link Sheet/ID, cột tùy chọn, đọc cột sau AG, tên tab có dấu nháy, cột trùng và chỉ ghi checkbox/số lượng vào đúng cột đã chọn. Endpoint lấy tab/cột chỉ đọc header và không lưu cấu hình đang nhập.

Đã chạy bản 0.3.2 tại 127.0.0.1:8788, giữ nguyên 4 bài và kết nối Google. Endpoint thực tế đọc được 9 tab, nhận đúng tab key blog với Doc J, folder K, check hoàn tất M, duyệt nội dung L và số lượng ảnh O. Đã kiểm tra trực tiếp trong Chrome việc hiện/ẩn cấu hình OpenAI API và lưu cấu hình ở chế độ ChatGPT thành công. Lượt này không tạo ảnh mới, upload Drive, duyệt ảnh hoặc cập nhật checkbox Sheet; chưa kiểm thử OpenAI Image API, Canva hoặc Cloud thật.

## Đã thực hiện

- Đọc Sheet SnapSave thật, xác định đúng 4 dòng 176, 181, 278, 283; đọc cả 4 Google Docs và danh sách file của 4 folder thông qua Google Drive connector ở bước tiếp nhận.
- Xác nhận các ô Link Doc/Hình sử dụng smart chip và 7 ảnh hiện có là PNG. Không thay đổi ảnh hoặc checkbox.
- Chạy bộ kiểm thử Python cho pipeline, parser smart chip, Docs tabs/bảng, WebP, phiên bản, checksum, duyệt, ngân sách đồng thời, retry 429, timeout chưa rõ kết quả, phục hồi lease/outbox, chống CSRF và worker từ chối request không xác thực.
- Chạy `ruff` và kiểm tra cú pháp JavaScript.
- Lượt kiểm tra local cuối trước khi upload: `28 passed`, tổng coverage 67%, lint đạt; cú pháp Bash/JavaScript đạt. Có một cảnh báo deprecation từ Starlette TestClient sử dụng httpx; không có test lỗi. Chưa đo coverage bằng API Cloud thật.
- Chạy FastAPI local tại 127.0.0.1:8787, mở dashboard trong Chrome, kiểm tra chuyển màn hình, lưu cấu hình và thông báo thiếu quyền/secret. Không thấy lỗi JavaScript trong lượt kiểm tra này.
- CI GitHub trên Linux đã cài dependencies, chạy lint/tests/Bash và build Docker thành công. Kiểm tra startup container được bổ sung vào workflow; xem kết quả run của commit hiện tại trước khi nghiệm thu.
- `scripts.preflight` xác nhận chưa có ADC hoặc secret dùng được của ứng dụng trong môi trường hiện tại.
- Bổ sung kiểm thử cho chế độ tự quét: mặc định tắt, thiếu ngân sách/secret, lọc trạng thái bài, phạm vi thử/toàn bộ, chống trùng, cursor, lỗi từng dòng, lease đồng thời, scheduler và local worker. Có kiểm thử một ô Link Doc lỗi không chặn bài tiếp theo. Lượt local sau thay đổi đạt 41/41 ca; API thật vẫn chưa được cấu hình.

## Local + ChatGPT

49 tests đạt trên Windows: có DPAPI thật, luồng/quét bài không gọi OpenAI, nhập ảnh không ghi đè, chặn ảnh trùng giữa các ô, file ảnh hỏng, bản nháp không khớp nguồn Google và duyệt đầy đủ trước khi Check hình. Lint/JavaScript đạt. Pipeline Google trong tests vẫn giả lập; đây không phải bằng chứng upload Drive.

Ngày 14/12/2026 đã tạo 11 ảnh thực tế cho 4 bài bằng công cụ image_gen có sẵn trong cuộc trò chuyện: số lượng 3/2/3/3. Mỗi ảnh là một yêu cầu riêng. Đã nhập qua HTTP của ứng dụng local, mã hóa WebP quality 95 và đọc lại đúng 1200 × 675. 11 phiên bản chưa duyệt, trạng thái awaiting_upload; không upload Drive hoặc thay đổi checkbox. Đây là kiểm thử tạo/nhận ảnh bằng công cụ trong cuộc trò chuyện, không phải OpenAI Image API hoặc Canva API.

## Chưa thực hiện

| Kiểm thử | Trạng thái |
| --- | --- |
| App tự đọc Sheets/Docs/Drive bằng Google OAuth của ứng dụng | Chờ Google OAuth/Secret Manager |
| OpenAI phân tích nội dung và tạo từng ảnh thật | Chờ API key, quyền model và ngân sách |
| Upload WebP thật rồi đọc lại/duyệt trên 4 folder | Chờ pipeline API thực tế |
| Firestore transaction, GCS precondition, Cloud Tasks/OIDC trên Cloud | Chờ Google Cloud ADC và project đã xác định |
| IAP và triển khai Cloud Run | Chờ môi trường Cloud; Docker daemon local chưa chạy, build Docker đã được CI Linux kiểm tra |

Các lớp FakeWorkspace, FakeAI trong tests chỉ mô phỏng. Test sử dụng 4 số dòng không đồng nghĩa đã tạo ảnh thật cho 4 bài. Không dùng báo cáo test giả lập để tích Check hình hoặc tuyên bố production thành công.

## Điều kiện nghiệm thu API

Mỗi bài cần có biên nhận kế hoạch AI, số ảnh do AI chọn, một Image API request riêng cho mỗi ảnh, ảnh WebP đọc được đúng kích thước và chất lượng mã hóa, Drive ID đúng folder và checksum, người duyệt và thời gian duyệt. Chỉ sau bước kiểm tra cuối mới ghi Check hình TRUE. Lưu lỗi thực tế và đối soát hóa đơn/usage trước khi mở rộng số bài.

## Đăng nhập Google trong dashboard

Bổ sung kiểm thử OAuth: URL Google thật có PKCE S256/state/nonce, loopback redirect; token exchange giả lập; cookie browser/state/origin/nonce sai; hết phiên/hủy/thiếu quyền/thiếu refresh token; danh tính chưa xác minh; callback chạy lại; ngắt kết nối trong lúc đổi token; chặn endpoint tùy ý trong client JSON; không trả token hoặc dữ liệu bí mật trong lỗi validation; xóa mã callback khỏi access log; giữ nguyên dữ liệu ảnh. 67 tests Windows đạt sau thay đổi này.

Chưa thể xác nhận đăng nhập Google thật khi chưa tạo OAuth Desktop client và người dùng chưa chấp thuận trên trang Google. Test có token giả lập không thay thế bước này.

## Launcher trên Windows PowerShell 5.1

Sửa lỗi Get-Content -Raw gắn metadata vào chuỗi, làm ConvertTo-Json gửi value thành object và endpoint nhập client trả HTTP 422. Launcher dùng File.ReadAllText để tạo chuỗi .NET thuần. tests/test-start-local.ps1 chạy launcher thật với backend/trình duyệt giả lập, kiểm tra payload UTF-8, chỉ xóa file thiết lập khi lưu thành công, giữ file khi lỗi và dùng lại cấu hình đã lưu. CI có job Windows riêng chạy PowerShell 5.1. Đã gửi cấu hình hợp lệ đến ứng dụng local đang chạy và xác nhận saved=true/client_configured=true; bước chấp thuận tài khoản Google vẫn do người dùng thực hiện.

## Kết quả Google API thực tế sau khi người dùng đăng nhập

Người dùng đã hoàn tất OAuth trên trang Google. Ứng dụng local xác minh tài khoản và lưu khóa mã hóa theo tài khoản Windows đang chạy server. Đã bật Google Docs API còn thiếu trong project thangmaynhanphat. POST /api/preflight thực tế đọc được 59 dòng có Doc từ Sheet SnapSave; đọc được nội dung 4 Docs dòng 176, 181, 278, 283 và xác nhận quyền thêm ảnh vào cả 4 folder. Đây là API của ứng dụng, độc lập với connector của cuộc trò chuyện.

Lượt upload đầu tiên đã tạo một WebP 78352 byte trong folder của dòng 181, tên story-facebook-24-gio-thumbnail-532f32683b28.webp. Connector kiểm tra độc lập xác nhận MIME image/webp, đúng parent folder và SHA-256 khớp ảnh local. Tuy nhiên server 0.3.0 báo lỗi ở bước xác minh metadata và chưa ghi nhận ảnh đã sẵn sàng duyệt. Thử lại sử dụng cùng Drive ID, không tạo file thứ hai. Chưa duyệt ảnh hoặc cập nhật Sheet.

Bản 0.3.1 tách rõ lỗi thùng rác, MIME và folder. Nếu Google bỏ trường parents đối với tài khoản truy cập folder dùng chung, ứng dụng phải tìm đúng Drive ID qua truy vấn giới hạn trong folder đích, duyệt đủ các trang kết quả, rồi vẫn tải và kiểm tra WebP/kích thước/checksum. Parent trả về khác folder đích vẫn bị từ chối. Bổ sung 7 ca kiểm thử về parent có/thiếu, phân trang, không tìm thấy ảnh, sai folder, thùng rác, MIME và checksum; tổng 74 tests Windows đạt. Bản này cần nạp lại trong tiến trình Windows của người dùng trước khi xác nhận upload/đọc lại toàn bộ 11 ảnh thực tế. Không tuyên bố hoàn tất production hoặc kiểm thử OpenAI Image API/Canva/Cloud.
