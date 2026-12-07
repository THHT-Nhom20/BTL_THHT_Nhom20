# Minh chứng Kiểm thử Tự động E2E & Thực nghiệm trên MySQL — Vũ Văn Tuấn (TV1)

- **Thành viên thực hiện**: Vũ Văn Tuấn (`B24DCCC280`, TV1 — Sync Middleware `:8003`, `sync_db`, Xử lý ngoại lệ `503`/`422` & Kiểm thử E2E)
- **Thời điểm thực nghiệm Dashboard/MySQL**: `06/12/2026` (`20:19–20:31 +07:00`) | **Thu thập raw logs & chạy lại `pytest`**: `07/12/2026`
- **Hệ quản trị CSDL**: **MySQL Server 8.0.44** (cài đặt native trên Windows, 3 CSDL tách biệt `academic_db`, `lms_db`, `sync_db` với 3 tài khoản phân quyền cô lập `academic_user`, `lms_user`, `sync_user`)
- **Cổng chạy thực nghiệm**: Academic `:8001`, LMS `:8002`, Sync Middleware + Demo Dashboard `:8003`

---

## 1. Danh mục Tệp Minh chứng (`docs/MC-VuvanTuan/`)

| STT | Tên tệp | Nội dung minh chứng |
| :-: | --- | --- |
| 1 | `01_pytest_49_pass.png` | Chạy bộ kiểm thử tự động `pytest -v` đạt **49/49 PASS** (18 Academic + 11 LMS + 20 E2E Sync) |
| 2 | `02_seed_demo_drift_mysql.png` | Chạy `scripts/seed_data.py --mode demo-drift` nạp 12 SV vào MySQL và tạo lệch mẫu `drifted=['SV001', 'SV002']` |
| 3 | `03_dashboard_before_sync.png` | **Kịch bản 1 (Data Silo Trước đồng bộ)**: Dashboard (`20:19:22`) hiển thị `10 SYNCED`, `2 OUT_OF_SYNC` (`SV001`, `SV002`) |
| 4 | `04_dashboard_after_sync.png` | **Kịch bản 2 (Đồng bộ 1 chiều `Academic → LMS`)**: `POST /api/v1/sync/all` (`20:22:00`) → `HTTP 200`, `SUCCESS: 2`, `UNCHANGED: 10`, `12/12 SYNCED` (`Run ID: b69b34ce-...`) |
| 5 | `05_compare_table_12_synced.png` | Bảng đối chiếu song song `Academic DB vs LMS DB` sau đồng bộ: toàn bộ `SV001`–`SV012` đạt `SYNCED` |
| 6 | `06_idempotent_resync_noop.png` | **Kịch bản 3 (Tính lũy đẳng / Idempotency)**: Chạy lại `Sync All` lần 2 (`20:24:16`) → `HTTP 200 · LŨY ĐẲNG (NOOP)`, `SUCCESS: 0`, `UNCHANGED: 12` (`Run ID: 182f9226-...`) |
| 7 | `07_error_422_invalid_data_rejected.png` | **Kịch bản 5 (Dữ liệu không hợp lệ)**: Gửi `email-khong-hop-le` cho `SV003` qua `/api/v1/sync/custom` (`20:25:06`) → `HTTP 422 · REJECTED (INVALID_DATA)`, `lms_modified = false` |
| 8 | `08_error_503_lms_down_timeout.png` | **Kịch bản 4a (`LMS` tạm ngừng)**: Đổi email `SV002` sang `sv2.updated@gmail.com` và tắt `LMS :8002` → badge `LMS :8002 — DOWN`, `HTTP 503 · TARGET_TIMEOUT` (`Run ID: c9e578d7-...`) |
| 9 | `09_recovery_and_sync_logs.png` | **Kịch bản 4b (Phục hồi & Audit Logs)**: Bật lại `LMS :8002` (`20:30:51`) → đồng bộ lại thành công `SV002 \| UPDATE \| SUCCESS`, hiển thị cùng log `FAILED (TARGET_TIMEOUT)` trước đó (`69` bản ghi trong `sync_logs`) |
| 10 | `10_raw_execution_logs.txt` | Log nguyên văn kiểm tra cô lập MySQL `8.0.44`, dữ liệu 4 bảng thực tế sau 5 kịch bản và output đầy đủ của `pytest -v` |

---

## 2. Tóm tắt Kết quả Thực nghiệm (MySQL 8.0.44 & `pytest`)

| Kịch bản / Kiểm thử | Kết quả HTTP & Hành vi quan sát | Ghi nhận trong `sync_db` (`sync_runs` / `sync_logs`) | Trạng thái |
| --- | --- | --- | :-: |
| **KB1 — Tạo Data Silo (`SV001`, `SV002`)** | `seed_data.py --mode demo-drift`; Dashboard báo `10 SYNCED`, `2 OUT_OF_SYNC` | `SV001`, `SV002` lệch email giữa `academic_db` và `lms_db` | ĐẠT |
| **KB2 — Đồng bộ `Academic → LMS`** | `POST /api/v1/sync/all` → `HTTP 200`, `SUCCESS: 2`, `UNCHANGED: 10`, `12/12 SYNCED` | `run_id: b69b34ce...`, log `id=21..22` `UPDATE \| SUCCESS`, `id=23..32` `NOOP \| UNCHANGED` | ĐẠT |
| **KB3 — Lũy đẳng lần 2 (`NOOP`)** | `POST /api/v1/sync/all` → `HTTP 200`, `SUCCESS: 0`, `UNCHANGED: 12` | `run_id: 182f9226...`, log `id=33..44` toàn bộ `NOOP \| UNCHANGED` | ĐẠT |
| **KB5 — Dữ liệu sai (`422 REJECTED`)** | `POST /api/v1/sync/custom` (`SV003`) → `HTTP 422 INVALID_DATA`, `lms_modified = false` | `run_id: a82de7bd...`, log `id=45`: `SV003 \| VALIDATE \| REJECTED` | ĐẠT |
| **KB4a — `LMS` tắt (`503 TARGET_TIMEOUT`)** | Đổi email `SV002` + tắt `:8002` → badge `LMS DOWN`, `HTTP 503` (fail-fast) | `run_id: c9e578d7...`, log `id=46..57`: `ERROR \| FAILED \| TARGET_TIMEOUT` | ĐẠT |
| **KB4b — Bật lại `LMS` & Phục hồi** | Bật `:8002`, chạy lại `Sync All` → `SV002` cập nhật `sv2.updated@gmail.com` | `run_id: c59e0928...`, log `id=59`: `SV002 \| UPDATE \| SUCCESS`, `12/12 SYNCED` | ĐẠT |
| **Kiểm thử tự động `pytest -v`** | `49 passed in 2.29s` (`test_academic.py`: 18, `test_lms.py`: 11, `test_sync_e2e.py`: 20) | Cô lập SQLite 3 DB, không đụng dữ liệu MySQL demo | ĐẠT |
