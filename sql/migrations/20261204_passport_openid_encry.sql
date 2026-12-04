-- 列改名：unionid → openid_encry。已是 openid_encry 的库跳过。
-- 旧 fingerprint / 用户数据不迁移，登录材料改为 openid 后需重新登录。

SET @has_unionid := (
    SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'passport'
      AND COLUMN_NAME = 'unionid'
);
SET @has_openid_encry := (
    SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'passport'
      AND COLUMN_NAME = 'openid_encry'
);
SET @has_uk_unionid := (
    SELECT COUNT(*) FROM information_schema.STATISTICS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'passport'
      AND INDEX_NAME = 'uk_unionid'
);
SET @need_rename := IF(@has_unionid > 0 AND @has_openid_encry = 0, 1, 0);

SET @drop_uk := IF(
    @need_rename = 1 AND @has_uk_unionid > 0,
    'ALTER TABLE `passport` DROP INDEX `uk_unionid`',
    'SELECT 1'
);
PREPARE stmt FROM @drop_uk;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

SET @rename_col := IF(
    @need_rename = 1,
    'ALTER TABLE `passport` CHANGE COLUMN `unionid` `openid_encry` VARCHAR(255) NULL DEFAULT NULL COMMENT ''openid 的 AES fingerprint，不存明文''',
    'SELECT 1'
);
PREPARE stmt FROM @rename_col;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

-- 改名后再查一次，避免「列已改、唯一索引未加」时重跑被跳过。
SET @has_openid_encry := (
    SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'passport'
      AND COLUMN_NAME = 'openid_encry'
);
SET @has_uk_openid := (
    SELECT COUNT(*) FROM information_schema.STATISTICS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'passport'
      AND INDEX_NAME = 'uk_openid_encry'
);
SET @add_uk := IF(
    @has_openid_encry > 0 AND @has_uk_openid = 0,
    'ALTER TABLE `passport` ADD UNIQUE KEY `uk_openid_encry` (`openid_encry`)',
    'SELECT 1'
);
PREPARE stmt FROM @add_uk;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;
