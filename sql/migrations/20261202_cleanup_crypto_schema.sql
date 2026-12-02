-- 统一 AES 密文列、去掉废表废列。已有库升级用；新库以 init.sql 为准。
-- 密文列合并 nonce 需跑应用启动时的 legacy_seal 打包逻辑后再 DROP nonce 列。

ALTER TABLE `passport` MODIFY COLUMN `unionid` VARCHAR(255) NULL DEFAULT NULL
    COMMENT 'unionid 的 AES fingerprint，不存明文';

DROP TABLE IF EXISTS `share`;
DROP TABLE IF EXISTS `identity_secret`;

-- 下列 DROP 在 pack 完成前执行会丢解密能力；由 legacy_seal.apply_schema_cleanup 按列是否仍存在安全执行。
