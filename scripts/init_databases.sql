-- Cách chạy :
--   PowerShell: Get-Content scripts/init_databases.sql -Raw | mysql -u root -p
--   CMD/Bash:   mysql -u root -p < scripts/init_databases.sql

-- ----------------------------------------------------------------------------
-- 1. Tạo 3 Cơ sở dữ liệu Độc lập 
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
-- 2. Tạo 3 Tài khoản MySQL Tách biệt. mật khẩu đảm bảo đủ chữ hoa, chữ thường, chữ số và ký tự đặc biệt 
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

