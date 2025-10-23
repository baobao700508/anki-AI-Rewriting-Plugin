import unittest
import tempfile
from types import SimpleNamespace

from core import duplicate_detection as dd


class FakeNote(dict):
    def __init__(self, fields):
        super().__init__(fields)
        self.id = fields.get("id", 0)


class FakeDecks:
    def __init__(self, deck_names_by_did):
        self._map = deck_names_by_did
    def get(self, did):
        name = self._map.get(did)
        return {"name": name} if name else None


class FakeCol:
    def __init__(self, exists_map, deck_by_note_id, fields_by_note_id):
        self.exists_map = exists_map
        self.deck_by_note_id = deck_by_note_id
        self.fields_by_note_id = fields_by_note_id
        did_map = {}
        for nid, deck_name in deck_by_note_id.items():
            did_map[self._did_for_note(nid)] = deck_name
        self.decks = FakeDecks(did_map)

    def _did_for_note(self, note_id):
        return note_id * 10

    def get_note(self, note_id):
        if self.exists_map.get(note_id, False):
            fields = self.fields_by_note_id.get(note_id, {"Front": "", "Back": "", "equation": ""})
            return FakeNote(fields)
        raise Exception("note not found")

    def find_cards(self, query):
        try:
            nid = int(query.split(":")[1])
        except Exception:
            return []
        if not self.exists_map.get(nid, False):
            return []
        return [nid * 100]

    def get_card(self, cid):
        nid = cid // 100
        did = self._did_for_note(nid)
        return SimpleNamespace(did=did)

    def update_note(self, note):
        pass

    def add_note(self, note, deck_id):
        pass

    def save(self):
        pass


class FakeMW:
    def __init__(self, col):
        self.col = col


class LazyCleanupTraversalTest(unittest.TestCase):
    def setUp(self):
        self._orig_mw = getattr(dd, "mw", None)

    def tearDown(self):
        if self._orig_mw is not None:
            dd.mw = self._orig_mw

    def test_traversal_cleans_deleted_relationship_when_enabled(self):
        source_nid = 101
        deleted_id = 202
        alive_id = 303
        deck = "TargetDeck"
        fields = {"Front": "A", "Back": "B", "equation": "E"}

        exists_map = {deleted_id: False, alive_id: True, source_nid: True}
        deck_by_note = {alive_id: deck}
        fields_by_note = {alive_id: fields, source_nid: fields}

        fake_col = FakeCol(exists_map, deck_by_note, fields_by_note)
        dd.mw = FakeMW(fake_col)

        storage_dir = tempfile.mkdtemp(prefix="relmgr_")
        rm = dd.SimpleRelationshipManager(storage_dir=dd.Path(storage_dir))

        config = dd.ProcessingConfig(
            system_prompt="p",
            model="m",
            target_deck=deck,
            target_note_type="Basic",
            enable_lazy_cleanup=True,
        )

        chash = dd.calculate_content_hash(fake_col.get_note(source_nid))
        rm.processing_history = {
            f"note_{source_nid}": {
                "relationships": [
                    {"target_note_id": deleted_id, "config_hash": config.hash, "content_hash": chash},
                    {"target_note_id": alive_id, "config_hash": config.hash, "content_hash": chash},
                ]
            }
        }

        # 触发 find_relationship_for_config_in_deck（由检测流程调用），应清除已删除的关系
        result = dd.check_processing_needed_simple(source_nid, config, rm)
        self.assertEqual(result.action, dd.DetectionAction.SKIP)

        rels = rm.processing_history[f"note_{source_nid}"]["relationships"]
        self.assertEqual(len(rels), 1)
        self.assertEqual(rels[0]["target_note_id"], alive_id)

    def test_traversal_does_not_clean_when_disabled(self):
        source_nid = 201
        deleted_id = 302
        alive_id = 403
        deck = "TargetDeck"
        fields = {"Front": "A", "Back": "B", "equation": "E"}

        exists_map = {deleted_id: False, alive_id: True, source_nid: True}
        deck_by_note = {alive_id: deck}
        fields_by_note = {alive_id: fields, source_nid: fields}

        fake_col = FakeCol(exists_map, deck_by_note, fields_by_note)
        dd.mw = FakeMW(fake_col)

        storage_dir = tempfile.mkdtemp(prefix="relmgr_")
        rm = dd.SimpleRelationshipManager(storage_dir=dd.Path(storage_dir))

        config = dd.ProcessingConfig(
            system_prompt="p",
            model="m",
            target_deck=deck,
            target_note_type="Basic",
            enable_lazy_cleanup=False,
        )

        chash = dd.calculate_content_hash(fake_col.get_note(source_nid))
        rm.processing_history = {
            f"note_{source_nid}": {
                "relationships": [
                    {"target_note_id": deleted_id, "config_hash": config.hash, "content_hash": chash},
                    {"target_note_id": alive_id, "config_hash": config.hash, "content_hash": chash},
                ]
            }
        }

        result = dd.check_processing_needed_simple(source_nid, config, rm)
        self.assertEqual(result.action, dd.DetectionAction.SKIP)

        rels = rm.processing_history[f"note_{source_nid}"]["relationships"]
        # 未开启懒清理时，保留两条关系
        self.assertEqual(len(rels), 2)
        self.assertEqual(rels[1]["target_note_id"], alive_id)


if __name__ == "__main__":
    unittest.main()

