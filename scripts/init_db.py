#!/usr/bin/env python
# coding=utf-8
"""
数据库初始化脚本：幂等执行 DDL 和迁移，补齐地区和地点。默认不碰任何用户数据。

用法:
  python scripts/init_db.py                             # 只建表、跑迁移、补地点，不动用户数据
  python scripts/init_db.py --reset-demo                # 仅限开发库：清空用户与活动数据，按密文重写演示数据
  python scripts/clear_user_data.py                     # 只清空账号、资料、活动和登录态，不重写演示数据
  python scripts/init_db.py --current-user              # 只给当前真实账号补密文资料和活动
  docker-compose exec app python scripts/init_db.py    # 容器内

--reset-demo 会清掉登录态，再 TRUNCATE 账号、资料、活动、座位等表，SERVER_ENV=online 时拒绝执行。
"""
import argparse
import datetime
import logging
import os
import sys

import pymysql
import redis

# 支持从项目根目录或 scripts/ 子目录运行
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, PROJECT_ROOT)
sys.path.insert(0, SCRIPT_DIR)

from clear_user_data import refuse_if_online, wipe_user_state
from util.const.identity import RUNTIME_UNION_KEY, RUNTIME_UNION_TTL_SEC
from util.const.match import (
    MODEL_EDUCATION_211_INDEX,
    MODEL_EDUCATION_985_INDEX,
    MODEL_EDUCATION_FIRST_TIER_INDEX,
    MODEL_SEX_FEMALE_INDEX,
    MODEL_SEX_MALE_INDEX,
)
from util.sensitive_cipher import open_json, seal_json, union_lookup
from util.slot_blind import activity_slot_key

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
)
logger = logging.getLogger(__name__)

DDL_FILE = os.path.join(PROJECT_ROOT, 'sql', 'init', 'init.sql')
# 只执行 sql/migrations/ 下的新增迁移（Docker 时代的增量变更）
# sql/ 根目录下的老文件是历史档案，针对旧 schema，不在此执行
MIGRATION_DIR = os.path.join(PROJECT_ROOT, 'sql', 'migrations')


# ── 连接配置 ───────────────────────────────────────────────────────────────────

def _load_env_file():
    """从 .env 文件加载环境变量（仅当环境变量未设置时生效）"""
    env_path = os.path.join(PROJECT_ROOT, '.env')
    if not os.path.exists(env_path):
        return
    with open(env_path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            key, _, value = line.partition('=')
            key = key.strip()
            if key not in os.environ:  # 不覆盖已有的环境变量
                os.environ[key] = value.strip()


def _get_conn_params() -> dict:
    _load_env_file()
    return {
        'host':     os.environ.get('MYSQL_HOST', '127.0.0.1'),
        'port':     int(os.environ.get('MYSQL_PORT', 3306)),
        'user':     os.environ.get('MYSQL_USER', 'guan'),
        'password': os.environ.get('MYSQL_PASSWORD', 'guan123'),
        'database': os.environ.get('MYSQL_DATABASE', 'guan'),
        'charset':  'utf8mb4',
    }


def _connect() -> pymysql.connections.Connection:
    params = _get_conn_params()
    logger.info("连接 MySQL: %s@%s:%s/%s", params['user'], params['host'], params['port'], params['database'])
    return pymysql.connect(**params)


# ── SQL 工具函数 ───────────────────────────────────────────────────────────────

def _parse_sql_statements(sql_text: str) -> list[str]:
    """从 SQL 文本中解析出有效语句列表（过滤纯注释行和空行）"""
    statements = []
    for chunk in sql_text.split(';'):
        effective_lines = [
            line for line in chunk.splitlines()
            if line.strip() and not line.strip().startswith('--')
        ]
        stmt = '\n'.join(effective_lines).strip()
        if stmt:
            statements.append(stmt)
    return statements


# ── DDL 执行 ───────────────────────────────────────────────────────────────────

def run_ddl(conn: pymysql.connections.Connection):
    """逐条执行 init.sql DDL（幂等，CREATE TABLE IF NOT EXISTS）"""
    logger.info("执行 DDL: %s", DDL_FILE)
    with open(DDL_FILE, encoding='utf-8') as f:
        statements = _parse_sql_statements(f.read())

    with conn.cursor() as cur:
        for stmt in statements:
            cur.execute(stmt)
    conn.commit()
    logger.info("DDL 执行完毕，共 %d 条语句", len(statements))


# 幂等迁移可忽略的 MySQL 错误码
_IDEMPOTENT_ERRORS = {
    1054,  # Unknown column（MODIFY 不存在的列 → 说明 ADD 成功了，MODIFY 是多余的）
    1060,  # Duplicate column name（ADD COLUMN 时列已存在）
    1061,  # Duplicate key name（ADD INDEX 时索引已存在）
    1091,  # Can't DROP; column/key doesn't exist（DROP 不存在的列/索引）
    1146,  # Table doesn't exist（历史迁移改已删除的宽表）
}


def run_migrations(conn: pymysql.connections.Connection):
    """
    幂等执行 sql/migrations/ 下的增量迁移文件（按文件名排序）。
    该目录只放 Docker 时代的增量 SQL，不含旧 schema 的历史迁移文件。
    """
    import glob
    migration_files = sorted(glob.glob(os.path.join(MIGRATION_DIR, '*.sql')))
    if not migration_files:
        logger.info("无增量迁移文件")
        return

    logger.info("执行增量迁移，共 %d 个文件", len(migration_files))
    for sql_file in migration_files:
        logger.info("  迁移文件: %s", os.path.basename(sql_file))
        with open(sql_file, encoding='utf-8') as f:
            statements = _parse_sql_statements(f.read())

        with conn.cursor() as cur:
            for stmt in statements:
                try:
                    cur.execute(stmt)
                    conn.commit()
                except pymysql.err.DatabaseError as e:
                    if e.args and e.args[0] in _IDEMPOTENT_ERRORS:
                        logger.info("    [跳过] 已存在或不存在（幂等）: %s", e.args[1])
                        conn.rollback()
                    else:
                        raise


# ── Mock 数据构造器 ───────────────────────────────────────────────────────────

def _list_table_ids(conn, table: str) -> list[int]:
    with conn.cursor() as cur:
        cur.execute(f"SELECT `id` FROM `{table}` ORDER BY `id`")
        return [row[0] for row in cur.fetchall()]


def _pick_id(ids: list[int], index: int, default: int = 0) -> int:
    if not ids:
        return default
    return ids[index % len(ids)]


def _insert_if_empty(conn, table: str, rows: list[dict], check_col: str = 'id'):
    """仅当表为空时批量插入；已有数据则返回表中全部 id（幂等）"""
    with conn.cursor() as cur:
        cur.execute(f"SELECT COUNT(*) FROM `{table}`")
        cnt = cur.fetchone()[0]
        if cnt > 0:
            existing_ids = _list_table_ids(conn, table)
            logger.info("  [跳过] %s 已有 %d 条，复用 ids: %s", table, cnt, existing_ids)
            return existing_ids

        if not rows:
            return []

        cols = list(rows[0].keys())
        placeholders = ', '.join(['%s'] * len(cols))
        col_clause = ', '.join(f'`{c}`' for c in cols)
        sql = f"INSERT INTO `{table}` ({col_clause}) VALUES ({placeholders})"

        values = [tuple(r[c] for c in cols) for r in rows]
        cur.executemany(sql, values)
        conn.commit()

        # pymysql executemany 后 lastrowid 是第一条插入行的 id（MySQL 标准行为）
        first_id = cur.lastrowid
        ids = list(range(first_id, first_id + len(rows)))
        logger.info("  [写入] %s 插入 %d 条，id: %s", table, len(rows), ids)
        return ids


def seed_regions(conn) -> list[int]:
    rows = [
        {'province': '北京市', 'city': '北京市', 'area': '海淀区', 'status': 1},
        {'province': '上海市', 'city': '上海市', 'area': '浦东新区', 'status': 1},
        {'province': '广东省', 'city': '深圳市', 'area': '南山区', 'status': 1},
    ]
    return _insert_if_empty(conn, 'region', rows)


def ensure_regions(conn) -> list[int]:
    """幂等补齐省市区（含天津），供异地演示地址使用"""
    rows = [
        {'province': '北京市', 'city': '北京市', 'area': '海淀区', 'status': 1},
        {'province': '上海市', 'city': '上海市', 'area': '浦东新区', 'status': 1},
        {'province': '广东省', 'city': '深圳市', 'area': '南山区', 'status': 1},
        {'province': '天津市', 'city': '天津市', 'area': '和平区', 'status': 1},
    ]
    inserted = 0
    with conn.cursor() as cur:
        for row in rows:
            cur.execute(
                """
                SELECT `id` FROM `region`
                WHERE `province` = %s AND `city` = %s AND `area` = %s AND `status` = 1
                LIMIT 1
                """,
                (row['province'], row['city'], row['area']),
            )
            if cur.fetchone():
                continue
            cur.execute(
                """
                INSERT INTO `region` (`province`, `city`, `area`, `status`)
                VALUES (%s, %s, %s, %s)
                """,
                (row['province'], row['city'], row['area'], row['status']),
            )
            inserted += 1
    if inserted:
        conn.commit()
        logger.info("  [写入] region 补齐 %d 条", inserted)
    return _list_table_ids(conn, 'region')


# 演示地点共用一张已在 CDN 上的图，避免详情页地点卡片空白。
DEMO_ADDRESS_IMG = 'address/beijingshihaidianquwudaokoudonglaishun.png'


def _address_seed_rows(region_ids: list[int]) -> list[dict]:
    region_beijing = _pick_id(region_ids, 0)
    region_shanghai = _pick_id(region_ids, 1)
    return [
        {
            'name': '北京五道口东来顺', 'description': '人均150 / 老北京涮肉',
            'region_id': region_beijing, 'longitude': 116.339, 'latitude': 40.003,
            'img_obj_name': DEMO_ADDRESS_IMG, 'status': 1,
        },
        {
            'name': '北京三里屯咖啡', 'description': '人均60 / 咖啡约会',
            'region_id': region_beijing, 'longitude': 116.455, 'latitude': 39.937,
            'img_obj_name': DEMO_ADDRESS_IMG, 'status': 1,
        },
        {
            'name': '北京国子监茶馆', 'description': '人均80 / 茶馆',
            'region_id': region_beijing, 'longitude': 116.417, 'latitude': 39.947,
            'img_obj_name': DEMO_ADDRESS_IMG, 'status': 1,
        },
        {
            'name': '北京什刹海小馆', 'description': '人均120 / 小馆',
            'region_id': region_beijing, 'longitude': 116.386, 'latitude': 39.941,
            'img_obj_name': DEMO_ADDRESS_IMG, 'status': 1,
        },
        {
            'name': '北京朝阳公园南门', 'description': '公园散步',
            'region_id': region_beijing, 'longitude': 116.482, 'latitude': 39.933,
            'img_obj_name': DEMO_ADDRESS_IMG, 'status': 1,
        },
        {
            'name': '上海陆家嘴星巴克', 'description': '人均60 / 咖啡约会',
            'region_id': region_shanghai, 'longitude': 121.499, 'latitude': 31.237,
            'img_obj_name': DEMO_ADDRESS_IMG, 'status': 1,
        },
    ]


def _tianjin_address_seed_rows(conn, region_ids: list[int]) -> list[dict]:
    region_tianjin = _region_id_by_city(conn, '天津市') or _pick_id(region_ids, 0)
    return [
        {
            'name': '天津滨江道咖啡', 'description': '人均50 / 咖啡约会',
            'region_id': region_tianjin, 'longitude': 117.176, 'latitude': 39.129,
            'img_obj_name': DEMO_ADDRESS_IMG, 'status': 1,
        },
        {
            'name': '天津意式风情区茶馆', 'description': '人均70 / 茶馆',
            'region_id': region_tianjin, 'longitude': 117.196, 'latitude': 39.134,
            'img_obj_name': DEMO_ADDRESS_IMG, 'status': 1,
        },
        {
            'name': '天津古文化街小馆', 'description': '人均90 / 小吃',
            'region_id': region_tianjin, 'longitude': 117.188, 'latitude': 39.142,
            'img_obj_name': DEMO_ADDRESS_IMG, 'status': 1,
        },
        {
            'name': '天津南开大学东门', 'description': '校园散步',
            'region_id': region_tianjin, 'longitude': 117.172, 'latitude': 39.103,
            'img_obj_name': DEMO_ADDRESS_IMG, 'status': 1,
        },
        {
            'name': '天津之眼河畔', 'description': '河边散步',
            'region_id': region_tianjin, 'longitude': 117.182, 'latitude': 39.154,
            'img_obj_name': DEMO_ADDRESS_IMG, 'status': 1,
        },
    ]


def _region_id_by_city(conn, city: str) -> int | None:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT `id` FROM `region` WHERE `city` = %s AND `status` = 1 ORDER BY `id` LIMIT 1",
            (city,),
        )
        row = cur.fetchone()
    return row[0] if row else None


def _all_address_seed_rows(conn, region_ids: list[int]) -> list[dict]:
    return _address_seed_rows(region_ids) + _tianjin_address_seed_rows(conn, region_ids)


def seed_addresses(conn, region_ids: list[int]) -> list[int]:
    return _insert_if_empty(conn, 'address', _address_seed_rows(region_ids))


def _needs_address_img_fill(existing_img, seed_img):
    return bool(seed_img) and not (existing_img or '').strip()


def _address_id_img_by_names(conn, names):
    """一次取出 name -> (id, img_obj_name)。"""
    if not names:
        return {}
    placeholders = ", ".join(["%s"] * len(names))
    with conn.cursor() as cur:
        cur.execute(
            "SELECT `name`, `id`, `img_obj_name` FROM `address` "
            "WHERE `status`=1 AND `name` IN (" + placeholders + ")",
            tuple(names),
        )
        return {row[0]: (row[1], row[2]) for row in cur.fetchall()}


def ensure_addresses(conn, region_ids: list[int]) -> list[int]:
    """按 mock 地点名称幂等补齐地址，返回 seed 顺序的 id 列表（供 activity 引用）"""
    rows = _all_address_seed_rows(conn, region_ids)
    existing = _address_id_img_by_names(conn, [row['name'] for row in rows])
    ordered_ids = []
    inserted = 0
    fill_params = []
    with conn.cursor() as cur:
        for row in rows:
            found = existing.get(row['name'])
            if found:
                address_id, img_obj_name = found
                ordered_ids.append(address_id)
                if _needs_address_img_fill(img_obj_name, row.get('img_obj_name')):
                    fill_params.append((row['img_obj_name'], address_id))
                continue
            cols = list(row.keys())
            placeholders = ', '.join(['%s'] * len(cols))
            col_clause = ', '.join(f'`{c}`' for c in cols)
            cur.execute(
                f"INSERT INTO `address` ({col_clause}) VALUES ({placeholders})",
                tuple(row[c] for c in cols),
            )
            ordered_ids.append(cur.lastrowid)
            inserted += 1
        if fill_params:
            cur.executemany(
                "UPDATE `address` SET `img_obj_name`=%s WHERE `id`=%s",
                fill_params,
            )
    img_filled = len(fill_params)
    if inserted or img_filled:
        conn.commit()
        logger.info(
            "  [写入] address mock 地点 新增=%s 补图=%s ids=%s",
            inserted, img_filled, ordered_ids,
        )
    else:
        logger.info("  [跳过] address mock 地点已齐全，ids: %s", ordered_ids)
    return ordered_ids


SEAT_BOY = MODEL_SEX_MALE_INDEX
SEAT_GIRL = MODEL_SEX_FEMALE_INDEX
MOCK_UNION_PREFIX = 'mock-union-'

# 伪造账号。前三个保持原手机号，后面几个专门用来测匹配过滤。
SEX_MALE = 1
SEX_FEMALE = 2
HOME_BEIJING = "北京"
HOME_SHANGHAI = "上海"
HOME_TIANJIN = "天津"
HOME_ALL = "全部"

# 故意写长，方便本地看资料板折行、缩字和点击全文弹层。
DEMO_LONG_HOME = (
    "北京市海淀区中关村大街与北四环交汇处附近，平时主要在上地、西二旗和五道口活动"
)
DEMO_LONG_MAJOR = (
    "应用心理学（认知神经与用户研究方向），本科阶段还修过交互设计和基础统计学相关课程"
)
DEMO_LONG_JOB = (
    "互联网产品经理，负责本地生活与线下见面撮合相关需求，日常兼顾数据分析、运营协作和客服反馈整理"
)
DEMO_LONG_HOBBY = (
    "周末喜欢城市徒步和轻装登山，平时也逛独立书店、看展览，偶尔听现场音乐会，接受慢热但持续的相处节奏"
)
DEMO_LONG_REQ_HOME = (
    "希望对方籍贯或常住地在京津冀一带，方便周末见面；不排斥短期出差城市，但暂时不方便长期异地"
)
DEMO_LONG_REQ_MAJOR = (
    "专业不限，理工或人文都可以，更在意表达清楚、愿意一起尝试新事物，能把复杂事情说简单更好"
)
DEMO_LONG_REQ_JOB = (
    "工作稳定即可，互联网、教育、科研、设计相关都欢迎；希望作息相对规律，方便约定线下见面时间"
)
DEMO_LONG_REQ_HOBBY = (
    "希望至少有一项可以一起做的兴趣，比如徒步、读书会、看展或轻度运动；也接受各自保留独处时间"
)

PHONE_BOY_BEIJING = "13800000001"
PHONE_GIRL_BEIJING = "13800000002"
PHONE_BOY_SHANGHAI = "13800000003"
# 每次 seed 都覆盖写，保证本地长文案演示不被旧短文案卡住。
OVERWRITE_MOCK_PROFILE_PHONES = frozenset((PHONE_GIRL_BEIJING,))
PHONE_GIRL_MATCH_TIANJIN = "13800000011"
PHONE_GIRL_REQUIRE_SHANGHAI = "13800000012"
PHONE_GIRL_REQUIRE_SHORT = "13800000013"
PHONE_GIRL_REQUIRE_OLDER = "13800000014"

MOCK_PASSPORT_PHONES = (
    PHONE_BOY_BEIJING,
    PHONE_GIRL_BEIJING,
    PHONE_BOY_SHANGHAI,
    PHONE_GIRL_MATCH_TIANJIN,
    PHONE_GIRL_REQUIRE_SHANGHAI,
    PHONE_GIRL_REQUIRE_SHORT,
    PHONE_GIRL_REQUIRE_OLDER,
)

# 数字是单值，二元组是期望区间，字符串是籍贯。没写的维度表示不限。
MOCK_PROFILE_BY_PHONE = {
    PHONE_BOY_BEIJING: {
        "info": {"sex": SEX_MALE, "birth_year": 1996, "height": 178, "weight": 70, "home_region": HOME_BEIJING},
        "requirement": {
            "sex": SEX_FEMALE, "birth_year": (1993, 2003), "height": (158, 175),
            "weight": (45, 65), "home_region": HOME_BEIJING,
        },
    },
    PHONE_GIRL_BEIJING: {
        "info": {
            "sex": SEX_FEMALE, "birth_year": 1998, "height": 163, "weight": 52,
            "home_region": DEMO_LONG_HOME,
            "education": MODEL_EDUCATION_985_INDEX,
            "major": DEMO_LONG_MAJOR,
            "job": DEMO_LONG_JOB,
            "hobby": DEMO_LONG_HOBBY,
        },
        # 期望侧只保留匹配探针已用的维度；展示用的学历/职业等只写 info，避免把可加入场次滤掉。
        "requirement": {
            "sex": SEX_MALE, "birth_year": (1990, 2000), "height": (170, 190),
            "weight": (60, 90), "home_region": HOME_BEIJING,
        },
    },
    PHONE_BOY_SHANGHAI: {
        "info": {"sex": SEX_MALE, "birth_year": 1995, "height": 175, "weight": 75, "home_region": HOME_SHANGHAI},
        "requirement": {
            "sex": SEX_FEMALE, "birth_year": (1995, 2005), "height": (155, 170),
            "home_region": HOME_ALL,
        },
    },
    PHONE_GIRL_MATCH_TIANJIN: {
        "info": {"sex": SEX_FEMALE, "birth_year": 1997, "height": 165, "weight": 50, "home_region": HOME_TIANJIN},
        "requirement": {
            "sex": SEX_MALE, "birth_year": (1992, 2000), "height": (175, 185),
            "weight": (60, 80), "home_region": HOME_BEIJING,
        },
    },
    PHONE_GIRL_REQUIRE_SHANGHAI: {
        "info": {"sex": SEX_FEMALE, "birth_year": 1999, "height": 168, "weight": 55, "home_region": HOME_SHANGHAI},
        "requirement": {
            "sex": SEX_MALE, "birth_year": (1990, 2002), "height": (165, 185),
            "weight": (50, 80), "home_region": HOME_SHANGHAI,
        },
    },
    PHONE_GIRL_REQUIRE_SHORT: {
        "info": {"sex": SEX_FEMALE, "birth_year": 1996, "height": 160, "weight": 48, "home_region": HOME_BEIJING},
        "requirement": {
            "sex": SEX_MALE, "birth_year": (1990, 2000), "height": (155, 168),
            "weight": (40, 70), "home_region": HOME_ALL,
        },
    },
    PHONE_GIRL_REQUIRE_OLDER: {
        "info": {"sex": SEX_FEMALE, "birth_year": 2000, "height": 170, "weight": 58, "home_region": HOME_BEIJING},
        "requirement": {
            "sex": SEX_MALE, "birth_year": (1990, 1994), "height": (170, 190),
            "weight": (60, 85), "home_region": HOME_ALL,
        },
    },
}


def _wx_pepper():
    secret = os.environ.get('WX_SECRET', '')
    if not secret:
        raise RuntimeError('WX_SECRET 为空，无法计算活动盲索引')
    return secret


def _mock_unionid(phone):
    return MOCK_UNION_PREFIX + phone


def _redis_client():
    host = os.environ.get('REDIS_HOST', '127.0.0.1')
    port = int(os.environ.get('REDIS_PORT') or os.environ.get('REDIS_EXPOSE_PORT') or 6379)
    return redis.StrictRedis(host=host, port=port, password=os.environ.get('REDIS_PASSWORD') or None)


def _remember_runtime_union(client, passport_id, unionid):
    client.set(RUNTIME_UNION_KEY % int(passport_id), unionid, ex=RUNTIME_UNION_TTL_SEC)


def _runtime_union(passport_id):
    """登录时写入的 unionid。库里的封存值解不开。"""
    if not passport_id:
        return ''
    value = _redis_client().get(RUNTIME_UNION_KEY % int(passport_id))
    if isinstance(value, bytes):
        value = value.decode('utf-8')
    return value or ''


def _mock_union_by_passport(conn):
    id_by_phone = _passport_id_by_phones(conn, list(MOCK_PASSPORT_PHONES))
    return {passport_id: _mock_unionid(phone) for phone, passport_id in id_by_phone.items()}


def seed_runtime_unions(conn):
    """把演示 unionid 放进 Redis。库里只留查找值，列表才能解开资料和座位。"""
    union_by_passport = _mock_union_by_passport(conn)
    if len(union_by_passport) != len(MOCK_PASSPORT_PHONES):
        raise RuntimeError('演示账号不齐，无法写入运行时身份密钥')
    client = _redis_client()
    for passport_id, unionid in union_by_passport.items():
        _remember_runtime_union(client, passport_id, unionid)
    logger.info("  [写入] 运行时身份密钥 %d 个", len(union_by_passport))


def seed_passports(conn) -> list[int]:
    rows = [
        {'phone': '', 'unionid': union_lookup(_mock_unionid(phone)), 'status': 1}
        for phone in MOCK_PASSPORT_PHONES
    ]
    return _insert_if_empty(conn, 'passport', rows)


def ensure_mock_passports(conn):
    """按演示 unionid 查找值补齐。手机号不入库。"""
    existing = _passport_id_by_phones(conn, list(MOCK_PASSPORT_PHONES))
    missing = [
        (union_lookup(_mock_unionid(phone)),)
        for phone in MOCK_PASSPORT_PHONES
        if phone not in existing
    ]
    if not missing:
        logger.info("  [跳过] mock passport 已齐全")
        return
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO `passport` (`phone`, `unionid`, `status`) VALUES ('', %s, 1)",
            missing,
        )
    conn.commit()
    logger.info("  [写入] passport 补齐 %d 个", len(missing))


def seed_profile_attrs(conn):
    """mock 资料：默认补缺；OVERWRITE_MOCK_PROFILE_PHONES 覆盖写入长文案。"""
    id_by_phone = _passport_id_by_phones(conn, list(MOCK_PROFILE_BY_PHONE))
    union_by_passport = _mock_union_by_passport(conn)
    missing_specs = []
    for phone, profile in MOCK_PROFILE_BY_PHONE.items():
        passport_id = id_by_phone.get(phone)
        if not passport_id:
            logger.warning("  [跳过] 无账号，无法写资料 phone=%s", phone)
            continue
        dims = _expand_profile(profile)
        if phone in OVERWRITE_MOCK_PROFILE_PHONES:
            _overwrite_one_profile(conn, passport_id, union_by_passport.get(passport_id), dims)
            continue
        missing_specs.append((passport_id, dims))
    _insert_missing_profiles(conn, missing_specs)


def _fmt_time(dt: datetime.datetime) -> str:
    return dt.strftime('%Y-%m-%d %H:%M:%S')


def seed_activities(conn, passport_ids: list[int], address_ids: list[int]) -> list[int]:
    """首页演示：两周内场次 + 双心/实心/心碎常驻场景。席位只写密文。"""
    if not address_ids:
        logger.warning("  [跳过] activity seed：无可用 address_id")
        return []
    _require_empty(conn, 'activity')

    now = datetime.datetime.now()
    p0, p1, p2 = _pick_id(passport_ids, 0), _pick_id(passport_ids, 1), _pick_id(passport_ids, 2)
    aid = lambda i: _pick_id(address_ids, i)
    rows = [
        {
            'address_id': aid(0),
            'start_time': _fmt_time(now + datetime.timedelta(hours=1)),
            'boy_passport_id': 0, 'girl_passport_id': 0,
            'state': 0, 'boy_meet_result': 0, 'girl_meet_result': 0, 'status': 1,
        },
        {
            'address_id': aid(1),
            'start_time': _fmt_time(now + datetime.timedelta(hours=2)),
            'boy_passport_id': 0, 'girl_passport_id': 0,
            'state': 0, 'boy_meet_result': 0, 'girl_meet_result': 0, 'status': 1,
        },
        {
            'address_id': aid(2),
            'start_time': _fmt_time(now + datetime.timedelta(days=2, hours=3)),
            'boy_passport_id': 0, 'girl_passport_id': 0,
            'state': 0, 'boy_meet_result': 0, 'girl_meet_result': 0, 'status': 1,
        },
        {
            'address_id': aid(0),
            'start_time': _fmt_time(now + datetime.timedelta(days=3)),
            'boy_passport_id': p0, 'girl_passport_id': p1,
            'state': 100, 'boy_meet_result': 0, 'girl_meet_result': 0, 'status': 1,
        },
        {
            'address_id': aid(3),
            'start_time': _fmt_time(now + datetime.timedelta(days=5)),
            'boy_passport_id': p0, 'girl_passport_id': 0,
            'state': 1, 'boy_meet_result': 0, 'girl_meet_result': 0, 'status': 1,
        },
        {
            'address_id': aid(1),
            'start_time': _fmt_time(now - datetime.timedelta(days=2)),
            'boy_passport_id': p2, 'girl_passport_id': p1,
            'state': 100, 'boy_meet_result': 1, 'girl_meet_result': 1, 'status': 1,
        },
        {
            'address_id': aid(4),
            'start_time': _fmt_time(now - datetime.timedelta(days=1)),
            'boy_passport_id': p0, 'girl_passport_id': p1,
            'state': 100, 'boy_meet_result': 100, 'girl_meet_result': 0, 'status': 1,
        },
        {
            'address_id': aid(2),
            'start_time': _fmt_time(now + datetime.timedelta(days=10)),
            'boy_passport_id': 0, 'girl_passport_id': 0,
            'state': 0, 'boy_meet_result': 0, 'girl_meet_result': 0, 'status': 1,
        },
        {
            'address_id': aid(3),
            'start_time': _fmt_time(now + datetime.timedelta(minutes=35)),
            'boy_passport_id': 0, 'girl_passport_id': 0,
            'state': 0, 'boy_meet_result': 0, 'girl_meet_result': 0, 'status': 1,
        },
        {
            'address_id': aid(4),
            'start_time': _fmt_time(now + datetime.timedelta(minutes=50)),
            'boy_passport_id': 0, 'girl_passport_id': 0,
            'state': 0, 'boy_meet_result': 0, 'girl_meet_result': 0, 'status': 1,
        },
        {
            'address_id': aid(1),
            'start_time': _fmt_time(now + datetime.timedelta(minutes=75)),
            'boy_passport_id': 0, 'girl_passport_id': 0,
            'state': 0, 'boy_meet_result': 0, 'girl_meet_result': 0, 'status': 1,
        },
        {
            'address_id': aid(0),
            'start_time': _fmt_time(now + datetime.timedelta(minutes=100)),
            'boy_passport_id': 0, 'girl_passport_id': 0,
            'state': 0, 'boy_meet_result': 0, 'girl_meet_result': 0, 'status': 1,
        },
    ]
    occupants = [(row['boy_passport_id'], row['girl_passport_id']) for row in rows]
    for row in rows:
        row['boy_passport_id'] = 0
        row['girl_passport_id'] = 0
    activity_ids = _insert_if_empty(conn, 'activity', rows)
    _seal_meeting_seats(conn, list(zip(activity_ids, occupants)))
    return activity_ids


def _address_id_by_name(conn, name: str) -> int | None:
    return _address_id_by_names(conn, [name]).get(name)


def _address_id_by_names(conn, names) -> dict:
    if not names:
        return {}
    placeholders = ", ".join(["%s"] * len(names))
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT `name`, `id` FROM `address` WHERE `status`=1 AND `name` IN ({placeholders})",
            tuple(names),
        )
        return {row[0]: row[1] for row in cur.fetchall()}


def _upsert_demo_empty_activity(conn, address_id: int, start: datetime.datetime) -> int | None:
    """刷新该地点最近一条空闲场次的开始时间（便于每次 init 后都能在首页看到无心）"""
    start_str = _fmt_time(start)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT `id` FROM `activity`
            WHERE `address_id` = %s AND `state` = 0
              AND `boy_passport_id` = 0 AND `girl_passport_id` = 0 AND `status` = 1
            ORDER BY `start_time` DESC
            LIMIT 1
            """,
            (address_id,),
        )
        row = cur.fetchone()
        if row:
            activity_id = row[0]
            cur.execute(
                "UPDATE `activity` SET `start_time` = %s WHERE `id` = %s",
                (start_str, activity_id),
            )
            return activity_id
        cur.execute(
            """
            INSERT INTO `activity` (
                address_id, start_time, boy_passport_id, girl_passport_id,
                state, boy_meet_result, girl_meet_result, status
            ) VALUES (%s, %s, 0, 0, 0, 0, 0, 1)
            """,
            (address_id, start_str),
        )
        return cur.lastrowid


def ensure_empty_slot_activities(conn, address_ids: list[int]) -> list[int]:
    """补充/刷新空闲（无心）场次：天津演示点 + 北京点，开始时间落在未来 1 小时内"""
    now = datetime.datetime.now()
    touched_ids = []

    tianjin_slots = [
        ('天津滨江道咖啡', datetime.timedelta(minutes=16)),
        ('天津意式风情区茶馆', datetime.timedelta(minutes=28)),
        ('天津古文化街小馆', datetime.timedelta(minutes=40)),
        ('天津南开大学东门', datetime.timedelta(minutes=50)),
        ('天津之眼河畔', datetime.timedelta(minutes=58)),
    ]
    for name, delta in tianjin_slots:
        address_id = _address_id_by_name(conn, name)
        if not address_id:
            logger.warning("  [跳过] 无心场次：未找到地址 %s", name)
            continue
        activity_id = _upsert_demo_empty_activity(conn, address_id, now + delta)
        if activity_id:
            touched_ids.append(activity_id)

    if address_ids:
        legacy_slots = [
            (_pick_id(address_ids, 2), datetime.timedelta(minutes=40)),
            (_pick_id(address_ids, 3), datetime.timedelta(minutes=55)),
        ]
        for address_id, delta in legacy_slots:
            activity_id = _upsert_demo_empty_activity(conn, address_id, now + delta)
            if activity_id:
                touched_ids.append(activity_id)

    if touched_ids:
        conn.commit()
        logger.info("  [写入] activity 刷新无心场次 %d 条，id: %s", len(touched_ids), touched_ids)
    else:
        logger.info("  [跳过] activity 无心场次未更新")
    return touched_ids


def seed_shares(conn, passport_ids: list[int]) -> list[int]:
    rows = [
        {'share_passport_id': passport_ids[0], 'accept_passport_id': passport_ids[2], 'status': 1},
    ]
    return _insert_if_empty(conn, 'share', rows)


# ── 当前登录用户的可测数据 ─────────────────────────────────────────────────────

OPPOSITE_PHONE = PHONE_GIRL_BEIJING
LOGIN_BIRTH_YEAR = 1996
LOGIN_HEIGHT = 178
LOGIN_WEIGHT = 70
STATE_INVITING = 1
STATE_SUCCESS = 100
MEET_RESULT_FIT = 1
MEET_RESULT_UNFIT = 100
MINUTES_PER_DAY = 24 * 60

# 地址名, 邀请人手机号, 相对现在的分钟, 给日志看的预期。
# 登录用户按男、1996、178cm、70kg、籍贯北京来填。附近的单心/无心要落在 1 小时内。
MATCH_PROBE_SCENES = (
    ("北京朝阳公园南门", PHONE_GIRL_MATCH_TIANJIN, 35, "北京侧应出现单心"),
    ("北京国子监茶馆", PHONE_GIRL_REQUIRE_SHANGHAI, 45, "应被滤掉：期望籍贯上海"),
    ("北京什刹海小馆", PHONE_GIRL_REQUIRE_SHORT, 60, "应被滤掉：期望身高155-168"),
    ("天津滨江道咖啡", PHONE_GIRL_MATCH_TIANJIN, 40, "天津侧应出现单心"),
    ("天津南开大学东门", PHONE_GIRL_REQUIRE_OLDER, 50, "应被滤掉：期望出生年1990-1994"),
)

# 地址名, 相对现在的分钟, 我是否占男方席位, 对方是否占女方席位, state, 男方结果, 女方结果
LOGIN_DEMO_SCENES = (
    ('天津古文化街小馆', 3 * MINUTES_PER_DAY, True, True, STATE_SUCCESS, 0, 0),
    ('天津南开大学东门', -2 * MINUTES_PER_DAY, True, True, STATE_SUCCESS, 0, MEET_RESULT_FIT),
    ('天津之眼河畔', -6 * MINUTES_PER_DAY, True, True, STATE_SUCCESS, MEET_RESULT_UNFIT, 0),
    ('北京三里屯咖啡', 55, False, True, STATE_INVITING, 0, 0),
    ('天津意式风情区茶馆', 50, False, True, STATE_INVITING, 0, 0),
)


def _passport_id_by_sql(conn, sql, params):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        row = cur.fetchone()
    return row[0] if row else None


def _passport_id_by_phones(conn, phones):
    """演示账号用 unionid 查找值找人。手机号只作为种子里的别名，不写入数据库。"""
    if not phones:
        return {}
    key_by_phone = {
        phone: union_lookup(_mock_unionid(phone))
        for phone in phones
        if phone in MOCK_PASSPORT_PHONES
    }
    if not key_by_phone:
        return {}
    placeholders = ", ".join(["%s"] * len(key_by_phone))
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT `unionid`, `id` FROM `passport` WHERE `status`=1 AND `unionid` IN ({placeholders})",
            tuple(key_by_phone.values()),
        )
        id_by_key = {row[0]: row[1] for row in cur.fetchall()}
    return {
        phone: id_by_key[union_key]
        for phone, union_key in key_by_phone.items()
        if union_key in id_by_key
    }


def _expand_profile(profile):
    dims = []
    for scope in ("info", "requirement"):
        for dim_key, value in profile.get(scope, {}).items():
            dims.append(_pack_profile_dim(scope, dim_key, value))
    return dims


def _pack_profile_dim(scope, dim_key, value):
    if isinstance(value, tuple):
        return (scope, dim_key, value[0], value[1], "")
    if isinstance(value, int):
        return (scope, dim_key, value, 0, "")
    return (scope, dim_key, 0, 0, value)


def _dims_not_in(dims, existing):
    existing = existing or set()
    return [dim for dim in dims if (dim[0], dim[1]) not in existing]


def _existing_profile_keys_for(conn, passport_ids):
    """一次取出多个账号已有的 (scope, dim_key)。"""
    ids = [passport_id for passport_id in passport_ids if passport_id]
    if not ids:
        return {}
    placeholders = ", ".join(["%s"] * len(ids))
    with conn.cursor() as cur:
        cur.execute(
            "SELECT `passport_id`, `scope`, `dim_key` FROM `profile_attr` "
            "WHERE `status`=1 AND `passport_id` IN (" + placeholders + ")",
            tuple(ids),
        )
        by_passport = {}
        for passport_id, scope, dim_key in cur.fetchall():
            by_passport.setdefault(passport_id, set()).add((scope, dim_key))
    return by_passport


def _existing_profile_keys(conn, passport_id):
    return _existing_profile_keys_for(conn, [passport_id]).get(passport_id, set())


def _insert_missing_profiles(conn, specs):
    """按演示 unionid 写入资料密文。已有维度不覆盖，明文列保持空。"""
    specs = list(specs or [])
    union_by_passport = _mock_union_by_passport(conn)
    existing_by_passport = _existing_profile_keys_for(
        conn, [passport_id for passport_id, _ in specs],
    )
    written = 0
    with conn.cursor() as cur:
        for passport_id, dims in specs:
            material = union_by_passport.get(passport_id)
            if not material:
                logger.error("没有演示身份密钥，跳过资料 passport=%s", passport_id)
                continue
            missing = _dims_not_in(dims, existing_by_passport.get(passport_id))
            if not missing:
                continue
            written += _write_profile_cipher(cur, passport_id, material, missing)
    conn.commit()
    logger.info("  [写入] profile_attr 密文 %d 行", written)


def _seal_dim_cipher(material, value_min, value_max, value_text):
    payload = {'value_min': value_min, 'value_max': value_max, 'value_text': value_text}
    nonce, cipher = seal_json(material, payload)
    if open_json(material, nonce, cipher) != payload:
        raise RuntimeError('资料密文无法按原值解开')
    return nonce, cipher


def _insert_sealed_dim(cur, passport_id, scope, dim_key, nonce, cipher):
    cur.execute(
        """
        INSERT INTO `profile_attr` (
            `passport_id`, `scope`, `dim_key`,
            `value_min`, `value_max`, `value_text`,
            `value_nonce`, `value_cipher`, `status`
        ) VALUES (%s, %s, %s, 0, 0, '', %s, %s, 1)
        """,
        (passport_id, scope, dim_key, nonce, cipher),
    )


def _write_profile_cipher(cur, passport_id, material, dims):
    written = 0
    for scope, dim_key, value_min, value_max, value_text in dims:
        nonce, cipher = _seal_dim_cipher(material, value_min, value_max, value_text)
        _insert_sealed_dim(cur, passport_id, scope, dim_key, nonce, cipher)
        written += 1
    return written


def _upsert_profile_cipher(cur, passport_id, material, dims):
    """有则覆盖密文，无则插入。用于刷新演示长文案。"""
    written = 0
    for scope, dim_key, value_min, value_max, value_text in dims:
        nonce, cipher = _seal_dim_cipher(material, value_min, value_max, value_text)
        cur.execute(
            """
            UPDATE `profile_attr`
            SET `value_min`=0, `value_max`=0, `value_text`='',
                `value_nonce`=%s, `value_cipher`=%s, `status`=1
            WHERE `passport_id`=%s AND `scope`=%s AND `dim_key`=%s
            """,
            (nonce, cipher, passport_id, scope, dim_key),
        )
        if cur.rowcount:
            written += 1
            continue
        _insert_sealed_dim(cur, passport_id, scope, dim_key, nonce, cipher)
        written += 1
    return written


def _overwrite_one_profile(conn, passport_id, material, dims):
    if not material:
        logger.error("没有演示身份密钥，跳过覆盖资料 passport=%s", passport_id)
        return
    with conn.cursor() as cur:
        written = _upsert_profile_cipher(cur, passport_id, material, dims)
    conn.commit()
    logger.info("  [覆盖] profile_attr 密文 passport=%s rows=%s", passport_id, written)


def _require_empty(conn, table):
    with conn.cursor() as cur:
        cur.execute(f"SELECT COUNT(*) FROM `{table}`")
        count = cur.fetchone()[0]
    if count:
        raise RuntimeError('%s 仍有 %s 条，拒绝在旧数据上补写' % (table, count))


def _seal_meeting_seats(conn, seated, extra_unions=None):
    """活动表上的护照编号保持 0，座位写进 activity_seat 密文。"""
    union_by_passport = _mock_union_by_passport(conn)
    if extra_unions:
        union_by_passport.update(extra_unions)
    pepper = _wx_pepper()
    written = 0
    with conn.cursor() as cur:
        for activity_id, occupants in seated:
            boy_id, girl_id = occupants
            written += _insert_seat(cur, union_by_passport, pepper, activity_id, boy_id, SEAT_BOY)
            written += _insert_seat(cur, union_by_passport, pepper, activity_id, girl_id, SEAT_GIRL)
    conn.commit()
    logger.info("  [写入] activity_seat 密文 %d 个", written)


def _insert_seat(cur, union_by_passport, pepper, activity_id, passport_id, role):
    if not passport_id:
        return 0
    material = union_by_passport.get(passport_id)
    slot = activity_slot_key(activity_id, pepper)
    if not material or not slot:
        raise RuntimeError('无法封存活动座位 activity=%s passport=%s' % (activity_id, passport_id))
    payload = {'activity_id': int(activity_id), 'role': int(role)}
    nonce, cipher = seal_json(material, payload)
    if open_json(material, nonce, cipher) != payload:
        raise RuntimeError('座位密文无法按原值解开')
    cur.execute(
        """
        INSERT INTO `activity_seat` (`passport_id`, `slot_key`, `nonce`, `cipher_text`, `status`)
        VALUES (%s, %s, %s, %s, 1)
        """,
        (passport_id, slot, nonce, cipher),
    )
    return 1


def _login_user_profile():
    return {
        "info": {
            "sex": SEX_MALE,
            "birth_year": LOGIN_BIRTH_YEAR,
            "height": LOGIN_HEIGHT,
            "weight": LOGIN_WEIGHT,
            "home_region": DEMO_LONG_HOME,
            "education": MODEL_EDUCATION_211_INDEX,
            "major": DEMO_LONG_MAJOR,
            "job": DEMO_LONG_JOB,
            "hobby": DEMO_LONG_HOBBY,
        },
        "requirement": {
            "sex": SEX_FEMALE,
            "birth_year": (1994, 2001),
            "height": (155, 175),
            "weight": (45, 65),
            "home_region": DEMO_LONG_REQ_HOME,
            "education": (MODEL_EDUCATION_985_INDEX, MODEL_EDUCATION_FIRST_TIER_INDEX),
            "major": DEMO_LONG_REQ_MAJOR,
            "job": DEMO_LONG_REQ_JOB,
            "hobby": DEMO_LONG_REQ_HOBBY,
        },
    }


def _fill_login_user_profile(conn, passport_id, material):
    """补缺并覆盖长文案演示维度，方便本地反复看折行效果。"""
    dims = _expand_profile(_login_user_profile())
    with conn.cursor() as cur:
        written = _upsert_profile_cipher(cur, passport_id, material, dims)
    conn.commit()
    logger.info("  [写入] 登录用户资料密文 passport=%s rows=%s", passport_id, written)


def _upsert_login_scene(conn, address_id, boy_id, girl_id, state, boy_result, girl_result, start, extra_unions=None):
    """新建一场。席位只进密文，活动表上的护照编号保持 0。"""
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO `activity` (
                address_id, start_time, boy_passport_id, girl_passport_id,
                state, boy_meet_result, girl_meet_result, status
            ) VALUES (%s, %s, 0, 0, %s, %s, %s, 1)
            """,
            (address_id, _fmt_time(start), state, boy_result, girl_result),
        )
        activity_id = cur.lastrowid
    _seal_meeting_seats(conn, [(activity_id, (boy_id, girl_id))], extra_unions)
    return activity_id


def ensure_match_probe_activities(conn) -> list[int]:
    """女方已入座的邀请。登录用户是男、籍贯北京时，只有落在期望里的场次会变成单心。"""
    id_by_phone = _passport_id_by_phones(conn, [phone for _, phone, _, _ in MATCH_PROBE_SCENES])
    address_by_name = _address_id_by_names(conn, [name for name, _, _, _ in MATCH_PROBE_SCENES])
    now = datetime.datetime.now()
    activity_ids = []
    for address_name, phone, minutes, reason in MATCH_PROBE_SCENES:
        address_id = address_by_name.get(address_name)
        girl_id = id_by_phone.get(phone)
        if not address_id or not girl_id:
            logger.warning("  [跳过] 匹配探针 %s phone=%s", address_name, phone)
            continue
        activity_id = _upsert_login_scene(
            conn, address_id, 0, girl_id, STATE_INVITING, 0, 0,
            now + datetime.timedelta(minutes=minutes),
        )
        if activity_id:
            activity_ids.append(activity_id)
            logger.info("  [写入] 匹配探针 activity=%s %s | %s", activity_id, address_name, reason)
    conn.commit()
    return activity_ids


def _current_login_passport_id(conn):
    mock_keys = [union_lookup(_mock_unionid(phone)) for phone in MOCK_PASSPORT_PHONES]
    placeholders = ", ".join(["%s"] * len(mock_keys))
    return _passport_id_by_sql(
        conn,
        "SELECT `id` FROM `passport` WHERE `status`=1 "
        f"AND (`unionid` IS NULL OR `unionid` NOT IN ({placeholders})) "
        "ORDER BY `id` DESC LIMIT 1",
        tuple(mock_keys),
    )


def ensure_login_user_demo(conn) -> list[int]:
    """给最近一个真实登录用户补资料，并挂上各状态活动。座位用他的运行时密钥加密。"""
    passport_id = _current_login_passport_id(conn)
    if not passport_id:
        logger.info("  [跳过] 还没有真实登录用户")
        return []
    material = _runtime_union(passport_id)
    if not material:
        logger.error("真实用户没有运行时身份密钥，无法伪造资料和座位 passport=%s", passport_id)
        return []
    opposite_id = _passport_id_by_phones(conn, [OPPOSITE_PHONE]).get(OPPOSITE_PHONE)
    if not opposite_id:
        logger.error("缺少对方演示账号，无法挂活动")
        return []
    _fill_login_user_profile(conn, passport_id, material)
    extra_unions = {passport_id: material}

    now = datetime.datetime.now()
    activity_ids = []
    for address_name, minutes, boy_is_me, girl_is_opp, state, boy_result, girl_result in LOGIN_DEMO_SCENES:
        address_id = _address_id_by_name(conn, address_name)
        if not address_id:
            logger.warning("  [跳过] 登录用户场次 %s", address_name)
            continue
        boy_id = passport_id if boy_is_me else 0
        girl_id = opposite_id if girl_is_opp else 0
        activity_id = _upsert_login_scene(
            conn, address_id, boy_id, girl_id, state, boy_result, girl_result,
            now + datetime.timedelta(minutes=minutes),
            extra_unions,
        )
        if activity_id:
            activity_ids.append(activity_id)
    conn.commit()
    logger.info(
        "  [写入] 登录用户场次 passport_id=%s opposite=%s activity=%s",
        passport_id, opposite_id, activity_ids,
    )
    return activity_ids


def seed_current_user(conn):
    """不清空已有演示数据。补对方演示账号与资料，再给当前真实账号挂可看详情的场次。"""
    if not _current_login_passport_id(conn):
        raise RuntimeError('还没有真实登录用户，微信登录后再补')
    region_ids = ensure_regions(conn)
    address_ids = ensure_addresses(conn, region_ids)
    ensure_mock_passports(conn)
    seed_runtime_unions(conn)
    seed_profile_attrs(conn)
    ensure_empty_slot_activities(conn, address_ids)
    activity_ids = ensure_login_user_demo(conn)
    if not activity_ids:
        raise RuntimeError('当前账号的演示活动没有写上')
    _assert_no_plaintext(conn)


# ── 主流程 ─────────────────────────────────────────────────────────────────────

def _refuse_reset_on_online():
    """清库只允许在开发库上做。线上一旦误跑就是整库用户数据丢失。"""
    _load_env_file()
    refuse_if_online(os.environ.get('SERVER_ENV', ''))


def prepare_schema_and_places(conn):
    """建表、迁移、补地区和地点。全部幂等，不删除任何用户数据。"""
    logger.info("=== Step 1: 执行 DDL（幂等）===")
    run_ddl(conn)

    logger.info("=== Step 1.5: 执行增量迁移 ===")
    run_migrations(conn)

    seed_regions(conn)
    region_ids = ensure_regions(conn)
    seed_addresses(conn, region_ids)
    return region_ids


def reset_and_seed_demo(conn, region_ids):
    """清空用户与活动数据，按密文重写演示数据。只在开发库上使用。"""
    logger.info("=== Step 2: 清空旧用户数据并按密文重写 ===")
    wipe_user_state(conn, _redis_client())
    address_ids = ensure_addresses(conn, region_ids)
    passport_ids = seed_passports(conn)
    ensure_mock_passports(conn)
    seed_runtime_unions(conn)
    seed_profile_attrs(conn)
    seed_activities(conn, passport_ids, address_ids)
    ensure_empty_slot_activities(conn, address_ids)
    seed_shares(conn, passport_ids)
    ensure_match_probe_activities(conn)
    ensure_login_user_demo(conn)
    _assert_no_plaintext(conn)


def main(reset_demo=False):
    if reset_demo:
        _refuse_reset_on_online()
    conn = _connect()
    try:
        region_ids = prepare_schema_and_places(conn)
        if reset_demo:
            reset_and_seed_demo(conn, region_ids)
        logger.info("=== 初始化完成 ===")
        _print_summary(conn)
    finally:
        conn.close()


def _assert_no_plaintext(conn):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) FROM `activity` WHERE `boy_passport_id`<>0 OR `girl_passport_id`<>0"
        )
        plain_seats = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*) FROM `profile_attr`
            WHERE `value_text`<>'' OR `value_min`<>0 OR `value_max`<>0
               OR `value_cipher` IS NULL OR OCTET_LENGTH(`value_cipher`)=0
            """
        )
        plain_profiles = cur.fetchone()[0]
        cur.execute(
            "SELECT COUNT(*) FROM `passport` WHERE `phone`<>'' AND `phone` NOT LIKE %s",
            ('%.%',),
        )
        plain_phones = cur.fetchone()[0]
    if plain_seats or plain_profiles or plain_phones:
        raise RuntimeError(
            '仍有明文 seats=%s profiles=%s phones=%s' % (plain_seats, plain_profiles, plain_phones)
        )
    logger.info("  [核对] 资料、座位、手机号均为密文")


def _print_summary(conn):
    tables = [
        'region', 'address', 'passport',
        'profile_attr', 'activity', 'activity_seat', 'share',
    ]
    logger.info("─── 数据总览 ───────────────────────────────")
    with conn.cursor() as cur:
        for table in tables:
            cur.execute(f"SELECT COUNT(*) FROM `{table}`")
            cnt = cur.fetchone()[0]
            logger.info("  %-30s %d 条", table, cnt)
    logger.info("────────────────────────────────────────────")


def _parse_args():
    parser = argparse.ArgumentParser(description='关关雎鸠数据库初始化')
    parser.add_argument('--reset-demo', action='store_true', help='仅限开发库：清空用户数据并重写演示数据')
    parser.add_argument('--current-user', action='store_true', help='只给当前真实账号补演示数据')
    return parser.parse_args()


if __name__ == '__main__':
    args = _parse_args()
    if args.current_user:
        current = _connect()
        try:
            logger.info("=== 按当前登录账号补演示数据 ===")
            seed_current_user(current)
            logger.info("=== 当前账号演示数据完成 ===")
            _print_summary(current)
        finally:
            current.close()
    else:
        main(reset_demo=args.reset_demo)
