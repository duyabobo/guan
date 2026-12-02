#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""启动时把旧库结构收成现行 schema：合并 nonce 进密文列，删废表废列。"""
import logging

from sqlalchemy import text

from util.database import engine
from util.sensitive_cipher import pack_legacy_nonce_cipher

logger = logging.getLogger(__name__)

_PASSPORT_UNIONID_MIN_LEN = 255
_PACK_SPECS = (
    ('profile_attr', 'value_nonce', 'value_cipher'),
    ('activity_seat', 'nonce', 'cipher_text'),
    ('sensitive_record', 'nonce', 'cipher_text'),
    ('subscribe_grant', 'openid_nonce', 'openid_cipher'),
)
_DEAD_COLUMNS = (
    ('profile_attr', 'value_text'),
    ('profile_attr', 'value_min'),
    ('profile_attr', 'value_max'),
    ('profile_attr', 'value_nonce'),
    ('activity_seat', 'nonce'),
    ('sensitive_record', 'nonce'),
    ('subscribe_grant', 'openid_nonce'),
    ('activity', 'boy_passport_id'),
    ('activity', 'girl_passport_id'),
    ('activity_change_record', 'activity_id'),
    ('notice_sent', 'activity_id'),
    ('passport', 'openid'),
)
_DEAD_TABLES = ('share', 'identity_secret')


def seal_legacy_plaintext():
    logger.info("开始收束敏感数据表结构")
    with engine.connect().execution_options(isolation_level='AUTOCOMMIT') as conn:
        _widen_passport_unionid(conn)
        _pack_separated_nonces(conn)
        _drop_dead_columns(conn)
        _ensure_notice_slot_unique(conn)
        _drop_dead_tables(conn)
    logger.info("敏感数据表结构收束结束")


def seal_passport_plaintext(passport_id, unionid):
    """兼容旧调用方；明文列已删除，无需再写。"""
    return


def _widen_passport_unionid(conn):
    if 'passport' not in _table_names(conn):
        return
    if _column_char_length(conn, 'passport', 'unionid') >= _PASSPORT_UNIONID_MIN_LEN:
        return
    conn.execute(text(
        "ALTER TABLE `passport` MODIFY COLUMN `unionid` VARCHAR(255) NULL DEFAULT NULL "
        "COMMENT 'unionid 的 AES fingerprint，不存明文'"
    ))
    logger.info("已加宽 passport.unionid")


def _pack_separated_nonces(conn):
    for table, nonce_col, cipher_col in _PACK_SPECS:
        _pack_table(conn, table, nonce_col, cipher_col)


def _pack_table(conn, table, nonce_col, cipher_col):
    cols = _column_names(conn, table)
    if nonce_col not in cols or cipher_col not in cols:
        return
    rows = conn.execute(text(
        "SELECT id, `%s`, `%s` FROM `%s` "
        "WHERE `%s`<>'' AND `%s` IS NOT NULL AND OCTET_LENGTH(`%s`)>0"
        % (nonce_col, cipher_col, table, nonce_col, cipher_col, cipher_col)
    )).fetchall()
    if not rows:
        return
    params = []
    for row_id, nonce, cipher in rows:
        params.append({'id': row_id, 'blob': pack_legacy_nonce_cipher(nonce, cipher)})
    conn.execute(
        text(
            "UPDATE `%s` SET `%s`=:blob, `%s`='' WHERE id=:id"
            % (table, cipher_col, nonce_col)
        ),
        params,
    )
    logger.info("已合并 %s nonce 进密文列 count=%s", table, len(params))


def _drop_dead_columns(conn):
    for table, column in _DEAD_COLUMNS:
        _drop_column(conn, table, column)


def _drop_dead_tables(conn):
    names = _table_names(conn)
    for table in _DEAD_TABLES:
        if table not in names:
            continue
        conn.execute(text("DROP TABLE `%s`" % table))
        logger.info("已删除废表 %s", table)


def _ensure_notice_slot_unique(conn):
    if 'notice_sent' not in _table_names(conn):
        return
    if 'uk_slot_passport_scene' in _index_names(conn, 'notice_sent'):
        return
    conn.execute(text(
        "ALTER TABLE `notice_sent` "
        "ADD UNIQUE KEY `uk_slot_passport_scene` (`slot_key`, `passport_id`, `scene`)"
    ))
    logger.info("已补 notice_sent 盲索引唯一键")


def _index_names(conn, table):
    rows = conn.execute(text("SHOW INDEX FROM `%s`" % table)).fetchall()
    return {row[2] for row in rows}


def _drop_column(conn, table, column):
    if column not in _column_names(conn, table):
        return
    conn.execute(text("ALTER TABLE `%s` DROP COLUMN `%s`" % (table, column)))
    logger.info("已删除列 %s.%s", table, column)


def _table_names(conn):
    rows = conn.execute(text("SHOW TABLES")).fetchall()
    return {row[0] for row in rows}


def _column_names(conn, table):
    if table not in _table_names(conn):
        return set()
    rows = conn.execute(text("SHOW COLUMNS FROM `%s`" % table)).fetchall()
    return {row[0] for row in rows}


def _column_char_length(conn, table, column):
    row = conn.execute(text(
        "SELECT CHARACTER_MAXIMUM_LENGTH FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :table AND COLUMN_NAME = :column"
    ), {'table': table, 'column': column}).fetchone()
    if not row or row[0] is None:
        return 0
    return int(row[0])
