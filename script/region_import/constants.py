#! /usr/bin/env python
# -*- coding: utf-8 -*-
import os

PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(PACKAGE_DIR, "data")
DEFAULT_PCA_PATH = os.path.join(DATA_DIR, "china_pca.json")

# 国家统计局省市区树（省→市→区县），来源 modood/Administrative-divisions-of-China
PCA_DOWNLOAD_URL = (
    "https://cdn.jsdelivr.net/gh/modood/Administrative-divisions-of-China@master/dist/pca.json"
)

DEFAULT_MYSQL_PORT = 3306
INSERT_BATCH = 500
DOWNLOAD_TIMEOUT_SEC = 60
USER_AGENT = "guan-region-import/1.0"

# 直辖市在源数据里市级常为「市辖区/县」，入库统一写成与省同名，便于检索与历史数据对齐
DIRECT_MUNICIPALITIES = frozenset(("北京市", "天津市", "上海市", "重庆市"))
MUNICIPALITY_CITY_ALIASES = frozenset(("市辖区", "县"))
