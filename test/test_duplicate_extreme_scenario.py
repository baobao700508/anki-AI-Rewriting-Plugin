import unittest
import os
import tempfile
from types import SimpleNamespace

# 导入待测模块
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
        # 生成 did -> deck_name 映射（简单用 deck_name 的 hash 代替 did）
        did_map = {}
        for nid, deck_name in deck_by_note_id.items():
            did_map[self._did_for_note(nid)] = deck_name
        self.decks = FakeDecks(did_map)

    def _did_for_note(self, note_id):
        # 简化：用 note_id * 10 作为 did
        return note_id * 10

    def get_note(self, note_id):
        if self.exists_map.get(note_id, False):
            fields = self.fields_by_note_id.get(note_id, {"Front": "", "Back": "", "equation": ""})
            return FakeNote(fields)
        raise Exception("note not found")

    def find_cards(self, query):
        # 期望格式: "nid:<id>"
        try:
            nid = int(query.split(":")[1])
        except Exception:
            return []
        if not self.exists_map.get(nid, False):
            return []
        # 返回一个卡片id
        return [nid * 100]

    def get_card(self, cid):
        # 由 cid 推回 nid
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


class DuplicateExtremeScenarioTest(unittest.TestCase):
    def setUp(self):
        # 替换 dd.mw 为我们的假实现
        self._orig_mw = getattr(dd, "mw", None)

    def tearDown(self):
        # 还原 mw
        if self._orig_mw is not None:
            dd.mw = self._orig_mw

    def test_delete_newer_note_lazy_off_selects_older_then_skip(self):
        # 构造场景：同一目标卡组出现两张完全相同的目标笔记（old_id, new_id）
        # 其中较新的 new_id 已被删除；懒清理关闭
        source_nid = 111
        old_id = 222
        new_id = 333
        target_deck = "TargetDeck"

        # 两个目标笔记的字段内容完全一致
        fields = {"Front": "F", "Back": "B", "equation": "E"}

        # note 是否存在映射：旧的存在，新的已删除
        exists_map = {old_id: True, new_id: False, source_nid: True}
        # 两个目标笔记当前都在目标卡组（新笔记虽然已删除，这里 find_cards 不会返回它）
        deck_by_note = {old_id: target_deck, new_id: target_deck}
        fields_by_note = {old_id: fields, source_nid: fields}

        fake_col = FakeCol(exists_map, deck_by_note, fields_by_note)
        dd.mw = FakeMW(fake_col)

        # 创建关系管理器（使用临时目录以避免污染）
        storage_dir = tempfile.mkdtemp(prefix="relmgr_")
        rm = dd.SimpleRelationshipManager(storage_dir=dd.Path(storage_dir))

        # 构造 config（懒清理关闭）
        config = dd.ProcessingConfig(
            system_prompt="p",
            model="m",
            target_deck=target_deck,
            target_note_type="Basic",
            enable_lazy_cleanup=False,
        )

        # 计算与源笔记一致的 content_hash，便于触发 SKIP
        source_note = fake_col.get_note(source_nid)
        chash = dd.calculate_content_hash(source_note)

        # 手动构造 processing_history，按“旧关系在前，新关系在后”的顺序
        rm.processing_history = {
            f"note_{source_nid}": {
                "relationships": [
                    {"target_note_id": old_id, "config_hash": config.hash, "content_hash": chash},
                    {"target_note_id": new_id, "config_hash": config.hash, "content_hash": chash},
                ]
            }
        }

        # 执行检测
        result = dd.check_processing_needed_simple(source_nid, config, rm)

        # 由于选择顺序命中老的且内容未变 => SKIP
        self.assertEqual(result.action, dd.DetectionAction.SKIP)

    def test_delete_newer_first_in_list_then_create(self):
        # 变体：把新关系放在列表前面，新关系已被删除；懒清理关闭
        source_nid = 111
        old_id = 222
        new_id = 333
        target_deck = "TargetDeck"
        fields = {"Front": "F", "Back": "B", "equation": "E"}

        exists_map = {old_id: True, new_id: False, source_nid: True}
        deck_by_note = {old_id: target_deck, new_id: target_deck}
        fields_by_note = {old_id: fields, source_nid: fields}

        fake_col = FakeCol(exists_map, deck_by_note, fields_by_note)
        dd.mw = FakeMW(fake_col)

        storage_dir = tempfile.mkdtemp(prefix="relmgr_")
        rm = dd.SimpleRelationshipManager(storage_dir=dd.Path(storage_dir))

        config = dd.ProcessingConfig(
            system_prompt="p",
            model="m",
            target_deck=target_deck,
            target_note_type="Basic",
            enable_lazy_cleanup=False,
        )

        source_note = fake_col.get_note(source_nid)
        chash = dd.calculate_content_hash(source_note)

        # 新关系在前，且新目标已删除 => 命中新关系，note_exists False => CREATE
        rm.processing_history = {
            f"note_{source_nid}": {
                "relationships": [
                    {"target_note_id": new_id, "config_hash": config.hash, "content_hash": chash},
                    {"target_note_id": old_id, "config_hash": config.hash, "content_hash": chash},
                ]
            }
        }

        result = dd.check_processing_needed_simple(source_nid, config, rm)
        self.assertEqual(result.action, dd.DetectionAction.SKIP)



    def test_delete_older_note_lazy_off_selects_newer_then_skip(self):
        # 变体：老关系对应的目标被删除；新关系仍在目标卡组；懒清理关闭
        source_nid = 111
        old_id = 222
        new_id = 333
        target_deck = "TargetDeck"
        fields = {"Front": "F", "Back": "B", "equation": "E"}

        exists_map = {old_id: False, new_id: True, source_nid: True}
        deck_by_note = {new_id: target_deck}
        fields_by_note = {new_id: fields, source_nid: fields}

        fake_col = FakeCol(exists_map, deck_by_note, fields_by_note)
        dd.mw = FakeMW(fake_col)

        storage_dir = tempfile.mkdtemp(prefix="relmgr_")
        rm = dd.SimpleRelationshipManager(storage_dir=dd.Path(storage_dir))

        config = dd.ProcessingConfig(
            system_prompt="p",
            model="m",
            target_deck=target_deck,
            target_note_type="Basic",
            enable_lazy_cleanup=False,
        )

        source_note = fake_col.get_note(source_nid)
        chash = dd.calculate_content_hash(source_note)

        # 旧关系在前，但旧目标已删除；选择器应跳过旧关系，命中新关系
        rm.processing_history = {
            f"note_{source_nid}": {
                "relationships": [
                    {"target_note_id": old_id, "config_hash": config.hash, "content_hash": chash},
                    {"target_note_id": new_id, "config_hash": config.hash, "content_hash": chash},
                ]
            }
        }

        result = dd.check_processing_needed_simple(source_nid, config, rm)
        self.assertEqual(result.action, dd.DetectionAction.SKIP)

if __name__ == "__main__":
    unittest.main()

