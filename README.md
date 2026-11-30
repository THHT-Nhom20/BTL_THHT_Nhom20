# BTL Nhập môn Tích hợp Hệ thống – Chủ đề 01
## Tích hợp & Đồng bộ Dữ liệu Sinh viên giữa Academic và LMS (Khắc phục Data Silos)

Kho lưu trữ chứa **mã nguồn, tệp cấu hình, kịch bản khởi tạo CSDL và bộ dữ liệu giả lập** cho mô hình tích hợp 3 dịch vụ độc lập (`Academic :8001`, `LMS :8002`, `Sync Middleware :8003`) sử dụng **3 cơ sở dữ liệu MySQL riêng biệt** (`academic_db`, `lms_db`, `sync_db`).

## Cấu trúc Thư mục Dự án

```text
BTL_THHT_ChuDe01/
├── README.md                  # Tài liệu tổng quan & hướng dẫn chạy lại demo
├── .gitignore                 # Loại bỏ .venv, .env, cache & tệp tạm
├── requirements.txt           # Danh sách thư viện Python (FastAPI, SQLAlchemy, PyMySQL, httpx, pytest)
├── .env.example               # Mẫu cấu hình kết nối 3 CSDL độc lập & URL dịch vụ
├── data/
│   └── seed_students.json     # 12 sinh viên giả lập chuẩn (@example.edu.vn, 0% dữ liệu thật)
├── scripts/
│   ├── init_databases.sql     # Khởi tạo 3 DB độc lập + 3 user MySQL phân quyền cô lập
│   └── seed_data.py           # Nạp / đặt lại dữ liệu giả lập (clean & demo-drift)
├── shared/
│   └── validators.py          # Quy tắc chuẩn hóa & kiểm tra dữ liệu dùng chung
├── services/
│   ├── academic/              # Academic Service (:8001) — Authoritative Source <-> academic_db
│   ├── lms/                   # LMS Service (:8002) — Downstream Consumer <-> lms_db
│   └── sync/                  # Sync Service (:8003) — Integration Middleware <-> sync_db (+ Dashboard)
├── postman/                   # Bộ Postman Collection & Environment kiểm thử 5 kịch bản
├── tests/                     # Bộ kiểm thử tự động pytest (Academic, LMS, Sync E2E)
└── docs/                      # Sơ đồ kiến trúc, minh chứng kiểm thử & tài liệu báo cáo
```

## Khởi tạo Cơ sở dữ liệu MySQL (3 DB Độc lập)

```powershell
Get-Content scripts/init_databases.sql -Raw | mysql -u root -p
```

*(Hướng dẫn cài đặt chi tiết và 5 kịch bản chạy demo sẽ được cập nhật hoàn thiện sau khi ghép đủ 3 dịch vụ.)*
