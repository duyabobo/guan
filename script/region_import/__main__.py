#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""按我国行政区划（省/市/区县）导入并校准 region 表。

数据源：国家统计局公开区划整理版（pca.json）。
- 只写入区县级三元组 (province, city, area)，不自动造「空 area」市级行
- 直辖市源数据里的「市辖区/县」会规范成与省同名的市名（如 北京市/北京市/海淀区）
- 默认只增补/重新启用官方行
- --deactivate-extra：非官方有效行 status=0
- --purge-extra：非官方行硬删除（含已停用旧数据），并把 address.region_id 清 0
- --reset：清空整表（id 从 1 重排）后全量导入；address.region_id 全部清 0

用法（在 guan 目录）:
  python -m script.region_import --download --dry-run
  python -m script.region_import --download
  python -m script.region_import --download --purge-extra
  python -m script.region_import --download --reset
"""
import argparse
import logging
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from script.region_import.constants import DEFAULT_PCA_PATH, PCA_DOWNLOAD_URL
from script.region_import.db import (
    connect_mysql,
    load_env_file,
    reset_and_import,
    sync_official_regions,
)
from script.region_import.pca import load_pca_file, resolve_pca_path

logger = logging.getLogger("region_import")


def build_parser():
    parser = argparse.ArgumentParser(description="按国家标准导入 region 省市区")
    parser.add_argument("--pca", default=DEFAULT_PCA_PATH, help="本地 pca.json 路径")
    parser.add_argument("--download", action="store_true", help="缺少本地文件时下载官方整理版")
    parser.add_argument(
        "--url",
        default=PCA_DOWNLOAD_URL,
        help="pca.json 下载地址",
    )
    extra = parser.add_mutually_exclusive_group()
    extra.add_argument(
        "--deactivate-extra",
        action="store_true",
        help="把不在官方名单中的 region 置为无效（status=0）",
    )
    extra.add_argument(
        "--purge-extra",
        action="store_true",
        help="硬删除不在官方名单中的 region，并清掉相关 address.region_id",
    )
    extra.add_argument(
        "--reset",
        action="store_true",
        help="清空 region 后全量导入，id 从 1 开始；address.region_id 全部清 0",
    )
    parser.add_argument("--dry-run", action="store_true", help="只打印计划，不写库")
    return parser


def main(argv=None):
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    args = build_parser().parse_args(argv)
    load_env_file(PROJECT_ROOT)
    pca_path = resolve_pca_path(args.pca, download=args.download, url=args.url)
    triples = load_pca_file(pca_path)
    if not triples:
        logger.error("行政区划为空 path=%s", pca_path)
        return 2

    conn = connect_mysql()
    try:
        if args.reset:
            result = reset_and_import(conn, triples, dry_run=args.dry_run)
        else:
            result = sync_official_regions(
                conn,
                triples,
                deactivate_extra=args.deactivate_extra,
                purge_extra=args.purge_extra,
                dry_run=args.dry_run,
            )
    finally:
        conn.close()

    print(
        "region_sync inserted=%s reactivated=%s deactivated=%s purged=%s unchanged=%s dry_run=%s path=%s"
        % (
            result["inserted"],
            result["reactivated"],
            result["deactivated"],
            result["purged"],
            result["unchanged"],
            args.dry_run,
            pca_path,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
