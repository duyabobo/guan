#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""region 表读写：只由本脚本维护行政区划。"""
import logging
import os

import pymysql

from script.region_import.constants import DEFAULT_MYSQL_PORT, INSERT_BATCH
from script.region_import.sync import build_sync_plan
from util.const.match import MODEL_STATUS_NO, MODEL_STATUS_YES

logger = logging.getLogger("region_import.db")

_SELECT_ALL = (
    "SELECT id, province, city, area, status FROM region ORDER BY id"
)
_COUNT_ALL = "SELECT COUNT(*) FROM region"
_INSERT_SQL = (
    "INSERT INTO region (province, city, area, status) VALUES (%s, %s, %s, %s)"
)
_UPDATE_STATUS_SQL = "UPDATE region SET status = %s WHERE id = %s"
_CLEAR_ADDRESS_REGION_SQL = (
    "UPDATE address SET region_id = 0 WHERE region_id IN ({holders})"
)
_CLEAR_ALL_ADDRESS_REGION_SQL = (
    "UPDATE address SET region_id = 0 WHERE region_id <> 0"
)
_DELETE_REGION_SQL = "DELETE FROM region WHERE id IN ({holders})"
_TRUNCATE_REGION_SQL = "TRUNCATE TABLE region"


def load_env_file(project_root):
    env_path = os.path.join(project_root, ".env")
    if not os.path.exists(env_path):
        return
    with open(env_path, encoding="utf-8") as env_file:
        for line in env_file:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            if key not in os.environ:
                os.environ[key] = value.strip()


def connect_mysql():
    return pymysql.connect(
        host=os.environ.get("MYSQL_HOST", "127.0.0.1"),
        port=int(os.environ.get("MYSQL_PORT", str(DEFAULT_MYSQL_PORT))),
        user=os.environ.get("MYSQL_USER", "guan"),
        password=os.environ.get("MYSQL_PASSWORD", "guan123"),
        database=os.environ.get("MYSQL_DATABASE", "guan"),
        charset="utf8mb4",
        autocommit=False,
    )


def fetch_existing_regions(conn):
    with conn.cursor() as cur:
        cur.execute(_SELECT_ALL)
        return list(cur.fetchall())


def count_regions(conn):
    with conn.cursor() as cur:
        cur.execute(_COUNT_ALL)
        return int(cur.fetchone()[0])


def _id_holders(ids):
    return ", ".join(["%s"] * len(ids))


def apply_sync_plan(conn, plan, dry_run=False):
    result = {
        "inserted": len(plan.to_insert),
        "reactivated": len(plan.to_reactivate),
        "deactivated": len(plan.to_deactivate),
        "purged": len(plan.to_purge),
        "unchanged": plan.unchanged,
    }
    logger.info(
        "同步计划 insert=%s reactivate=%s deactivate=%s purge=%s unchanged=%s dry_run=%s",
        result["inserted"],
        result["reactivated"],
        result["deactivated"],
        result["purged"],
        result["unchanged"],
        dry_run,
    )
    if dry_run:
        return result

    with conn.cursor() as cur:
        for start in range(0, len(plan.to_insert), INSERT_BATCH):
            batch = plan.to_insert[start:start + INSERT_BATCH]
            cur.executemany(
                _INSERT_SQL,
                [(province, city, area, MODEL_STATUS_YES) for province, city, area in batch],
            )
        if plan.to_reactivate:
            cur.executemany(
                _UPDATE_STATUS_SQL,
                [(MODEL_STATUS_YES, region_id) for region_id in plan.to_reactivate],
            )
        if plan.to_deactivate:
            cur.executemany(
                _UPDATE_STATUS_SQL,
                [(MODEL_STATUS_NO, region_id) for region_id in plan.to_deactivate],
            )
        if plan.to_purge:
            for start in range(0, len(plan.to_purge), INSERT_BATCH):
                batch = plan.to_purge[start:start + INSERT_BATCH]
                holders = _id_holders(batch)
                cur.execute(
                    _CLEAR_ADDRESS_REGION_SQL.format(holders=holders),
                    batch,
                )
                cur.execute(
                    _DELETE_REGION_SQL.format(holders=holders),
                    batch,
                )
    conn.commit()
    logger.info(
        "同步完成 inserted=%s reactivated=%s deactivated=%s purged=%s",
        result["inserted"],
        result["reactivated"],
        result["deactivated"],
        result["purged"],
    )
    return result


def sync_official_regions(
    conn,
    official_triples,
    deactivate_extra=False,
    purge_extra=False,
    dry_run=False,
):
    existing = fetch_existing_regions(conn)
    plan = build_sync_plan(
        existing,
        official_triples,
        deactivate_extra=deactivate_extra,
        purge_extra=purge_extra,
    )
    return apply_sync_plan(conn, plan, dry_run=dry_run)


def reset_and_import(conn, official_triples, dry_run=False):
    """清空 region（自增从 1 起），address.region_id 清 0，再全量导入官方区划。"""
    existing_count = count_regions(conn)
    logger.info(
        "准备重置 region existing=%s will_insert=%s dry_run=%s",
        existing_count, len(official_triples), dry_run,
    )
    if dry_run:
        return {
            "inserted": len(official_triples),
            "reactivated": 0,
            "deactivated": 0,
            "purged": existing_count,
            "unchanged": 0,
        }
    with conn.cursor() as cur:
        cur.execute(_CLEAR_ALL_ADDRESS_REGION_SQL)
        cleared = cur.rowcount
        cur.execute(_TRUNCATE_REGION_SQL)
    conn.commit()
    logger.info("已清空 region，并清理 address.region_id affected=%s", cleared)
    return sync_official_regions(conn, official_triples, dry_run=False)
