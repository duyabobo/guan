"""列表分页：第一页线索+一页无心；续页只带空场 offset，不再重算线索。"""
from unittest.mock import MagicMock, patch

from service.guanguan import GuanguanService
from util.const.match import GUANGUAN_LIST_DEFAULT_LIMIT


def _call_list(service, offset, limit=20):
    manager = MagicMock()
    with patch('util.time_cost.getManager', return_value=manager), \
            patch.object(service, 'getAddressIds', return_value=[1, 2]), \
            patch('service.guanguan.settle_due_meets'):
        return service.getGuanguanList(116.3, 39.9, limit=limit, offset=offset)


def test_first_page_uses_clue_path():
    service = GuanguanService(passportId=7)
    with patch.object(service, '_clue_page', return_value=([{'id': 1}], True, 20)) as clue, \
            patch.object(service, '_empty_page') as empty:
        items, has_more, next_empty_offset = _call_list(service, 0)
    assert items == [{'id': 1}]
    assert has_more is True
    assert next_empty_offset == 20
    clue.assert_called_once()
    assert clue.call_args[0][4] == GUANGUAN_LIST_DEFAULT_LIMIT
    empty.assert_not_called()


def test_first_page_appends_empty_page_and_reports_next_empty_offset():
    service = GuanguanService(passportId=7)
    now = MagicMock()
    clue_ranked = [('k', MagicMock(id=1), 0, 'solid', MagicMock())]
    empty_ranked = [
        (None, MagicMock(id=100 + i), 0, 'empty', MagicMock()) for i in range(20)
    ]
    with patch.object(service, '_ranked_clues', return_value=(clue_ranked, set())), \
            patch.object(service, '_load_empty_ranked', return_value=(empty_ranked, True)) as load, \
            patch.object(service, '_to_payload', side_effect=lambda ranked, *_: [
                {'id': item[1].id, 'heartKind': item[3]} for item in ranked
            ]):
        items, has_more, next_empty_offset = service._clue_page(116.3, 39.9, [1], now, 20)
    assert next_empty_offset == 20
    assert len(items) == 21
    assert items[0]['id'] == 1
    assert items[1]['id'] == 100
    assert has_more is True
    load.assert_called_once_with(116.3, 39.9, [1], now, 20, 0)


def test_second_page_uses_empty_offset_without_clues():
    service = GuanguanService(passportId=7)
    with patch.object(service, '_clue_page') as clue, \
            patch.object(service, '_empty_page', return_value=([{'id': 9}], False, 21)) as empty:
        items, has_more, next_empty_offset = _call_list(service, 20)
    assert items == [{'id': 9}]
    assert has_more is False
    assert next_empty_offset == 21
    clue.assert_not_called()
    empty.assert_called_once()
    assert empty.call_args[0][4] == 20
    assert empty.call_args[0][5] == 20


def test_empty_page_advances_next_empty_offset():
    service = GuanguanService(passportId=7)
    now = MagicMock()
    empty_ranked = [
        (None, MagicMock(id=200 + i), 0, 'empty', MagicMock()) for i in range(5)
    ]
    with patch.object(service, '_load_empty_ranked', return_value=(empty_ranked, False)), \
            patch.object(service, '_to_payload', side_effect=lambda ranked, *_: [
                {'id': item[1].id} for item in ranked
            ]):
        items, has_more, next_empty_offset = service._empty_page(
            116.3, 39.9, [1], now, 20, 20,
        )
    assert len(items) == 5
    assert has_more is False
    assert next_empty_offset == 25


def test_unknown_location_returns_placeholder_without_more():
    service = GuanguanService(passportId=7)
    manager = MagicMock()
    with patch('util.time_cost.getManager', return_value=manager), \
            patch.object(service, '_clue_page') as clue, \
            patch.object(service, '_empty_page') as empty:
        items, has_more, next_empty_offset = service.getGuanguanList(-1, -1, limit=20, offset=0)
    assert len(items) == 1
    assert items[0]['id'] == -1
    assert has_more is False
    assert next_empty_offset == 0
    clue.assert_not_called()
    empty.assert_not_called()


def test_load_empty_ranked_trims_extra_row_for_has_more():
    service = GuanguanService(passportId=7)
    now = MagicMock()
    rows = [MagicMock(id=i, address_id=1) for i in range(11)]
    with patch('service.guanguan.ActivityModel.list_empty_by_addresses', return_value=rows) as listed, \
            patch.object(service, 'getAddressMapByIds', return_value={1: MagicMock()}):
        ranked, has_more = service._load_empty_ranked(116.3, 39.9, [1], now, 10, 20)
    assert has_more is True
    assert len(ranked) == 10
    listed.assert_called_once_with([1], now, 116.3, 39.9, limit=11, offset=20)


def test_load_empty_ranked_exact_page_has_no_more():
    service = GuanguanService(passportId=7)
    now = MagicMock()
    rows = [MagicMock(id=i, address_id=1) for i in range(10)]
    with patch('service.guanguan.ActivityModel.list_empty_by_addresses', return_value=rows), \
            patch.object(service, 'getAddressMapByIds', return_value={1: MagicMock()}):
        ranked, has_more = service._load_empty_ranked(116.3, 39.9, [1], now, 10, 0)
    assert has_more is False
    assert len(ranked) == 10
