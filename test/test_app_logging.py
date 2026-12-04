#! /usr/bin/env python
# -*- coding: utf-8 -*-
import logging

from util import log as app_log


def test_app_loggers_write_monitor_file_immediately(tmp_path, monkeypatch):
    monitor_path = tmp_path / 'monitor.log'
    monkeypatch.setattr(app_log, 'LOG_DIR', str(tmp_path))

    root = logging.getLogger()
    added = []
    try:
        before = {id(handler) for handler in root.handlers}
        app_log.ensure_app_file_logging()
        app_log.ensure_app_file_logging()
        added = [
            handler for handler in root.handlers
            if id(handler) not in before
        ]
        covered = [
            handler for handler in root.handlers
            if app_log._handler_covers(handler, str(monitor_path))
        ]
        assert len(covered) == 1
        assert len(added) == 1

        probe = logging.getLogger('service.identity.wechat_session')
        probe.info('login-step-probe')
        for handler in covered:
            handler.flush()

        text = monitor_path.read_text(encoding='utf-8')
        assert 'login-step-probe' in text
        assert 'service.identity.wechat_session' in text
    finally:
        for handler in added:
            root.removeHandler(handler)
            handler.close()


def test_monitor_logger_does_not_attach_duplicate_file_handler(tmp_path, monkeypatch):
    monkeypatch.setattr(app_log, 'LOG_DIR', str(tmp_path))
    root = logging.getLogger()
    added = []
    try:
        before = {id(handler) for handler in root.handlers}
        app_log.ensure_app_file_logging()
        added = [
            handler for handler in root.handlers
            if id(handler) not in before
        ]
        named = app_log.get_monitor_logger('monitor-probe')
        monitor_path = str(tmp_path / 'monitor.log')
        assert not any(
            app_log._handler_covers(handler, monitor_path)
            for handler in named.handlers
        )
        assert named.propagate is True
    finally:
        for handler in added:
            root.removeHandler(handler)
            handler.close()
