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
_INSERT_SQL = (
    "INSERT INTO region (province, city, area, status) VALUES (%s, %s, %s, %s)"
)
_UPDATE_STATUS_SQL = "UPDATE region SET status = %s WHERE id = %s"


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


def apply_sync_plan(conn, plan, dry_run=False):
    result = {
        "inserted": len(plan.to_insert),
        "reactivated": len(plan.to_reactivate),
        "deactivated": len(plan.to_deactivate),
        "unchanged": plan.unchanged,
    }
    logger.info(
        "同步计划 insert=%s reactivate=%s deactivate=%s unchanged=%s dry_run=%s",
        result["inserted"],
        result["reactivated"],
        result["deactivated"],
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
    conn.commit()
    logger.info(
        "同步完成 inserted=%s reactivated=%s deactivated=%s",
        result["inserted"], result["reactivated"], result["deactivated"],
    )
    return result


def sync_official_regions(conn, official_triples, deactivate_extra=False, dry_run=False):
    existing = fetch_existing_regions(conn)
    plan = build_sync_plan(existing, official_triples, deactivate_extra=deactivate_extra)
    return apply_sync_plan(conn, plan, dry_run=dry_run)
