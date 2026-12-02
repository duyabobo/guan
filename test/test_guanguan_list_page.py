"""列表分页：第一页全量线索；第二页起固定 pagesize 空场。"""
from unittest.mock import MagicMock, patch

from service.guanguan import GuanguanService, empty_page_sql_offset
from util.const.match import GUANGUAN_LIST_DEFAULT_LIMIT


def test_empty_page_sql_offset_pages():
    limit = GUANGUAN_LIST_DEFAULT_LIMIT
    assert empty_page_sql_offset(1, limit) == 0
    assert empty_page_sql_offset(2, limit) == limit
    assert empty_page_sql_offset(3, limit) == 2 * limit


def test_empty_page_sql_offset_boundary():
    assert empty_page_sql_offset(0, 20) == 0
    assert empty_page_sql_offset(-1, 20) == 0


def _call_list(service, offset, limit=20):
    manager = MagicMock()
    with patch('util.time_cost.getManager', return_value=manager), \
            patch.object(service, 'getAddressIds', return_value=[1, 2]), \
            patch('service.guanguan.settle_due_meets'):
        return service.getGuanguanList(116.3, 39.9, limit=limit, offset=offset)


def test_first_page_uses_clue_path():
    service = GuanguanService(passportId=7)
    with patch.object(service, '_clue_page', return_value=([{'id': 1}], True)) as clue, \
            patch.object(service, '_empty_page') as empty:
        items, has_more = _call_list(service, 0)
    assert items == [{'id': 1}]
    assert has_more is True
    clue.assert_called_once()
    empty.assert_not_called()


def test_second_page_uses_empty_path_with_fixed_limit():
    service = GuanguanService(passportId=7)
    with patch.object(service, '_clue_page') as clue, \
            patch.object(service, '_empty_page', return_value=([{'id': 9}], False)) as empty:
        items, has_more = _call_list(service, 1)
    assert items == [{'id': 9}]
    assert has_more is False
    clue.assert_not_called()
    empty.assert_called_once()
    assert empty.call_args[0][4] == 20
    assert empty.call_args[0][5] == 0


def test_third_page_empty_offset_advances_by_pagesize():
    service = GuanguanService(passportId=7)
    with patch.object(service, '_empty_page', return_value=([], False)) as empty:
        _call_list(service, 2)
    assert empty.call_args[0][5] == 20


def test_unknown_location_returns_placeholder_without_more():
    service = GuanguanService(passportId=7)
    manager = MagicMock()
    with patch('util.time_cost.getManager', return_value=manager), \
            patch.object(service, '_clue_page') as clue, \
            patch.object(service, '_empty_page') as empty:
        items, has_more = service.getGuanguanList(-1, -1, limit=20, offset=0)
    assert len(items) == 1
    assert items[0]['id'] == -1
    assert has_more is False
    clue.assert_not_called()
    empty.assert_not_called()
