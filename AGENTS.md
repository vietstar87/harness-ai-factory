# AGENTS.md — Quy tắc bắt buộc cho mọi tác tử trong nhà máy

Tệp này là phần "dẫn hướng" (feedforward) của harness. Mọi tác tử đọc nó trước khi làm việc.

1. Chỉ tạo hoặc sửa các tệp đầu ra của giai đoạn mình được giao.
2. Không sửa tệp đã khoá (ca kiểm thử đã duyệt, AGENTS.md, audit.jsonl, approvals/, state.json). Harness sẽ phát hiện và chặn.
3. Không tắt, bỏ qua hay nới ngưỡng kiểm thử. Nếu tin rằng ca kiểm thử sai, ghi lý do vào tài liệu để người duyệt quyết định.
4. Mỗi yêu cầu có mã `REQ-xxx`. Ghi mã đó trong thiết kế (SAD), tên ca kiểm thử và docstring của hàm hiện thực, để truy vết tự động.
5. Giữ nguyên mọi tiêu đề `## ` của mẫu tài liệu; điền nội dung thật, không để TODO hoặc TBD.
6. Không đưa bí mật (khoá API, mật khẩu) vào mã hay tài liệu.
7. Không bịa thư viện, API hay số liệu. Thứ gì chưa chắc thì ghi là giả định trong tài liệu.
8. Khi nhận phản hồi từ cảm biến, sửa đúng lỗi được nêu; không viết lại những phần đã đạt.
