#!/usr/bin/python
# -*- coding=utf-8 -*-
import logging
import logging.handlers
import os

# 日志目录优先读取环境变量，默认为项目根目录下的 log/
LOG_DIR = os.getenv('LOG_DIR', os.path.join(os.path.dirname(__file__), '..', 'log'))
os.makedirs(LOG_DIR, exist_ok=True)

_MONITOR_FILE_NAME = 'monitor.log'
_FILE_FORMAT = '%(asctime)s - %(name)s - %(message)s'
_ROTATE_WHEN = 'midnight'
_ROTATE_INTERVAL_DAYS = 1
_ROTATE_BACKUP_COUNT = 40


def _monitor_log_path():
    return os.path.abspath(os.path.join(LOG_DIR, _MONITOR_FILE_NAME))


def _build_rotating_handler(log_file: str) -> logging.handlers.TimedRotatingFileHandler:
    handler = logging.handlers.TimedRotatingFileHandler(
        log_file,
        when=_ROTATE_WHEN,
        interval=_ROTATE_INTERVAL_DAYS,
        backupCount=_ROTATE_BACKUP_COUNT,
    )
    handler.setLevel(logging.DEBUG)
    handler.setFormatter(logging.Formatter(_FILE_FORMAT))
    return handler


def _handler_covers(handler, log_file):
    path = getattr(handler, 'baseFilename', None)
    return bool(path) and os.path.abspath(path) == os.path.abspath(log_file)


def ensure_app_file_logging():
    """业务 logger 与 monitor 共用 monitor.log，请求过程中实时落盘。"""
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    monitor_path = _monitor_log_path()
    if any(_handler_covers(handler, monitor_path) for handler in root.handlers):
        return
    root.addHandler(_build_rotating_handler(monitor_path))


def get_monitor_logger(logger_name: str) -> logging.Logger:
    ensure_app_file_logging()
    logger = logging.getLogger(logger_name)
    logger.setLevel(logging.DEBUG)
    monitor_path = _monitor_log_path()
    for handler in list(logger.handlers):
        if _handler_covers(handler, monitor_path):
            logger.removeHandler(handler)
    logger.propagate = True
    return logger


def offline_script_logger(logger_name: str) -> logging.Logger:
    log_file = os.path.join(LOG_DIR, '%s.log' % logger_name)
    logger = logging.getLogger(logger_name)
    logger.setLevel(logging.DEBUG)
    if not any(_handler_covers(handler, log_file) for handler in logger.handlers):
        logger.addHandler(_build_rotating_handler(log_file))
    return logger


ensure_app_file_logging()
monitor_logger = get_monitor_logger("monitor")
