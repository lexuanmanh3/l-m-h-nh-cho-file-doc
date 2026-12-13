# Thiết lập lần đầu

Ứng dụng chưa thể tạo ảnh thật khi chưa có Google Cloud và OpenAI API. Các bước dưới đây cần chủ tài khoản tự đăng nhập, xác nhận quyền và thiết lập thanh toán. Không gửi API key hoặc thông tin thẻ qua chat.

## 1. Google Cloud

Mở [Google Cloud Console](https://console.cloud.google.com/), đăng nhập tài khoản của bạn và tạo/chọn project. Ghi lại **Project ID**. Project ID có thể chia sẻ để cấu hình; nó không phải API key hoặc client secret.

Tạo tài khoản Cloud Billing và liên kết với project theo [hướng dẫn chính thức](https://docs.cloud.google.com/billing/docs/how-to/create-billing-account). Nếu đã có billing account, [bật billing cho project](https://docs.cloud.google.com/billing/docs/how-to/modify-project). Chủ tài khoản tự nhập phương thức thanh toán và xác nhận các bước có chi phí. Đặt ngân sách/cảnh báo Cloud Billing phù hợp.

Sau bước này mới chạy `deploy/cloudrun.sh` theo README, cấu hình OAuth của Google cho Sheet/Docs/Drive và lưu refresh token qua Secret Manager. Việc kết nối Google Drive trong ChatGPT không tự cấp credential cho ứng dụng riêng này.

## 2. OpenAI API

Mở [API Platform](https://platform.openai.com/), đăng nhập, tạo/chọn project API và thiết lập [API billing](https://help.openai.com/en/articles/9039756-managing-billing-for-chatgpt-and-the-api-platform). Billing API được quản lý riêng với gói ChatGPT. Nếu tài khoản có ưu đãi API credits, kiểm tra số dư trong đúng API organization; không tự coi gói ChatGPT là quyền gọi API miễn phí.

Tạo key theo [hướng dẫn API key chính thức](https://help.openai.com/en/articles/4936850-where-do-i-find-my-openai-api-key). Không gửi key qua chat hoặc commit vào GitHub. Nhập key trực tiếp ở dashboard được bảo vệ, chọn OpenAI và Lưu vào Secret Manager. Cấu hình ngân sách và mức dự phòng theo model đã chọn.

## 3. Chạy thử có kiểm soát

Canva có thể để tắt trong lượt đầu. Sau khi cấu hình Google/OpenAI và kiểm tra kết nối, bật tự động cho 4 bài thử, quét ngay, kiểm tra ảnh và duyệt từng ảnh. Không bật phạm vi tất cả bài trước khi pipeline thật được xác nhận.

Việc thiết lập thanh toán có thể làm phát sinh chi phí Cloud hoặc API. Lượt kiểm thử bằng giả lập hoặc CI thành công không thay thế kiểm thử tạo ảnh thật.
