"""
智能查重机制测试脚本
测试各种场景：首次处理、内容变化、配置变化、卡组移动等
"""

import sys
import os
import json
import tempfile
import shutil
from pathlib import Path

# 添加项目根目录到Python路径
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from core.duplicate_detection import (
    ProcessingConfig,
    SimpleRelationshipManager,
    check_processing_needed_simple,
    calculate_content_hash,
    DetectionAction
)


class MockNote:
    """模拟Anki笔记对象"""
    
    def __init__(self, note_id: int, fields: dict):
        self.id = note_id
        self._fields = fields
    
    def keys(self):
        return self._fields.keys()
    
    def __getitem__(self, key):
        return self._fields.get(key, "")
    
    def note_type(self):
        return {"name": "基础"}


class MockAnkiCollection:
    """模拟Anki集合对象"""
    
    def __init__(self):
        self.notes = {}
    
    def get_note(self, note_id: int):
        if note_id in self.notes:
            return self.notes[note_id]
        raise Exception(f"Note {note_id} not found")
    
    def add_note(self, note_id: int, fields: dict):
        self.notes[note_id] = MockNote(note_id, fields)


def setup_test_environment():
    """设置测试环境"""
    # 创建临时目录
    temp_dir = Path(tempfile.mkdtemp())

    # 模拟Anki环境
    import aqt
    aqt.mw = type('MockMW', (), {})()
    aqt.mw.col = MockAnkiCollection()

    return temp_dir


def cleanup_test_environment(temp_dir: Path):
    """清理测试环境"""
    if temp_dir.exists():
        shutil.rmtree(temp_dir)


def test_processing_config():
    """测试处理配置类"""
    print("🧪 测试处理配置类...")
    
    config1 = ProcessingConfig(
        system_prompt="测试提示词",
        model="gpt-4",
        target_deck="目标卡组",
        target_note_type="基础"
    )
    
    config2 = ProcessingConfig(
        system_prompt="测试提示词",
        model="gpt-4",
        target_deck="目标卡组",
        target_note_type="基础"
    )
    
    config3 = ProcessingConfig(
        system_prompt="不同的提示词",
        model="gpt-4",
        target_deck="目标卡组",
        target_note_type="基础"
    )
    
    # 测试哈希计算
    assert config1.hash == config2.hash, "相同配置应该有相同哈希"
    assert config1.hash != config3.hash, "不同配置应该有不同哈希"
    
    # 测试短哈希
    assert len(config1.short_hash) == 8, "短哈希应该是8位"
    
    print("✅ 处理配置类测试通过")


def test_content_hash():
    """测试内容哈希计算"""
    print("🧪 测试内容哈希计算...")
    
    note1 = MockNote(1, {"Front": "Hello", "Back": "World"})
    note2 = MockNote(2, {"Front": "Hello", "Back": "World"})
    note3 = MockNote(3, {"Front": "Hi", "Back": "World"})
    
    hash1 = calculate_content_hash(note1)
    hash2 = calculate_content_hash(note2)
    hash3 = calculate_content_hash(note3)
    
    assert hash1 == hash2, "相同内容应该有相同哈希"
    assert hash1 != hash3, "不同内容应该有不同哈希"
    assert len(hash1) == 64, "SHA256哈希应该是64位"
    
    print("✅ 内容哈希计算测试通过")


def test_relationship_manager():
    """测试关系管理器"""
    print("🧪 测试关系管理器...")

    temp_dir = setup_test_environment()

    # 确保aqt.mw正确设置
    import aqt

    try:
        # 创建关系管理器
        manager = SimpleRelationshipManager(temp_dir)
        
        # 创建测试配置
        config = ProcessingConfig(
            system_prompt="测试提示词",
            model="gpt-4",
            target_deck="目标卡组",
            target_note_type="基础"
        )
        
        # 测试添加关系
        aqt.mw.col.add_note(1, {"Front": "Hello", "Back": "World"})
        manager.add_relationship(1, 101, config)
        
        # 测试查找关系
        relationship = manager.find_relationship_for_config(1, config)
        assert relationship is not None, "应该找到关系"
        assert relationship["target_note_id"] == 101, "目标笔记ID应该匹配"
        
        # 测试不存在的关系
        config2 = ProcessingConfig(
            system_prompt="不同的提示词",
            model="gpt-4",
            target_deck="目标卡组",
            target_note_type="基础"
        )
        relationship2 = manager.find_relationship_for_config(1, config2)
        assert relationship2 is None, "不应该找到不存在的关系"
        
        # 测试更新关系
        manager.update_relationship(1, config)
        updated_relationship = manager.find_relationship_for_config(1, config)
        assert updated_relationship["processing_count"] == 2, "处理次数应该增加"
        
        # 测试统计信息
        stats = manager.get_statistics()
        assert stats["total_sources"] == 1, "应该有1个源笔记"
        assert stats["total_relationships"] == 1, "应该有1个关系"
        
        print("✅ 关系管理器测试通过")
        
    finally:
        cleanup_test_environment(temp_dir)


def test_detection_logic():
    """测试检测逻辑"""
    print("🧪 测试检测逻辑...")
    
    temp_dir = setup_test_environment()
    
    try:
        manager = SimpleRelationshipManager(temp_dir)
        config = ProcessingConfig(
            system_prompt="测试提示词",
            model="gpt-4",
            target_deck="目标卡组",
            target_note_type="基础"
        )
        
        # 测试首次处理
        aqt.mw.col.add_note(1, {"Front": "Hello", "Back": "World"})
        result = check_processing_needed_simple(1, config, manager)
        assert result.action == DetectionAction.CREATE, "首次处理应该是CREATE"
        
        # 添加关系后测试
        aqt.mw.col.add_note(101, {"Front": "Hello", "Back": "World"})
        manager.add_relationship(1, 101, config)
        
        # 测试无变化情况
        result = check_processing_needed_simple(1, config, manager)
        assert result.action == DetectionAction.SKIP, "无变化应该是SKIP"
        
        # 测试内容变化
        aqt.mw.col.notes[1] = MockNote(1, {"Front": "Hi", "Back": "World"})
        result = check_processing_needed_simple(1, config, manager)
        assert result.action == DetectionAction.UPDATE, "内容变化应该是UPDATE"
        
        # 测试新配置
        config2 = ProcessingConfig(
            system_prompt="不同的提示词",
            model="gpt-4",
            target_deck="目标卡组",
            target_note_type="基础"
        )
        result = check_processing_needed_simple(1, config2, manager)
        assert result.action == DetectionAction.CREATE, "新配置应该是CREATE"
        
        print("✅ 检测逻辑测试通过")
        
    finally:
        cleanup_test_environment(temp_dir)


def test_card_movement_scenario():
    """测试卡组移动场景"""
    print("🧪 测试卡组移动场景...")
    
    temp_dir = setup_test_environment()
    
    try:
        manager = SimpleRelationshipManager(temp_dir)
        
        # 初始配置：源卡组A → 目标卡组B
        config1 = ProcessingConfig(
            system_prompt="测试提示词",
            model="gpt-4",
            target_deck="卡组B",
            target_note_type="基础"
        )
        
        # 创建笔记和关系
        aqt.mw.col.add_note(1, {"Front": "Hello", "Back": "World"})
        aqt.mw.col.add_note(101, {"Front": "Hello", "Back": "World"})
        manager.add_relationship(1, 101, config1)
        
        # 模拟卡片移动：现在选择源卡组C → 目标卡组D
        config2 = ProcessingConfig(
            system_prompt="测试提示词",  # 相同的提示词
            model="gpt-4",              # 相同的模型
            target_deck="卡组D",        # 不同的目标卡组
            target_note_type="基础"     # 相同的模板
        )
        
        # 检测结果：由于配置不同（目标卡组不同），应该创建新关系
        result = check_processing_needed_simple(1, config2, manager)
        assert result.action == DetectionAction.CREATE, "不同目标卡组应该创建新关系"
        
        # 添加新关系
        aqt.mw.col.add_note(102, {"Front": "Hello", "Back": "World"})
        manager.add_relationship(1, 102, config2)
        
        # 现在源笔记1应该有两个关系
        stats = manager.get_statistics()
        assert stats["total_relationships"] == 2, "应该有2个关系"
        
        # 验证两个配置都能正确查找
        rel1 = manager.find_relationship_for_config(1, config1)
        rel2 = manager.find_relationship_for_config(1, config2)
        
        assert rel1["target_note_id"] == 101, "第一个关系应该指向笔记101"
        assert rel2["target_note_id"] == 102, "第二个关系应该指向笔记102"
        
        print("✅ 卡组移动场景测试通过")
        
    finally:
        cleanup_test_environment(temp_dir)


def run_all_tests():
    """运行所有测试"""
    print("🚀 开始智能查重机制测试...")
    print("=" * 50)
    
    try:
        test_processing_config()
        test_content_hash()
        test_relationship_manager()
        test_detection_logic()
        test_card_movement_scenario()
        
        print("=" * 50)
        print("🎉 所有测试通过！智能查重机制工作正常")
        
    except Exception as e:
        print("=" * 50)
        print(f"❌ 测试失败: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    return True


if __name__ == "__main__":
    # 设置模拟的aqt模块
    import types
    aqt = types.ModuleType('aqt')
    aqt.mw = None  # 初始化为None
    sys.modules['aqt'] = aqt

    success = run_all_tests()
    sys.exit(0 if success else 1)
