#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""启动时收束表结构：资料明文、席位回 activity、删除 activity_seat。"""
import logging

from sqlalchemy import text

from util.database import engine

logger = logging.getLogger(__name__)


def seal_legacy_plaintext():
    logger.info("开始收束为明文资料/席位结构")
    with engine.connect().execution_options(isolation_level='AUTOCOMMIT') as conn:
        _ensure_activity_passport_columns(conn)
        _ensure_activity_passport_indexes(conn)
        _ensure_profile_plain_columns(conn)
        _drop_profile_cipher(conn)
        _drop_table(conn, 'activity_seat')
        _drop_table(conn, 'share')
        _drop_table(conn, 'identity_secret')
        _ensure_passport_openid_encry(conn)
    logger.info("明文资料/席位结构收束结束")


def _ensure_activity_passport_columns(conn):
    cols = _column_names(conn, 'activity')
    if 'girl_passport_id' not in cols:
        conn.execute(text(
            "ALTER TABLE `activity` ADD COLUMN `girl_passport_id` "
            "BIGINT UNSIGNED NOT NULL DEFAULT 0 AFTER `start_time`"
        ))
        logger.info("已补 activity.girl_passport_id")
    if 'boy_passport_id' not in cols:
        conn.execute(text(
            "ALTER TABLE `activity` ADD COLUMN `boy_passport_id` "
            "BIGINT UNSIGNED NOT NULL DEFAULT 0 AFTER `girl_passport_id`"
        ))
        logger.info("已补 activity.boy_passport_id")


def _ensure_activity_passport_indexes(conn):
    indexes = _index_names(conn, 'activity')
    if 'idx_boy_state_start' not in indexes:
        conn.execute(text(
            "ALTER TABLE `activity` ADD KEY `idx_boy_state_start` "
            "(`boy_passport_id`, `state`, `start_time`)"
        ))
    if 'idx_girl_state_start' not in indexes:
        conn.execute(text(
            "ALTER TABLE `activity` ADD KEY `idx_girl_state_start` "
            "(`girl_passport_id`, `state`, `start_time`)"
        ))


def _ensure_profile_plain_columns(conn):
    cols = _column_names(conn, 'profile_attr')
    if 'value_text' not in cols:
        conn.execute(text(
            "ALTER TABLE `profile_attr` ADD COLUMN `value_text` "
            "VARCHAR(512) NOT NULL DEFAULT '' AFTER `dim_key`"
        ))
    if 'value_min' not in cols:
        conn.execute(text(
            "ALTER TABLE `profile_attr` ADD COLUMN `value_min` "
            "INT NOT NULL DEFAULT 0 AFTER `value_text`"
        ))
    if 'value_max' not in cols:
        conn.execute(text(
            "ALTER TABLE `profile_attr` ADD COLUMN `value_max` "
            "INT NOT NULL DEFAULT 0 AFTER `value_min`"
        ))


def _drop_profile_cipher(conn):
    cols = _column_names(conn, 'profile_attr')
    for column in ('value_cipher', 'value_nonce'):
        if column in cols:
            conn.execute(text("ALTER TABLE `profile_attr` DROP COLUMN `%s`" % column))
            logger.info("已删除 profile_attr.%s", column)


def _ensure_passport_openid_encry(conn):
    if 'passport' not in _table_names(conn):
        return
    cols = _column_names(conn, 'passport')
    if 'unionid' in cols and 'openid_encry' not in cols:
        if _has_index(conn, 'passport', 'uk_unionid'):
            conn.execute(text("ALTER TABLE `passport` DROP INDEX `uk_unionid`"))
        conn.execute(text(
            "ALTER TABLE `passport` CHANGE COLUMN `unionid` `openid_encry` "
            "VARCHAR(255) NULL DEFAULT NULL COMMENT 'openid 的 AES fingerprint，不存明文'"
        ))
        if not _has_index(conn, 'passport', 'uk_openid_encry'):
            conn.execute(text(
                "ALTER TABLE `passport` ADD UNIQUE KEY `uk_openid_encry` (`openid_encry`)"
            ))
        logger.info("已将 passport.unionid 改名为 openid_encry")
        return
    if 'openid_encry' not in cols:
        return
    row = conn.execute(text(
        "SELECT CHARACTER_MAXIMUM_LENGTH FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME='passport' AND COLUMN_NAME='openid_encry'"
    )).fetchone()
    if row and row[0] and int(row[0]) >= 255:
        return
    conn.execute(text(
        "ALTER TABLE `passport` MODIFY COLUMN `openid_encry` VARCHAR(255) NULL DEFAULT NULL "
        "COMMENT 'openid 的 AES fingerprint，不存明文'"
    ))


def _has_index(conn, table, index_name):
    row = conn.execute(text(
        "SELECT 1 FROM information_schema.STATISTICS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME=:table_name AND INDEX_NAME=:index_name "
        "LIMIT 1"
    ), {'table_name': table, 'index_name': index_name}).fetchone()
    return bool(row)


def _drop_table(conn, table):
    if table in _table_names(conn):
        conn.execute(text("DROP TABLE `%s`" % table))
        logger.info("已删除废表 %s", table)


def _table_names(conn):
    return {row[0] for row in conn.execute(text("SHOW TABLES")).fetchall()}


def _column_names(conn, table):
    if table not in _table_names(conn):
        return set()
    return {row[0] for row in conn.execute(text("SHOW COLUMNS FROM `%s`" % table)).fetchall()}


def _index_names(conn, table):
    if table not in _table_names(conn):
        return set()
    return {row[2] for row in conn.execute(text("SHOW INDEX FROM `%s`" % table)).fetchall()}
