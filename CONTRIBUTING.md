Contributing to PHÁT TRIỂN THIẾT BỊ PHIÊN DỊCH THỜI GIAN THỰC DỰA TRÊN AI

Cảm ơn bạn đã quan tâm đóng góp! Dưới đây là hướng dẫn ngắn để bắt đầu đóng góp vào dự án.

1. Fork repository và clone về máy của bạn:

```bash
git clone https://github.com/<your-username>/<repo>.git
cd <repo>
```

2. Tạo branch cho tính năng hoặc sửa lỗi của bạn:

```bash
git checkout -b feat/my-feature
```

3. Thiết lập môi trường phát triển (backend):

```bash
cd Model
python3 -m venv env
source env/bin/activate
pip install -r requirements.txt
```

4. Làm thay đổi nhỏ, viết test nếu có thể, chạy local linter/tests.

5. Commit với message rõ ràng theo dạng `type(scope): subject` ví dụ `fix(audio): handle hw device parsing`:

```bash
git add .
git commit -m "feat(playback): support multiple hw devices"
```

6. Push branch lên fork và mở Pull Request (PR) về nhánh `main` của repository gốc.

- Mô tả mục tiêu PR, cách reproduce, tác động và bước test.
- Nếu PR liên quan đến phần cứng (ví dụ mapping card ALSA), mô tả phần cứng bạn dùng.

7. Review & CI

- Nếu dự án có CI, chờ CI chạy. Sửa theo feedback reviewer.

Guidelines (gói gọn)

- Giữ PR nhỏ và cô đọng.
- Viết test cho logic phức tạp (audio routing, parsing device strings, v.v.).
- Tránh thay đổi format file lớn không liên quan.

Coding style

- Giữ style Python PEP8 cho code backend; dùng `black`/`ruff` nếu có config.
- Giữ style C/CMake như repository hiện có khi chỉnh UI.

Reporting bugs

- Mô tả môi trường: OS, phiên bản Python, thiết bị USB (vd. `aplay -l` output), `audio_config.json` hiện tại.
- Đính kèm logs (từ `/logs` endpoint hoặc `journalctl -u rasp-backend.service`).

Thêm tài liệu

- Nếu bạn thêm tính năng lớn, bổ sung hướng dẫn cài đặt/sử dụng vào `Model/README.md` hoặc `lv_port_linux/SETUP.md` và đề cập file trong PR.

Cám ơn bạn — mọi đóng góp đều được hoan nghênh!