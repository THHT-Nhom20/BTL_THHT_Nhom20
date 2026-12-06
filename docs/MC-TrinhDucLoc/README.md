# Minh chứng Kiểm thử Thực nghiệm trên MySQL 8.4.9 — Trịnh Đức Lộc (TV3)

- **Thành viên thực hiện**: Trịnh Đức Lộc (TV3 — LMS Consumer, Data Quality & Verification Lead)
- **Thời điểm thực nghiệm**: `06/12/2026`
- **Hệ quản trị CSDL**: **MySQL Server 8.4.9** (cài đặt native trên Windows, 3 CSDL tách biệt `academic_db`, `lms_db`, `sync_db` với 3 tài khoản phân quyền cô lập)
- **Cổng chạy thực nghiệm**: Academic `:8101`, LMS `:8102`, Sync Middleware + Dashboard `:8103` *(cấu hình qua `.env` cục bộ do dải cổng `7928–8027` nằm trong danh sách Windows Hyper-V/WSL excluded port range trên máy thực nghiệm)*.

---

## 1. Danh mục Tệp Minh chứng (`docs/MC-TrinhDucLoc/`)

| STT | Tên tệp | Nội dung minh chứng |
| :-: | --- | --- |
| 1 | `01_mysql_isolation_and_seed.png` | Phiên bản MySQL `8.4.9`, `SHOW DATABASES`, `SHOW GRANTS` cho 3 user cô lập, lỗi từ chối truy vấn chéo `ERROR 1142 (42000)` và nạp dữ liệu `seed_data.py --mode clean` (12/12 SV) |
| 2 | `02_dashboard_health_before_sync.png` | Trạng thái ban đầu trên Dashboard: 3 dịch vụ `UP`, 12/12 sinh viên `SYNCED` |
| 3 | `03_scenario1_data_silo_out_of_sync.png` | **Kịch bản 1 (Data Silo)**: Đổi email `SV001` trên Academic thành `sv1.new@gmail.com` → Dashboard đánh dấu `OUT_OF_SYNC` |
| 4 | `04_scenario2_after_sync_success_logs.png` | **Kịch bản 2 (Đồng bộ 1 chiều)**: Chạy `POST /api/v1/sync/all` → 12/12 `SYNCED`, bảng `sync_logs` ghi nhận `UPDATE` / `SUCCESS` |
| 5 | `05_scenario3_idempotent_resync.png` | **Kịch bản 3 (Tính lũy đẳng)**: Chạy lại `sync/all` lần 2 → `12 UNCHANGED` (`NOOP`), tổng SV trên `lms_db` giữ nguyên `12` |
| 6 | `06_scenario4_lms_down_503_failed.png` | **Kịch bản 4a (`LMS` tạm ngừng)**: Tắt `LMS :8102` sau khi đổi email `SV002` → `503 TARGET_UNAVAILABLE` trong `1.85 s`, badge `LMS` báo `DOWN`, log ghi `FAILED` |
| 7 | `07_scenario4_lms_recovery_success.png` | **Kịch bản 4b (Phục hồi `LMS`)**: Bật lại `LMS :8102`, chạy đồng bộ `SV002` → `200 SUCCESS`, 12/12 `SYNCED` |
| 8 | `08_scenario5_invalid_data_422_rejected.png` | **Kịch bản 5 (Dữ liệu không hợp lệ)**: Gửi `email-khong-hop-le` cho `SV003` vào `/api/v1/sync/custom` → `422 REJECTED` (`INVALID_DATA`), `lms_modified: false`, email hợp lệ `sv3@gmail.com` trên `lms_db` giữ nguyên |
| 9 | `09_mysql_tables_and_pytest_evidence.png` | Truy vấn trực tiếp 4 bảng MySQL (`academic_db.students`, `lms_db.lms_students`, `sync_db.sync_runs`, `sync_db.sync_logs`) + kết quả `pytest -v` (`49 passed`) |
| 10 | `10_raw_execution_logs.txt` | Toàn bộ log nguyên văn từ MySQL CLI, JSON response + thời gian phản hồi thực đo cho 5 kịch bản và output `pytest -v` |

---

## 2. Tóm tắt Số liệu Thực nghiệm (Đo trực tiếp trên MySQL 8.4.9)

| Kịch bản / Kiểm thử | Kết quả HTTP & Độ trễ đo được | Ghi nhận trong `sync_db` (`sync_runs` / `sync_logs`) | Trạng thái |
| --- | --- | --- | :-: |
| **KB1 — Tạo Data Silo (`SV001`)** | `PUT /api/v1/students/SV001/email` → `200 OK` (`385.41 ms`); `/compare` báo `out_of_sync: 1` | `SV001` lệch: `sv1.new@gmail.com` (Academic) vs `sv1@gmail.com` (LMS) | ĐẠT |
| **KB2 — Đồng bộ `Academic → LMS`** | `POST /api/v1/sync/all` → `200 OK` (`1056.80 ms`), `success: 1`, `unchanged: 11` | `run_id: 0d99effb...`, log `id=1`: `SV001 \| UPDATE \| SUCCESS` | ĐẠT |
| **KB3 — Lũy đẳng lần 2** | `POST /api/v1/sync/all` → `200 OK` (`967.62 ms`), `success: 0`, `unchanged: 12` | `run_id: d1fc2700...`, 12/12 log `NOOP \| UNCHANGED`, tổng `lms_db = 12` | ĐẠT |
| **KB4a — `LMS` tắt (`503`)** | `POST /api/v1/sync/students/SV002` → `503` (`1846.97 ms`), `TARGET_UNAVAILABLE` | `run_id: 507bcb58...`, log `id=25`: `SV002 \| ERROR \| FAILED` | ĐẠT |
| **KB4b — Bật lại `LMS` & Phục hồi** | `POST /api/v1/sync/students/SV002` → `200 OK` (`883.72 ms`), `success: 1` | `run_id: fa83a818...`, log `id=26`: `SV002 \| UPDATE \| SUCCESS` | ĐẠT |
| **KB5 — Dữ liệu sai (`422`)** | `POST /api/v1/sync/custom` → `422` (`lms_modified: false`); `SV003` giữ nguyên `sv3@gmail.com` | `run_id: 2c35bfe0...`, log `id=27`: `SV003 \| VALIDATE \| REJECTED \| INVALID_DATA` | ĐẠT |
| **Kiểm thử tự động `pytest -v`** | `49 passed in 3.62s` (`test_academic.py`: 18, `test_lms.py`: 11, `test_sync_e2e.py`: 20) | Cô lập SQLite 3 DB, không đụng dữ liệu MySQL demo | ĐẠT |
