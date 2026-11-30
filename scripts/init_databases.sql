-- ============================================================================
-- BTL Nhập môn Tích hợp Hệ thống - Chủ đề 01: Khắc phục Data Silos (Academic <-> LMS)
-- Tác giả: Khánh (TV2) — Academic Owner, DB Isolation & Data Governance (Task T004)
-- Mục đích:
--   1. Tạo 3 cơ sở dữ liệu MySQL 8.x hoàn toàn độc lập: academic_db, lms_db, sync_db.
--   2. Tạo 3 tài khoản MySQL phân quyền tách biệt (Least Privilege / True Silo Isolation):
--        - academic_user CHỈ có quyền trên academic_db.*
--        - lms_user      CHỈ có quyền trên lms_db.*
--        - sync_user     CHỈ có quyền trên sync_db.*
--      -> Chứng minh ở tầng DBMS rằng Academic và LMS KHÔNG THỂ đọc/ghi chéo CSDL của nhau.
--
-- Cách chạy (từ thư mục gốc dự án):
--   PowerShell: Get-Content scripts/init_databases.sql -Raw | mysql -u root -p
--   CMD/Bash:   mysql -u root -p < scripts/init_databases.sql
--
-- Lưu ý bảo mật:
--   Các mật khẩu bên dưới chỉ dùng cho môi trường phát triển/demo cục bộ (localhost/127.0.0.1).
--   Đồng bộ các thông số này vào tệp .env cục bộ (KHÔNG commit .env lên Git).
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1. Tạo 3 Cơ sở dữ liệu Độc lập (UTF-8 đầy đủ cho tiếng Việt)
-- ----------------------------------------------------------------------------
CREATE DATABASE IF NOT EXISTS `academic_db`
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

CREATE DATABASE IF NOT EXISTS `lms_db`
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

CREATE DATABASE IF NOT EXISTS `sync_db`
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- 2. Tạo 3 Tài khoản MySQL Tách biệt (hỗ trợ cả 'localhost' và '127.0.0.1')
--    Mật khẩu đảm bảo đủ chữ hoa, chữ thường, chữ số và ký tự đặc biệt an toàn URL.
-- ----------------------------------------------------------------------------
CREATE USER IF NOT EXISTS 'academic_user'@'localhost' IDENTIFIED BY 'Academic_Pass2026';
CREATE USER IF NOT EXISTS 'academic_user'@'127.0.0.1' IDENTIFIED BY 'Academic_Pass2026';

CREATE USER IF NOT EXISTS 'lms_user'@'localhost' IDENTIFIED BY 'Lms_Pass2026';
CREATE USER IF NOT EXISTS 'lms_user'@'127.0.0.1' IDENTIFIED BY 'Lms_Pass2026';

CREATE USER IF NOT EXISTS 'sync_user'@'localhost' IDENTIFIED BY 'Sync_Pass2026';
CREATE USER IF NOT EXISTS 'sync_user'@'127.0.0.1' IDENTIFIED BY 'Sync_Pass2026';

-- Đảm bảo không tài khoản nào còn quyền toàn cục hay quyền trên DB khác nếu chạy lại script
REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'academic_user'@'localhost';
REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'academic_user'@'127.0.0.1';

REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'lms_user'@'localhost';
REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'lms_user'@'127.0.0.1';

REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'sync_user'@'localhost';
REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'sync_user'@'127.0.0.1';

-- ----------------------------------------------------------------------------
-- 3. Phân quyền Cô lập Tối thiểu theo từng CSDL (True Silo Isolation)
--    Không cấp GRANT OPTION và không cấp quyền trên *.*
-- ----------------------------------------------------------------------------
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX, DROP, REFERENCES
    ON `academic_db`.* TO 'academic_user'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX, DROP, REFERENCES
    ON `academic_db`.* TO 'academic_user'@'127.0.0.1';

GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX, DROP, REFERENCES
    ON `lms_db`.* TO 'lms_user'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX, DROP, REFERENCES
    ON `lms_db`.* TO 'lms_user'@'127.0.0.1';

GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX, DROP, REFERENCES
    ON `sync_db`.* TO 'sync_user'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX, DROP, REFERENCES
    ON `sync_db`.* TO 'sync_user'@'127.0.0.1';

FLUSH PRIVILEGES;

-- ----------------------------------------------------------------------------
-- 4. Kiểm tra nhanh sau khi chạy
-- ----------------------------------------------------------------------------
SHOW DATABASES WHERE `Database` IN ('academic_db', 'lms_db', 'sync_db');
SHOW GRANTS FOR 'academic_user'@'127.0.0.1';
SHOW GRANTS FOR 'lms_user'@'127.0.0.1';
SHOW GRANTS FOR 'sync_user'@'127.0.0.1';

-- Mẹo kiểm chứng cô lập Data Silo (khi trình diễn hoặc kiểm tra chéo):
--   mysql -u academic_user -pAcademic_Pass2026 -h 127.0.0.1 -e "USE lms_db;"
--   -> Kỳ vọng: ERROR 1044 (42000): Access denied for user 'academic_user'@'127.0.0.1' to database 'lms_db'
