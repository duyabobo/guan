#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""按 region 表×品牌扫描：检索结果落盘后立刻按 region_id 入库；额度用尽断点续跑。

申请：控制台创建「服务端」应用，勾选地点检索 + 行政区划。
- IP 白名单校验：只需 AK（本机可填 0.0.0.0/0）
- SN 校验：AK + SK 都要配

默认已内置 AK；可用环境变量 / --ak --sk 覆盖。
默认不设本地日配额，接口返回超额（如 302）自动停并写断点；
若要本地刹车可用 --daily-quota 2000。

用法（在 guan 目录）:
  python -m script.baidu_store_scan
  python -m script.baidu_store_scan --import-db   # 补录已有 pois.jsonl
  python -m script.baidu_store_scan --status
"""
import argparse
import logging
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from script.baidu_store_scan.client import BaiduPlaceClient
from script.baidu_store_scan.constants import (
    DEFAULT_AK,
    DEFAULT_BRANDS_PATH,
    DEFAULT_DAILY_PLACE_QUOTA,
    DEFAULT_POIS_PATH,
    DEFAULT_SK,
    DEFAULT_STATE_PATH,
    ENV_AK,
    ENV_SK,
)
from script.baidu_store_scan.import_db import count_poi_lines, import_pois_to_db
from script.baidu_store_scan.regions import load_regions
from script.baidu_store_scan.scanner import Scanner
from script.baidu_store_scan import state as state_mod
from script.osm_store_import import AddressWriter

logger = logging.getLogger("baidu_store_scan")


def load_env_file():
    env_path = os.path.join(PROJECT_ROOT, ".env")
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


def build_parser():
    parser = argparse.ArgumentParser(description="百度地点检索扫描品牌门店（按 region 表断点续跑）")
    parser.add_argument("--brands", default=DEFAULT_BRANDS_PATH, help="品牌 queries JSON")
    parser.add_argument("--state", default=DEFAULT_STATE_PATH, help="断点状态文件")
    parser.add_argument("--pois", default=DEFAULT_POIS_PATH, help="POI jsonl 输出")
    parser.add_argument(
        "--daily-quota",
        type=int,
        default=DEFAULT_DAILY_PLACE_QUOTA,
        help="本地日配额，0=不限制、只靠接口超额停",
    )
    parser.add_argument("--city", action="append", default=[], help="只扫指定市，可重复")
    parser.add_argument("--status", action="store_true", help="只看进度，不请求")
    parser.add_argument("--import-db", action="store_true", help="补录已有 pois.jsonl 到 address")
    parser.add_argument("--skip-import", action="store_true", help="扫描时不增量入库")
    parser.add_argument("--ak", default="", help="覆盖内置/环境变量 AK")
    parser.add_argument("--sk", default="", help="覆盖内置/环境变量 SK")
    return parser


def resolve_baidu_keys(cli_ak="", cli_sk="", environ=None):
    """优先级：命令行 > 环境变量 > 内置默认。"""
    env = os.environ if environ is None else environ
    ak = (cli_ak or env.get(ENV_AK) or DEFAULT_AK).strip()
    sk = (cli_sk or env.get(ENV_SK) or DEFAULT_SK).strip()
    return ak, sk


def print_status(state, pois_path):
    print("queries=%s" % ",".join(state.get("queries") or []))
    print("regions=%s" % len(state.get("region_ids") or []))
    print("queue=%s done=%s incomplete=%s" % (
        len(state.get("queue") or []),
        len(state.get("done_task_ids") or []),
        len(state.get("incomplete_task_ids") or []),
    ))
    remaining = state_mod.remaining_quota(state)
    print("place_requests_today=%s quota=%s remaining=%s" % (
        state_mod.place_requests_today(state),
        state.get("daily_place_quota") or "api",
        "api" if remaining is None else remaining,
    ))
    print("pois=%s path=%s" % (count_poi_lines(pois_path), pois_path))


def run_import(pois_path):
    line_count = count_poi_lines(pois_path)
    if line_count <= 0:
        print("imported=0 pois_lines=0 path=%s (文件不存在或为空，需重新扫描)" % pois_path)
        return 0
    inserted, candidates, skipped = import_pois_to_db(pois_path)
    print(
        "imported=%s candidates=%s skipped=%s pois_lines=%s path=%s"
        % (inserted, candidates, skipped, line_count, pois_path)
    )
    return inserted


def main(argv=None):
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    load_env_file()
    args = build_parser().parse_args(argv)
    if args.import_db:
        run_import(args.pois)
        return 0

    queries = state_mod.load_brands(args.brands)
    writer = AddressWriter.connect()
    try:
        regions = load_regions(writer.conn, city_filter=args.city or None)
        if not regions:
            logger.error("region 表没有可扫描的行，请先维护省市区")
            return 2
        state = state_mod.load_state(args.state, queries, regions, args.daily_quota)
        if args.status:
            print_status(state, args.pois)
            return 0

        ak, sk = resolve_baidu_keys(args.ak, args.sk)
        if not ak:
            logger.error("请配置 %s（或 --ak）", ENV_AK)
            return 2

        known = state_mod.load_poi_uids(args.pois)
        client = BaiduPlaceClient(ak=ak, sk=sk)
        scanner = Scanner(
            client=client,
            state=state,
            state_path=args.state,
            pois_path=args.pois,
            known_uids=known,
            address_writer=None if args.skip_import else writer,
        )
        reason = scanner.run()
        print_status(state, args.pois)
        logger.info("本轮结束 reason=%s place_calls=%s", reason, client.place_request_count)
        return 0
    finally:
        writer.close()


if __name__ == "__main__":
    sys.exit(main())
