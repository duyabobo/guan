"""列表分页：第一页线索+固定一页无心；后续按已返回条数续空场流。"""
from unittest.mock import MagicMock, patch

from service.guanguan import GuanguanService, empty_stream_offset
from util.const.match import GUANGUAN_LIST_DEFAULT_LIMIT


def test_empty_stream_offset_from_server_count():
    assert empty_stream_offset(20, 0) == 20
    assert empty_stream_offset(25, 5) == 20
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


def test_first_page_always_appends_full_empty_page():
    service = GuanguanService(passportId=7)
    clue_ranked = [('k', MagicMock(id=1), 0, 'solid', MagicMock())]
    empty_ranked = [
        ('k', MagicMock(id=100 + i), 0, 'empty', MagicMock()) for i in range(25)
    ]
    with patch.object(service, '_ranked_clues', return_value=(clue_ranked, set())), \
            patch.object(service, '_ranked_empties', return_value=empty_ranked) as empties, \
            patch.object(service, '_to_payload', side_effect=lambda ranked, *_: [
                {'id': item[1].id, 'heartKind': item[3]} for item in ranked
            ]):
        items, has_more = service._clue_page(116.3, 39.9, [1], MagicMock(), 20)
    assert len(items) == 21
    assert items[0]['id'] == 1
    assert items[1]['id'] == 100
    assert items[-1]['id'] == 119
    assert has_more is True
    empties.assert_called_once()


def test_second_page_continues_empty_stream_after_first_page_empties():
    """第一页线索5 + 无心20；前端 offset=25 → 空场起点 20。"""
    service = GuanguanService(passportId=7)
    clues = [MagicMock()] * 5
    with patch.object(service, '_clue_page') as clue, \
            patch.object(service, '_ranked_clues', return_value=(clues, set())), \
            patch.object(service, '_empty_page', return_value=([{'id': 9}], False)) as empty:
        items, has_more = _call_list(service, 25)
    assert items == [{'id': 9}]
    assert has_more is False
    clue.assert_not_called()
    empty.assert_called_once()
    assert empty.call_args[0][4] == 20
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


def test_empty_page_slices_and_reports_has_more():
    service = GuanguanService(passportId=7)
    ranked = [('k', MagicMock(id=i), 0, 'empty', MagicMock()) for i in range(35)]
    with patch.object(service, '_ranked_empties', return_value=ranked), \
            patch.object(service, '_to_payload', side_effect=lambda items, *_: [
                {'id': item[1].id} for item in items
            ]):
        items, has_more = service._empty_page(116.3, 39.9, [1], MagicMock(), 10, 20)
    assert [row['id'] for row in items] == list(range(20, 30))
    assert has_more is True


def test_empty_page_past_end_is_empty():
    service = GuanguanService(passportId=7)
    ranked = [('k', MagicMock(id=i), 0, 'empty', MagicMock()) for i in range(15)]
    with patch.object(service, '_ranked_empties', return_value=ranked), \
            patch.object(service, '_to_payload', side_effect=lambda items, *_: [
                {'id': item[1].id} for item in items
            ]):
        items, has_more = service._empty_page(116.3, 39.9, [1], MagicMock(), 10, 20)
    assert items == []
    assert has_more is False
