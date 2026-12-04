# BTL Nhập môn Tích hợp Hệ thống – Chủ đề 01
## Tích hợp & Đồng bộ Dữ liệu Sinh viên giữa Academic và LMS (Khắc phục Data Silos)

Kho lưu trữ chứa **mã nguồn, tệp cấu hình, kịch bản khởi tạo CSDL và bộ dữ liệu giả lập** cho mô hình tích hợp 3 dịch vụ độc lập (`Academic :8001`, `LMS :8002`, `Sync Middleware :8003`) sử dụng **3 cơ sở dữ liệu MySQL riêng biệt** (`academic_db`, `lms_db`, `sync_db`).

## Cấu trúc Thư mục Dự án

```text
BTL_THHT_Nhom20/
├── README.md                  # Tài liệu tổng quan & hướng dẫn chạy demo
├── .gitignore                 # Loại bỏ .venv, .env, cache & tệp tạm
├── requirements.txt           # Danh sách thư viện Python của dự án
├── .env.example               # Mẫu cấu hình kết nối 3 CSDL độc lập & URL dịch vụ
├── data/                      # Dữ liệu sinh viên giả lập
├── scripts/                   # Kịch bản khởi tạo 3 CSDL MySQL độc lập & nạp dữ liệu mẫu
├── shared/                    # Hàm chuẩn hóa & kiểm tra dữ liệu dùng chung
├── services/
│   ├── academic/              # Academic Service (:8001) — Nguồn gốc <-> academic_db
│   ├── lms/                   # LMS Service (:8002) — Hệ thống đích <-> lms_db
│   └── sync/                  # Sync Service (:8003) — Trung gian đồng bộ <-> sync_db (+ Dashboard)
├── postman/                   # Bộ Postman Collection & Environment kiểm thử 5 kịch bản
├── tests/                     # Bộ kiểm thử tự động pytest (Academic, LMS, Sync E2E)
└── docs/                      # Sơ đồ kiến trúc, minh chứng kiểm thử & tài liệu báo cáo
```

## Khởi tạo Cơ sở dữ liệu MySQL (3 DB Độc lập)

```powershell
Get-Content scripts/init_databases.sql -Raw | mysql -u root -p
```

*(Hoặc trên CMD / Bash: `mysql -u root -p < scripts/init_databases.sql`)*

Lệnh trên tạo 3 cơ sở dữ liệu tách biệt và 3 tài khoản MySQL phân quyền cô lập (True Silo Isolation):

| Dịch vụ | CSDL | Tài khoản MySQL | Cổng mặc định |
| --- | --- | --- | :---: |
| **Academic Service** (Nguồn thẩm quyền) | `academic_db` | `academic_user` | `:8001` |
| **LMS Service** (Hệ thống đích) | `lms_db` | `lms_user` | `:8002` |
| **Sync Middleware + Dashboard** | `sync_db` | `sync_user` | `:8003` |

---

## Cài đặt Môi trường & Nạp Dữ liệu Giả lập

### 1. Yêu cầu tiên quyết
- **Python 3.11+** (khuyến nghị 3.11 hoặc 3.12)
- **MySQL Server 8.0+**
- **Postman** (khuyến nghị để chạy bộ kiểm thử hợp đồng và xuất minh chứng)

### 2. Tạo môi trường ảo Python & cấu hình `.env`

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

*(Kiểm tra lại chuỗi kết nối `ACADEMIC_DATABASE_URL`, `LMS_DATABASE_URL`, `SYNC_DATABASE_URL` trong `.env` nếu mật khẩu hoặc cổng MySQL trên máy khác mặc định `3306`.)*

### 3. Nạp & đặt lại dữ liệu giả lập (12 sinh viên `SV001`–`SV012`)

Dữ liệu nguồn nằm tại `data/seed_students.json` (`sv1@gmail.com`–`sv12@gmail.com`, mã lớp `B24DCCC001`–`B24DCCC012`, 0% dữ liệu cá nhân thật).

```powershell
# Chế độ clean: nạp 12 sinh viên khớp hoàn toàn giữa academic_db và lms_db
python scripts/seed_data.py --mode clean

# Chế độ demo-drift: tạo sẵn 2 bản ghi lệch email (SV001 -> sv1.new@gmail.com, SV002 -> sv2.new@gmail.com)
python scripts/seed_data.py --mode demo-drift
```

---

## Khởi chạy 3 Dịch vụ Độc lập

Mở **3 cửa sổ terminal riêng biệt** (đều kích hoạt `.venv`) để mô phỏng 3 dịch vụ tách biệt hoàn toàn:

1. **Terminal 1 — Academic Service (`:8001`, kết nối `academic_db`)**:
   ```powershell
   uvicorn services.academic.main:app --host 127.0.0.1 --port 8001 --reload
   ```
2. **Terminal 2 — LMS Service (`:8002`, kết nối `lms_db`)**:
   ```powershell
   uvicorn services.lms.main:app --host 127.0.0.1 --port 8002 --reload
   ```
3. **Terminal 3 — Sync Middleware & Demo Dashboard (`:8003`, kết nối `sync_db`)**:
   ```powershell
   uvicorn services.sync.main:app --host 127.0.0.1 --port 8003 --reload
   ```

**Truy cập nhanh trên trình duyệt:**
- **Demo Dashboard đối chiếu trực quan**: `http://localhost:8003`
- **Swagger UI từng dịch vụ**:
  - Academic: `http://localhost:8001/docs`
  - LMS: `http://localhost:8002/docs`
  - Sync Middleware: `http://localhost:8003/docs`

---

## Hướng dẫn Chạy 5 Kịch bản Demo & Kiểm chứng End-to-End

Trước khi chạy từ đầu, đặt lại dữ liệu sạch bằng `python scripts/seed_data.py --mode clean`. Có thể thực hiện toàn bộ qua **Demo Dashboard (`http://localhost:8003`)** hoặc qua **Postman**.

1. **Kịch bản 1 — Tạo tình huống Data Silo (Trước đồng bộ)**:
   - Gọi `GET http://localhost:8003/api/v1/compare` → `synced: 12`, `out_of_sync: 0`.
   - Đổi email cho `SV001` trên Academic: `PUT http://localhost:8001/api/v1/students/SV001/email` với body `{"email": "sv1.new@gmail.com"}`.
   - Kiểm tra lại `GET http://localhost:8003/api/v1/compare` (hoặc nhìn Dashboard) → `SV001` chuyển sang nhãn **`OUT_OF_SYNC`** (`academic_email` mới, `lms_email` cũ).
2. **Kịch bản 2 — Đồng bộ một chiều `Academic → LMS` & Kiểm tra Nhật ký**:
   - Kích hoạt đồng bộ: `POST http://localhost:8003/api/v1/sync/all` (body `{"triggered_by": "operator"}`).
   - Kiểm tra lại `GET http://localhost:8003/api/v1/compare` → `synced: 12`, `out_of_sync: 0`.
   - Tra cứu `GET http://localhost:8003/api/v1/sync/logs?student_id=SV001` → có bản ghi `action: "UPDATE"`, `status: "SUCCESS"`, đầy đủ `old_email`, `new_email`, `timestamp`.
3. **Kịch bản 3 — Kiểm chứng Tính lũy đẳng (Idempotency)**:
   - Gọi lại `POST http://localhost:8003/api/v1/sync/all` lần thứ 2 ngay lập tức.
   - Kết quả kỳ vọng: `unchanged_count: 12`, `success_count: 0`; tổng sinh viên trên LMS vẫn là `12`, toàn bộ log lượt này mang trạng thái `NOOP` / `UNCHANGED` (không tạo bản ghi trùng).
4. **Kịch bản 4 — Lỗi hệ thống đích `LMS` không sẵn sàng & Phục hồi**:
   - Đổi email cho `SV002` trên Academic (`PUT http://localhost:8001/api/v1/students/SV002/email`), sau đó tắt **Terminal 2** (`lms_service :8002`, nhấn `Ctrl+C`).
   - Gọi `POST http://localhost:8003/api/v1/sync/students/SV002` → nhận HTTP `503` với `error_code: "TARGET_UNAVAILABLE"` dưới 5 giây; tra `GET http://localhost:8003/api/v1/sync/logs?status=FAILED` có bản ghi lỗi chi tiết.
   - Khởi động lại Terminal 2 (`:8002`) và gọi lại `POST http://localhost:8003/api/v1/sync/students/SV002` → phục hồi `SUCCESS`, `SV002` trở về `SYNCED`.
5. **Kịch bản 5 — Phòng vệ Dữ liệu Không hợp lệ (`422 REJECTED`)**:
   - Gửi payload sai định dạng tới `POST http://localhost:8003/api/v1/sync/custom`:
     ```json
     {
       "student_id": "SV003",
       "full_name": "Nguyễn Sinh Viên 3",
       "email": "email-khong-hop-le",
       "class_code": "B24DCCC003",
       "status": "ACTIVE",
       "triggered_by": "operator"
     }
     ```
   - Kết quả kỳ vọng: HTTP `422`, `status: "REJECTED"`, `error_code: "INVALID_DATA"`, `lms_modified: false`; dữ liệu hợp lệ của `SV003` trên LMS được bảo toàn nguyên vẹn và có bản ghi `REJECTED` trong `sync_logs`.

---

## Kiểm thử với Bộ Postman Suite (8 Requests)

1. Mở Postman → **Import** 2 tệp trong thư mục `postman/`:
   - `postman/local.postman_environment.json` (Environment: *Topic 01 - Academic LMS Sync (Local)*)
   - `postman/topic01_academic_lms_sync.postman_collection.json` (Collection: *Topic 01 - Academic <-> LMS Sync Suite*)
2. Chọn Environment **Topic 01 - Academic LMS Sync (Local)** ở góc trên bên phải.
3. Chạy tuần tự 8 request (mỗi request đã tích hợp sẵn script `pm.test(...)` kiểm chứng tự động):

| Thứ tự | Request | Endpoint | Mục đích kiểm chứng |
| :---: | --- | --- | --- |
| 1 | `01_Health` | `GET {{sync_url}}/health` | Sync `:8003`, Academic `:8001`, LMS `:8002` đều `UP` |
| 2 | `02_Before_Sync_Compare` | `GET {{sync_url}}/api/v1/compare` | Đối chiếu ban đầu 12/12 sinh viên |
| 3 | `03_Update_Email_Academic` | `PUT {{academic_url}}/api/v1/students/{{student_id}}/email` | Đổi email trên nguồn để tạo Data Silo |
| 4 | `04_Sync_All` | `POST {{sync_url}}/api/v1/sync/all` | Đồng bộ toàn bộ `Academic → LMS` thành công |
| 5 | `05_Idempotent_Resync` | `POST {{sync_url}}/api/v1/sync/all` | Chạy lại lần 2 xác nhận `12 UNCHANGED`, `0` ghi trùng |
| 6 | `06_Error_LMS_Down` | `POST {{sync_url}}/api/v1/sync/students/SV002` | *(Tắt Terminal `:8002` trước khi chạy)* Nhận `503 TARGET_UNAVAILABLE` |
| 7 | `07_Error_Invalid_Data` | `POST {{sync_url}}/api/v1/sync/custom` | Payload email sai → `422 REJECTED`, `lms_modified: false` |
| 8 | `08_Inspect_Sync_Logs` | `GET {{sync_url}}/api/v1/sync/logs?limit=50` | Xác nhận đầy đủ log `SUCCESS`, `UNCHANGED`, `FAILED`, `REJECTED` |

---

## Chạy Bộ Kiểm thử Tự động (`pytest`)

Bộ kiểm thử tự động sử dụng **3 CSDL SQLite cô lập trong bộ nhớ/tạm**, hoàn toàn không đụng tới dữ liệu MySQL đang chạy:

```powershell
pytest -v
```
