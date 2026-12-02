-- 关关雎鸠 初始化 DDL
-- 幂等：所有建表语句使用 CREATE TABLE IF NOT EXISTS
-- 字符集：utf8mb4（支持 emoji）

SET NAMES utf8mb4;
SET CHARACTER SET utf8mb4;

-- ── region：省市区 ──────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS `region` (
    `id`          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT 'id',
    `province`    VARCHAR(128)    NOT NULL DEFAULT '' COMMENT '省',
    `city`        VARCHAR(128)    NOT NULL DEFAULT '' COMMENT '市',
    `area`        VARCHAR(128)    NOT NULL DEFAULT '' COMMENT '区/县',
    `status`      TINYINT UNSIGNED NOT NULL DEFAULT 1 COMMENT '逻辑删除: 0删除 1有效',
    `create_time` DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
    `update_time` DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='省市区';

-- ── address：活动地点 ───────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS `address` (
    `id`           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT 'id',
    `name`         VARCHAR(256)    NOT NULL DEFAULT '' COMMENT '地点名',
    `description`  VARCHAR(512)    NOT NULL DEFAULT '' COMMENT '地点描述',
    `region_id`    BIGINT UNSIGNED NOT NULL DEFAULT 0 COMMENT '省市区id',
    `longitude`    DOUBLE          NOT NULL DEFAULT 0 COMMENT '经度',
    `latitude`     DOUBLE          NOT NULL DEFAULT 0 COMMENT '纬度',
    `img_obj_name` VARCHAR(512)    NOT NULL DEFAULT '' COMMENT '七牛对象名',
    `status`       TINYINT UNSIGNED NOT NULL DEFAULT 1,
    `create_time`  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
    `update_time`  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (`id`),
    KEY `idx_lng_lat` (`longitude`, `latitude`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='活动地点';

-- ── passport：账号。unionid 列为 AES fingerprint；手机号为 pack_token 密文 ─
CREATE TABLE IF NOT EXISTS `passport` (
    `id`          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '通行证编号',
    `phone`       VARCHAR(128)    NOT NULL DEFAULT '' COMMENT '手机号密文；空表示未绑定',
    `unionid`     VARCHAR(255)    NULL DEFAULT NULL COMMENT 'unionid 的 AES fingerprint，不存明文',
    `status`      TINYINT UNSIGNED NOT NULL DEFAULT 1,
    `create_time` DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
    `update_time` DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_unionid` (`unionid`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='账号';

-- ── activity：活动场次。席位护照编号只在 activity_seat 密文里 ────────────
CREATE TABLE IF NOT EXISTS `activity` (
    `id`               BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `address_id`       BIGINT UNSIGNED NOT NULL DEFAULT 0,
    `start_time`       DATETIME        NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '活动时间',
    `state`            TINYINT UNSIGNED NOT NULL DEFAULT 0 COMMENT '状态: 0空闲 1邀请中 100已成功',
    `girl_meet_result` TINYINT UNSIGNED NOT NULL DEFAULT 0 COMMENT '女方活动结果: 0未知 1合适 100不合适',
    `boy_meet_result`  TINYINT UNSIGNED NOT NULL DEFAULT 0,
    `status`           TINYINT UNSIGNED NOT NULL DEFAULT 1,
    `create_time`      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
    `update_time`      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (`id`),
    KEY `idx_state_start` (`state`, `start_time`),
    KEY `idx_addr_state_start` (`address_id`, `state`, `start_time`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='活动场次';

-- ── activity_change_record：活动流水 ────────────────────────────────────────
CREATE TABLE IF NOT EXISTS `activity_change_record` (
    `id`          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `slot_key`    CHAR(64)        NOT NULL DEFAULT '' COMMENT '场次盲索引',
    `passport_id` BIGINT UNSIGNED NOT NULL DEFAULT 0,
    `change_type` TINYINT UNSIGNED NOT NULL DEFAULT 0 COMMENT '变化: 1发出邀请 2接受 3邀请者取消 4接受者取消',
    `status`      TINYINT UNSIGNED NOT NULL DEFAULT 1,
    `create_time` DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
    `update_time` DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='活动流水记录';

-- ── profile_attr：个人资料与期望，一个维度一行 ─────────────────────────────
CREATE TABLE IF NOT EXISTS `profile_attr` (
    `id`           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `passport_id`  BIGINT UNSIGNED NOT NULL DEFAULT 0,
    `scope`        VARCHAR(16)     NOT NULL DEFAULT '' COMMENT 'info 个人信息 / requirement 个人期望',
    `dim_key`      VARCHAR(64)     NOT NULL DEFAULT '' COMMENT '维度键，对应代码里的 ACTIVE_DIMS',
    `value_cipher` BLOB            NULL COMMENT 'nonce||cipher+tag',
    `status`       TINYINT UNSIGNED NOT NULL DEFAULT 1,
    `create_time`  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
    `update_time`  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_passport_scope_dim` (`passport_id`, `scope`, `dim_key`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='个人资料与期望，一个维度一行';

-- ── sensitive_record：敏感信息密文。手机号在 passport.phone，不进这张表 ──
CREATE TABLE IF NOT EXISTS `sensitive_record` (
    `id`            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `passport_id`   BIGINT UNSIGNED NOT NULL DEFAULT 0,
    `kind`          VARCHAR(16)     NOT NULL DEFAULT '' COMMENT 'voice/mail/photo',
    `key_provider`  VARCHAR(32)     NOT NULL DEFAULT '' COMMENT '加密时使用的身份提供方',
    `cipher_text`   MEDIUMBLOB      NOT NULL COMMENT 'nonce||cipher+tag',
    `content_type`  VARCHAR(64)     NOT NULL DEFAULT '',
    `plain_length`  INT UNSIGNED    NOT NULL DEFAULT 0 COMMENT '明文长度，不含内容',
    `status`        TINYINT UNSIGNED NOT NULL DEFAULT 1,
    `create_time`   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
    `update_time`   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (`id`),
    KEY `idx_passport_kind` (`passport_id`, `kind`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='敏感信息密文';

-- ── subscribe_grant：小程序订阅额度，openid 只存密文 ───────────────────────
CREATE TABLE IF NOT EXISTS `subscribe_grant` (
    `id`            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `passport_id`   BIGINT UNSIGNED NOT NULL DEFAULT 0,
    `template_id`   VARCHAR(64)     NOT NULL DEFAULT '' COMMENT '订阅模板',
    `openid_cipher` VARBINARY(512)  NOT NULL COMMENT 'nonce||cipher+tag',
    `remain`        INT UNSIGNED    NOT NULL DEFAULT 0 COMMENT '还可发送的次数',
    `status`        TINYINT UNSIGNED NOT NULL DEFAULT 1,
    `create_time`   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
    `update_time`   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_passport_template` (`passport_id`, `template_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='小程序订阅消息额度';

-- ── notice_sent：到点提醒已发出，避免重复推 ────────────────────────────────
CREATE TABLE IF NOT EXISTS `notice_sent` (
    `id`          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `slot_key`    CHAR(64)        NOT NULL DEFAULT '' COMMENT '场次盲索引',
    `passport_id` BIGINT UNSIGNED NOT NULL DEFAULT 0,
    `scene`       VARCHAR(32)     NOT NULL DEFAULT '' COMMENT 'meet_soon / meet_arrive / decide / list_expire',
    `status`      TINYINT UNSIGNED NOT NULL DEFAULT 1,
    `create_time` DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
    `update_time` DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_slot_passport_scene` (`slot_key`, `passport_id`, `scene`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='已发出的到点提醒';

-- ── activity_seat：谁坐在哪一场。场次编号只在密文里 ─────────────────────────
CREATE TABLE IF NOT EXISTS `activity_seat` (
    `id`          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `passport_id` BIGINT UNSIGNED NOT NULL DEFAULT 0,
    `slot_key`    CHAR(64)        NOT NULL DEFAULT '' COMMENT '场次盲索引',
    `cipher_text` VARBINARY(512)  NOT NULL COMMENT 'nonce||cipher+tag',
    `status`      TINYINT UNSIGNED NOT NULL DEFAULT 1,
    `create_time` DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
    `update_time` DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_passport_slot` (`passport_id`, `slot_key`),
    KEY `idx_slot` (`slot_key`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='活动座位。场次在密文里';
