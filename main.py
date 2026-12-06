#!/usr/bin/env python
# coding=utf-8
import logging

import tornado.httpserver
import tornado.ioloop
import tornado.web

import util.config
from service.sensitive.legacy_seal import seal_legacy_plaintext
from urls import handlers
from util.const.notice import ONLINE_SERVER
from util.https_cert import build_ssl_options

# 不要 gevent.monkey.patch_all。
# thread=False 时默认仍会 patch queue；ThreadPoolExecutor 工作线程在
# gevent.SimpleQueue.get 上 LoopExit 直接退出，池被掏空后微信换码任务排队空转，
# 表现为登录卡满超时且没有任何「已解析/已连通」日志。

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
)
logger = logging.getLogger(__name__)


def main():
    server = util.config.get('global', 'server')
    seal_legacy_plaintext()
    port = util.config.get('global', 'port')
    debug = util.config.get('global', 'debug')
    cookie_secret = util.config.get('global', 'cookie_secret')

    application = tornado.web.Application(handlers, **{
        'debug': debug == 'true',
        'cookie_secret': cookie_secret,
        'template_path': 'handler/template',
        'static_path': 'handler/static',
    })

    is_online = server == ONLINE_SERVER
    http_server = (
        tornado.httpserver.HTTPServer(application, ssl_options=build_ssl_options())
        if is_online
        else tornado.httpserver.HTTPServer(application)
    )
    http_server.listen(port)
    logger.info("Starting server at http://localhost:%s/ (mode=%s, debug=%s)", port, server, debug)
    from service.notice_scan import start_notice_scan
    start_notice_scan(tornado.ioloop.IOLoop.instance())
    tornado.ioloop.IOLoop.instance().start()


if __name__ == '__main__':
    main()
