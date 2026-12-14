# Thiết lập local + ChatGPT

Chạy **start-local.cmd**, sau đó mở http://127.0.0.1:8788. Cần Windows và Python 3.14. Không cần bật Cloud Billing hoặc nhập OpenAI API key cho chế độ ChatGPT.

## Chọn Sheet và AI

Mở **Cài đặt**, dán link Google Sheet hoặc ID và bấm **Lấy tab & cột**. Chọn tab, cột link Doc, cột folder ảnh, cột check hoàn tất và cách tạo ảnh, rồi bấm **Lưu cấu hình**. Các lựa chọn cột hiển thị chữ cái và tiêu đề lấy từ Sheet thật. Trong **Tùy chọn thêm**, chọn cột duyệt nội dung và cột số lượng ảnh nếu cần; chọn **Không dùng** để bỏ các cột tùy chọn này. Với chế độ OpenAI API, nhập key trong phần AI và đặt giới hạn chi phí trước khi chạy. Cấu hình mới áp dụng cho các bài tiếp nhận sau khi lưu.

## Tạo ảnh bằng ChatGPT

Chọn cách tạo ảnh **ChatGPT** trong Cấu hình. Tiếp nhận bài từ Sheet hoặc nhập bản nháp thủ công. Lấy prompt phân tích, gửi vào ChatGPT rồi nhập JSON kế hoạch. Mỗi ô ảnh có prompt riêng: tạo một ảnh trong ChatGPT, tải xuống rồi nhập đúng ô. Dashboard xuất WebP 1200 × 675, quality 95, cho xem trước/tải xuống và giữ lịch sử phiên bản.

Đây là luồng có bước chuyển dữ liệu thủ công. ChatGPT và OpenAI API là các dịch vụ được cấu hình riêng. Ứng dụng không tự sử dụng phiên đăng nhập ChatGPT để gọi API, không lấy cookie hoặc gọi endpoint riêng của ChatGPT. [Hướng dẫn tạo và tải ảnh trong ChatGPT](https://help.openai.com/en/articles/11084440-images-in-chatgpt).

## Kết nối Google để đọc bài, upload và cập nhật Sheet

Google Drive kết nối trong ChatGPT cấp quyền cho cuộc trò chuyện, không cấp refresh token cho phần mềm local. Ứng dụng cần được bạn cấp quyền một lần:

1. Trong project `thangmaynhanphat` tại Google Cloud Console, bật **Google Sheets API**, **Google Docs API** và **Google Drive API**. Phần mềm local không sử dụng Cloud Run, Firestore hoặc Secret Manager.
2. Cấu hình Google Auth Platform/OAuth consent với tên ứng dụng và email liên hệ của bạn. Nếu đang Testing, thêm chính tài khoản Google có quyền đọc Sheet/Docs và ghi vào các folder ảnh vào Test users.
3. Tạo OAuth client loại **Desktop app**, tải JSON client về máy. Không đưa file này lên GitHub hoặc gửi qua chat.
4. Trong dashboard, mở **Cấu hình & API → Đăng nhập bằng Google → Thiết lập đăng nhập lần đầu**. Chọn file JSON OAuth Desktop client vừa tải và bấm **Lưu cấu hình đăng nhập**. Chỉ làm bước này một lần. Không cần tự lấy refresh token hoặc nhập Google OAuth JSON thủ công.
5. Bấm **Đăng nhập Google** ở đầu trang hoặc trong mục tài khoản. Chọn tài khoản trên trang Google và chấp thuận quyền Sheets, Docs, Drive cùng thông tin tài khoản. Luồng sẽ quay về dashboard, hiển thị email đã xác minh. Không nhập mật khẩu Google vào dashboard.
6. Chọn **Kiểm tra ngay**. Đăng nhập thành công chỉ xác nhận tài khoản; vẫn cần kiểm tra quyền truy cập Sheet/Docs/folder và các API đã được bật. Chỉ sau đó mới tiếp nhận bài hoặc upload.

Ứng dụng sử dụng OAuth code flow với PKCE, state gắn với cookie trình duyệt và nonce OpenID. Refresh token và cấu hình client được mã hóa bằng Windows DPAPI. Không lưu token trong localStorage, không đưa mã callback vào access log. Sau khi tắt/bật ứng dụng, vẫn giữ kết nối đã lưu. Nút **Ngắt kết nối trên máy** tắt tự quét và ngắt credential đang dùng tại máy; không xóa ảnh/tiến độ hoặc tự thu hồi mọi quyền ở tài khoản Google.

Nếu cần dùng CLI thay cho dashboard, vẫn có thể chạy `python -m scripts.google_oauth --client-file <file-json>` từ môi trường đã cài. Không cần gcloud auth, Secret Manager hoặc Project ID trong .env cho bản local.

OAuth ở chế độ Testing có thể hết hạn; cần cấp quyền lại hoặc hoàn thiện consent để dùng lâu dài. Tham khảo [Google Sheets Python quickstart](https://developers.google.com/workspace/sheets/api/quickstart/python) cho các bước OAuth Desktop.

## Upload và duyệt

Sau khi nhập ảnh, chạy tác vụ local để upload vào đúng folder trong cột Hình. Với bản nháp nhập thủ công, ứng dụng đọc lại Sheet/Doc trước khi upload và chặn nếu nội dung hoặc folder không khớp. Chỉ ảnh đã upload và kiểm tra trên Drive mới được duyệt. Sau khi toàn bộ ảnh đang chọn đã được bạn duyệt, chạy tác vụ cuối để kiểm tra lại và cập nhật Check hình/SL Ảnh. Không xóa hoặc ghi đè ảnh cũ.

## Tùy chọn API/Cloud sau này

Muốn tự động ở bước phân tích/tạo ảnh, chọn OpenAI API, cấu hình key riêng và ngân sách theo README. Canva chỉ chạy khi bạn bật và đã cấp Canva OAuth. Cloud Run và Secret Manager là lựa chọn triển khai riêng, cần thiết lập Google Cloud/Billing; hiện chưa triển khai hoặc kiểm thử API thật cho các phần này.
