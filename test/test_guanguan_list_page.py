"""列表分页：第一页线索+无心兜底；后续按前端已返回条数续空场。"""
from unittest.mock import MagicMock, patch

from service.guanguan import GuanguanService, empty_stream_offset
from util.const.match import GUANGUAN_LIST_DEFAULT_LIMIT


def test_empty_stream_offset_from_server_count():
    assert empty_stream_offset(20, 0) == 20
    assert empty_stream_offset(20, 5) == 15
    assert empty_stream_offset(20, 20) == 0
    assert empty_stream_offset(5, 20) == 0
    assert empty_stream_offset(0, 0) == 0


def _call_list(service, offset, limit=20):
    manager = MagicMock()
    with patch('util.time_cost.getManager', return_value=manager), \
            patch.object(service, 'getAddressIds', return_value=[1, 2]), \
            patch('service.guanguan.settle_due_meets'):
        return service.getGuanguanList(116.3, 39.9, limit=limit, offset=offset)


def test_first_page_uses_clue_path():
    service = GuanguanService(passportId=7)
    with patch.object(service, '_clue_page', return_value=([{'id': 1}], True)) as clue, \
            patch.object(service, '_empty_page') as empty, \
            patch.object(service, '_ranked_clues') as ranked:
        items, has_more = _call_list(service, 0)
    assert items == [{'id': 1}]
    assert has_more is True
    clue.assert_called_once()
    assert clue.call_args[0][4] == GUANGUAN_LIST_DEFAULT_LIMIT
    empty.assert_not_called()
    ranked.assert_not_called()


def test_first_page_fills_empty_when_clues_short():
    service = GuanguanService(passportId=7)
    clue_ranked = [('k', MagicMock(id=1), 0, 'solid', MagicMock())]
    empty_ranked = [
        ('k', MagicMock(id=10 + i), 0, 'empty', MagicMock()) for i in range(19)
    ]
    with patch.object(service, '_ranked_clues', return_value=(clue_ranked, set())), \
            patch.object(service, '_empty_fill', return_value=(empty_ranked, True)) as fill, \
            patch.object(service, '_to_payload', side_effect=lambda ranked, *_: [
                {'id': item[1].id} for item in ranked
            ]):
        items, has_more = service._clue_page(116.3, 39.9, [1], MagicMock(), 20)
    assert len(items) == 20
    assert has_more is True
    fill.assert_called_once()
    assert fill.call_args[0][4] == 19


def test_second_page_skips_empties_already_on_first_page():
    service = GuanguanService(passportId=7)
    clues = [MagicMock()] * 5
    with patch.object(service, '_clue_page') as clue, \
            patch.object(service, '_ranked_clues', return_value=(clues, set())), \
            patch.object(service, '_empty_page', return_value=([{'id': 9}], False)) as empty:
        items, has_more = _call_list(service, 20)
    assert items == [{'id': 9}]
    assert has_more is False
    clue.assert_not_called()
    empty.assert_called_once()
    assert empty.call_args[0][4] == 20
    assert empty.call_args[0][5] == 15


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
