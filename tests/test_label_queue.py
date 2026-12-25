"""The label queue: labels put aside from item pages, printed later as one sheet."""

import re

from app.services import copy_labels, item_copies
from app.services.item_write import trash_item
from tests.conftest import _insert_item
from tests.test_features_gate import off


def _copy(db, item_id, n=1, **fields):
    cid = item_copies.insert_copy(db, {"item_id": item_id, "copy_number": n,
                                       "is_primary": 1 if n == 1 else 0, **fields})
    db.commit()
    return cid


def _labels(text):
    return re.findall(r'data-label="([^"]+)"', text)


def _queued(db, cid):
    return db.execute("SELECT label_queued_at FROM item_copies WHERE id = ?", (cid,)).fetchone()[0]


class TestItemPage:
    def test_add_and_remove_from_the_item_page(self, editor_client, db):
        item_id = _insert_item(db, title="Book", isbn="9780306406157")
        cid = _copy(db, item_id)
        block = editor_client.get(f"/api/items/{item_id}/copies").text
        assert 'data-testid="label-queue"' in block and 'data-testid="label-queued"' not in block

        resp = editor_client.post(f"/api/items/{item_id}/label-queue")
        assert resp.status_code == 200
        assert 'id="item-copies"' in resp.text and 'data-testid="label-queued"' in resp.text
        assert _queued(db, cid) is not None

        resp = editor_client.delete(f"/api/items/{item_id}/label-queue")
        assert resp.status_code == 200 and 'data-testid="label-queue"' in resp.text
        assert _queued(db, cid) is None

    def test_no_queue_button_when_nothing_can_be_labelled(self, editor_client, db):
        item_id = _insert_item(db, title="Bare", isbn=None)
        _copy(db, item_id)
        block = editor_client.get(f"/api/items/{item_id}/copies").text
        assert 'data-testid="label-queue"' not in block
        editor_client.post(f"/api/items/{item_id}/label-queue")
        assert copy_labels.queue_count(db) == 0

    def test_queueing_twice_keeps_the_first_time(self, editor_client, db):
        item_id = _insert_item(db, title="Book", isbn="9780306406157")
        cid = _copy(db, item_id)
        editor_client.post(f"/api/items/{item_id}/label-queue")
        first = _queued(db, cid)
        editor_client.post(f"/api/items/{item_id}/label-queue")
        assert _queued(db, cid) == first

    def test_viewer_is_refused(self, viewer_client, db):
        item_id = _insert_item(db, title="Book", isbn="9780306406157")
        _copy(db, item_id)
        assert viewer_client.post(f"/api/items/{item_id}/label-queue").status_code == 403
        assert viewer_client.post("/api/labels/queue/clear").status_code == 403
        assert copy_labels.queue_count(db) == 0

    def test_feature_off_is_refused(self, editor_client, db):
        item_id = _insert_item(db, title="Book", isbn="9780306406157")
        _copy(db, item_id)
        off("collector")
        assert editor_client.post(f"/api/items/{item_id}/label-queue").status_code in (403, 404)
        assert copy_labels.queue_count(db) == 0


class TestQueueSheet:
    def test_sheet_prints_the_queue_in_the_order_it_was_filled(self, editor_client, db):
        b = _insert_item(db, title="B first", isbn="9780306406157")
        _copy(db, b)
        a = _insert_item(db, title="A second", isbn=None)
        _copy(db, a, copy_barcode="SHF-000001")
        editor_client.post(f"/api/items/{b}/label-queue")
        editor_client.post(f"/api/items/{a}/label-queue")
        text = editor_client.get("/labels/sheet?queue=1").text
        assert _labels(text) == ["9780306406157", "SHF-000001"]
        assert 'data-testid="labels-queue-done"' in text

    def test_empty_queue_sheet_has_no_clear_button(self, editor_client):
        text = editor_client.get("/labels/sheet?queue=1").text
        assert "No labels match this selection" in text
        assert 'data-testid="labels-queue-done"' not in text

    def test_clear_up_to_the_printed_sheet_keeps_later_labels(self, editor_client, db):
        a = _insert_item(db, title="A", isbn="9780306406157")
        ca = _copy(db, a)
        editor_client.post(f"/api/items/{a}/label-queue")
        until = re.search(r'data-queue-until="([^"]+)"',
                          editor_client.get("/labels/sheet?queue=1").text).group(1)
        b = _insert_item(db, title="B", isbn=None)
        cb = _copy(db, b, copy_barcode="SHF-000002")
        editor_client.post(f"/api/items/{b}/label-queue")

        resp = editor_client.post("/api/labels/queue/clear", data={"until": until})
        assert resp.status_code == 200 and "labels-queue-cleared" in resp.text
        assert resp.headers.get("HX-Trigger") == "labels-queue-changed"
        assert _queued(db, ca) is None and _queued(db, cb) is not None

    def test_clear_without_until_empties_the_queue(self, editor_client, db):
        a = _insert_item(db, title="A", isbn="9780306406157")
        _copy(db, a)
        _copy(db, a, 2, copy_barcode="SHF-000003")
        editor_client.post(f"/api/items/{a}/label-queue")
        assert "2 labels waiting" in editor_client.get("/api/labels/queue/count").text
        editor_client.post("/api/labels/queue/clear")
        assert copy_labels.queue_count(db) == 0
        assert "The queue is empty" in editor_client.get("/api/labels/queue/count").text

    def test_a_trashed_item_leaves_the_queue(self, editor_client, db):
        a = _insert_item(db, title="A", isbn="9780306406157")
        _copy(db, a)
        editor_client.post(f"/api/items/{a}/label-queue")
        assert copy_labels.queue_count(db) == 1
        trash_item(db, a)
        db.commit()
        assert copy_labels.queue_count(db) == 0
        assert _labels(editor_client.get("/labels/sheet?queue=1").text) == []


class TestLabelsPage:
    def test_page_has_the_queue_card(self, editor_client):
        text = editor_client.get("/labels").text
        assert 'data-testid="labels-queue"' in text
        assert 'href="/labels/sheet?queue=1"' in text
