# Minh chứng Kiểm thử Thực nghiệm trên MySQL 8.4.9 — Lê Trần Nam Khánh (TV2)

- **Thành viên thực hiện**: Lê Trần Nam Khánh (TV2 — Academic Owner, CSDL & Lý thuyết)
- **Thời điểm thực nghiệm**: `06/12/2026`
- **Hệ quản trị CSDL**: **MySQL Server 8.4.9** (cài đặt native trên Windows, 3 CSDL tách biệt `academic_db`, `lms_db`, `sync_db` với 3 tài khoản phân quyền cô lập `academic_user`, `lms_user`, `sync_user`)
- **Cổng chạy thực nghiệm**: Academic `:8001`, LMS `:8002`, Sync Middleware + Demo Dashboard `:8003`

---

## 1. Danh mục Tệp Minh chứng (`docs/MC-LeTranNamKhanh/`)

| STT | Tên tệp | Nội dung minh chứng |
| :-: | --- | --- |
| 1 | `01_mysql_isolation_and_seed.png` | Phiên bản MySQL `8.4.9`, `SHOW DATABASES`, `SHOW GRANTS` cho 3 user cô lập, lỗi từ chối truy vấn chéo `ERROR 1142` (`academic_user` → `lms_db.lms_students`) và nạp dữ liệu `seed_data.py --mode clean` (12/12 SV) |
| 2 | `02_dashboard_health_before_sync.png` | Trạng thái ban đầu trên Dashboard (`http://localhost:8003`): 3 dịch vụ `UP`, 12/12 sinh viên `SYNCED` |
| 3 | `03_scenario1_data_silo_out_of_sync.png` | **Kịch bản 1 (Data Silo)**: Đổi email `SV001` trên Academic thành `sv1.new@gmail.com` → Dashboard đánh dấu `OUT_OF_SYNC` (`11 SYNCED`, `1 OUT_OF_SYNC`) |
| 4 | `04_scenario2_after_sync_success_logs.png` | **Kịch bản 2 (Đồng bộ 1 chiều `Academic → LMS`)**: Chạy `POST /api/v1/sync/all` → 12/12 `SYNCED`, bảng `sync_logs` ghi nhận `SV001 \| UPDATE \| sv1@gmail.com → sv1.new@gmail.com \| SUCCESS` |
| 5 | `05_scenario3_idempotent_resync.png` | **Kịch bản 3 (Tính lũy đẳng / Idempotency)**: Chạy lại `Sync All` lần 2 → `HTTP 200 · LŨY ĐẲNG (NOOP)`, `SUCCESS: 0`, `UNCHANGED: 12`, tổng SV trên `lms_db` giữ nguyên `12` |
| 6 | `06_scenario4_lms_down_503_failed.png` | **Kịch bản 4a (`LMS` tạm ngừng)**: Tắt `LMS :8002` sau khi đổi email `SV002` thành `sv2.new@gmail.com` → `HTTP 503` (`TARGET_TIMEOUT`), badge `LMS :8002` chuyển `DOWN`, log ghi `FAILED` |
| 7 | `07_scenario4_lms_recovery_success.png` | **Kịch bản 4b (Phục hồi `LMS`)**: Bật lại `LMS :8002`, làm mới và chạy đồng bộ `SV002` → `action=UPDATE, status=SUCCESS`, 3 badge `UP`, 12/12 `SYNCED` |
| 8 | `08_scenario5_invalid_data_422_rejected.png` | **Kịch bản 5 (Dữ liệu không hợp lệ)**: Gửi `email-khong-hop-le` cho `SV003` qua `/api/v1/sync/custom` → `HTTP 422 REJECTED` (`INVALID_DATA`), `lms_modified = false`, email hợp lệ `sv3@gmail.com` trên `lms_db` giữ nguyên |
| 9 | `09_mysql_tables_and_pytest_evidence.png` | Truy vấn trực tiếp 4 bảng MySQL (`academic_db.students`, `lms_db.lms_students`, `sync_db.sync_runs`, `sync_db.sync_logs`) + kết quả `pytest -v` (`49 passed`) |
| 10 | `10_raw_execution_logs.txt` | Toàn bộ log nguyên văn từ kiểm tra cô lập MySQL, trạng thái bảng sau 5 kịch bản và output đầy đủ của `pytest -v` |

---

## 2. Tóm tắt Kết quả Thực nghiệm (Đo trực tiếp trên MySQL 8.4.9)

| Kịch bản / Kiểm thử | Kết quả HTTP & Hành vi quan sát | Ghi nhận trong `sync_db` (`sync_runs` / `sync_logs`) | Trạng thái |
| --- | --- | --- | :-: |
| **KB1 — Tạo Data Silo (`SV001`)** | `PUT /api/v1/students/SV001/email` → `200 OK`; Dashboard báo `out_of_sync: 1` | `SV001` lệch: `sv1.new@gmail.com` (Academic) vs `sv1@gmail.com` (LMS) | ĐẠT |
| **KB2 — Đồng bộ `Academic → LMS`** | `POST /api/v1/sync/all` → `200 OK`, `success: 1`, `unchanged: 11` | `run_id: ae5b4639...`, log `id=1`: `SV001 \| UPDATE \| SUCCESS` | ĐẠT |
| **KB3 — Lũy đẳng lần 2** | `POST /api/v1/sync/all` → `200 OK`, `success: 0`, `unchanged: 12` | `run_id: 2547284f...`, 12/12 log `NOOP \| UNCHANGED`, tổng `lms_db = 12` | ĐẠT |
| **KB4a — `LMS` tắt (`503`)** | `POST /api/v1/sync/students/SV002` → `503` (`TARGET_TIMEOUT`), badge `LMS` báo `DOWN` | `run_id: eeb609ec...`, log `id=26`: `SV002 \| ERROR \| FAILED` | ĐẠT |
| **KB4b — Bật lại `LMS` & Phục hồi** | `POST /api/v1/sync/students/SV002` → `200 OK`, `action=UPDATE, status=SUCCESS` | `run_id: 61938332...`, log `id=27`: `SV002 \| UPDATE \| SUCCESS`, 12/12 `SYNCED` | ĐẠT |
| **KB5 — Dữ liệu sai (`422`)** | `POST /api/v1/sync/custom` → `422` (`lms_modified: false`); `SV003` giữ nguyên `sv3@gmail.com` | `run_id: 4a0485db...`, log `id=25`: `SV003 \| VALIDATE \| REJECTED \| INVALID_DATA` | ĐẠT |
| **Kiểm thử tự động `pytest -v`** | `49 passed` (`test_academic.py`: 18, `test_lms.py`: 11, `test_sync_e2e.py`: 20) | Cô lập SQLite 3 DB, không đụng dữ liệu MySQL demo | ĐẠT |
