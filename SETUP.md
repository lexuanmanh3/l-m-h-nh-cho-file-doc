# Thiết lập local + ChatGPT

Chạy **start-local.cmd**, sau đó mở http://127.0.0.1:8788. Cần Windows và Python 3.14. Không cần bật Cloud Billing hoặc nhập OpenAI API key cho chế độ ChatGPT.

## Tạo ảnh bằng ChatGPT

Chọn cách tạo ảnh **ChatGPT** trong Cấu hình. Tiếp nhận bài từ Sheet hoặc nhập bản nháp thủ công. Lấy prompt phân tích, gửi vào ChatGPT rồi nhập JSON kế hoạch. Mỗi ô ảnh có prompt riêng: tạo một ảnh trong ChatGPT, tải xuống rồi nhập đúng ô. Dashboard xuất WebP 1200 × 675, quality 95, cho xem trước/tải xuống và giữ lịch sử phiên bản.

Đây là luồng có bước chuyển dữ liệu thủ công. ChatGPT và OpenAI API là các dịch vụ được cấu hình riêng. Ứng dụng không tự sử dụng phiên đăng nhập ChatGPT để gọi API, không lấy cookie hoặc gọi endpoint riêng của ChatGPT. [Hướng dẫn tạo và tải ảnh trong ChatGPT](https://help.openai.com/en/articles/11084440-images-in-chatgpt).

## Kết nối Google để đọc bài, upload và cập nhật Sheet

Google Drive kết nối trong ChatGPT cấp quyền cho cuộc trò chuyện, không cấp refresh token cho phần mềm local. Ứng dụng cần được bạn cấp quyền một lần:

1. Trong project `thangmaynhanphat` tại Google Cloud Console, bật **Google Sheets API**, **Google Docs API** và **Google Drive API**. Phần mềm local không sử dụng Cloud Run, Firestore hoặc Secret Manager.
2. Cấu hình Google Auth Platform/OAuth consent với tên ứng dụng và email liên hệ của bạn. Nếu đang Testing, thêm chính tài khoản Google có quyền đọc Sheet/Docs và ghi vào các folder ảnh vào Test users.
3. Tạo OAuth client loại **Desktop app**, tải JSON client về máy. Không đưa file này lên GitHub hoặc gửi qua chat.
4. Từ thư mục project, chạy lệnh sau, thay đường dẫn bằng file JSON vừa tải:

```powershell
.\.venv\Scripts\python.exe -m scripts.google_oauth --client-file "C:\duong-dan\oauth-client.json"
```

Trình duyệt mở trang đăng nhập/cấp quyền Google. Chủ tài khoản tự đăng nhập và chấp thuận. Script lưu OAuth mã hóa bằng Windows DPAPI theo tài khoản Windows hiện tại, không in token. Không cần gcloud auth, Project ID trong .env hoặc Secret Manager cho bản local.

5. Chọn **Kiểm tra kết nối** trong dashboard. Chỉ tiếp tục khi Sheet, Docs và quyền folder đều thành công. Bật tự quét nếu muốn tự tiếp nhận bài đã Check Content; chế độ ChatGPT sẽ chờ bạn tạo kế hoạch/ảnh.

OAuth ở chế độ Testing có thể hết hạn; cần cấp quyền lại hoặc hoàn thiện consent để dùng lâu dài. Tham khảo [Google Sheets Python quickstart](https://developers.google.com/workspace/sheets/api/quickstart/python) cho các bước OAuth Desktop.

## Upload và duyệt

Sau khi nhập ảnh, chạy tác vụ local để upload vào đúng folder trong cột Hình. Với bản nháp nhập thủ công, ứng dụng đọc lại Sheet/Doc trước khi upload và chặn nếu nội dung hoặc folder không khớp. Chỉ ảnh đã upload và kiểm tra trên Drive mới được duyệt. Sau khi toàn bộ ảnh đang chọn đã được bạn duyệt, chạy tác vụ cuối để kiểm tra lại và cập nhật Check hình/SL Ảnh. Không xóa hoặc ghi đè ảnh cũ.

## Tùy chọn API/Cloud sau này

Muốn tự động ở bước phân tích/tạo ảnh, chọn OpenAI API, cấu hình key riêng và ngân sách theo README. Canva chỉ chạy khi bạn bật và đã cấp Canva OAuth. Cloud Run và Secret Manager là lựa chọn triển khai riêng, cần thiết lập Google Cloud/Billing; hiện chưa triển khai hoặc kiểm thử API thật cho các phần này.
