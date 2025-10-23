"""
测试清除查重缓存功能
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

from core.duplicate_detection import SimpleRelationshipManager, ProcessingConfig


def test_clear_cache_functionality():
    """测试清除缓存功能"""
    print("🧪 测试清除缓存功能...")
    
    # 创建临时目录
    temp_dir = Path(tempfile.mkdtemp())
    
    try:
        # 创建关系管理器并添加一些测试数据
        manager = SimpleRelationshipManager(temp_dir)
        
        # 创建测试配置
        config1 = ProcessingConfig(
            system_prompt="测试提示词1",
            model="gpt-4",
            target_deck="目标卡组1",
            target_note_type="基础"
        )
        
        config2 = ProcessingConfig(
            system_prompt="测试提示词2",
            model="claude-3-sonnet",
            target_deck="目标卡组2",
            target_note_type="高级"
        )
        
        # 模拟添加关系数据
        manager.processing_history = {
            "note_1": {
                "relationships": [
                    {
                        "target_note_id": 101,
                        "config_hash": config1.hash,
                        "content_hash": "content_hash_1",
                        "last_processed": "2025-09-07T10:00:00Z",
                        "processing_count": 1,
                        "created_at": "2025-09-07T10:00:00Z"
                    },
                    {
                        "target_note_id": 102,
                        "config_hash": config2.hash,
                        "content_hash": "content_hash_1",
                        "last_processed": "2025-09-07T11:00:00Z",
                        "processing_count": 1,
                        "created_at": "2025-09-07T11:00:00Z"
                    }
                ]
            },
            "note_2": {
                "relationships": [
                    {
                        "target_note_id": 201,
                        "config_hash": config1.hash,
                        "content_hash": "content_hash_2",
                        "last_processed": "2025-09-07T12:00:00Z",
                        "processing_count": 2,
                        "created_at": "2025-09-07T09:00:00Z"
                    }
                ]
            }
        }
        
        # 保存测试数据
        manager._save_history()
        
        # 验证数据已保存
        cache_file = temp_dir / "processing_history.json"
        assert cache_file.exists(), "缓存文件应该存在"
        
        with open(cache_file, 'r', encoding='utf-8') as f:
            data = json.load(f)
        
        assert len(data) == 2, "应该有2个源笔记"
        assert len(data["note_1"]["relationships"]) == 2, "note_1应该有2个关系"
        assert len(data["note_2"]["relationships"]) == 1, "note_2应该有1个关系"
        
        print(f"✅ 测试数据创建成功：2个源笔记，3个关系")
        
        # 测试统计功能
        stats = manager.get_statistics()
        print(f"📊 缓存统计：{stats}")
        
        # 模拟清除操作
        print("🗑️ 执行清除操作...")
        
        # 删除缓存文件
        if cache_file.exists():
            cache_file.unlink()
        
        # 创建新的管理器实例（模拟清除后的状态）
        new_manager = SimpleRelationshipManager(temp_dir)
        new_manager.processing_history = {}
        new_manager._save_history()
        
        # 验证清除结果
        assert not cache_file.exists() or cache_file.stat().st_size == 2, "缓存文件应该被删除或为空"
        
        # 重新加载验证
        final_manager = SimpleRelationshipManager(temp_dir)
        final_stats = final_manager.get_statistics()
        
        assert final_stats["total_sources"] == 0, "清除后应该没有源笔记"
        assert final_stats["total_relationships"] == 0, "清除后应该没有关系"
        
        print("✅ 清除缓存功能测试通过")
        
    finally:
        # 清理临时目录
        if temp_dir.exists():
            shutil.rmtree(temp_dir)


def test_cache_statistics():
    """测试缓存统计功能"""
    print("🧪 测试缓存统计功能...")
    
    temp_dir = Path(tempfile.mkdtemp())
    
    try:
        # 测试空缓存统计
        manager = SimpleRelationshipManager(temp_dir)
        stats = manager.get_statistics()
        
        assert stats["total_sources"] == 0, "空缓存应该有0个源笔记"
        assert stats["total_relationships"] == 0, "空缓存应该有0个关系"
        
        # 添加一些数据
        config = ProcessingConfig(
            system_prompt="测试",
            model="gpt-4",
            target_deck="测试卡组",
            target_note_type="基础"
        )
        
        manager.processing_history = {
            "note_1": {
                "relationships": [
                    {
                        "target_note_id": 101,
                        "config_hash": config.hash,
                        "content_hash": "hash1",
                        "last_processed": "2025-09-07T10:00:00Z",
                        "processing_count": 1,
                        "created_at": "2025-09-07T10:00:00Z",
                        "config_info": {
                            "model": config.model,
                            "target_deck": config.target_deck
                        }
                    }
                ]
            }
        }
        
        manager._save_history()
        
        # 重新获取统计
        stats = manager.get_statistics()
        
        assert stats["total_sources"] == 1, "应该有1个源笔记"
        assert stats["total_relationships"] == 1, "应该有1个关系"
        assert stats["average_relationships_per_source"] == 1.0, "平均关系数应该是1.0"
        assert "gpt-4" in stats["model_distribution"], "应该包含gpt-4模型统计"
        
        print("✅ 缓存统计功能测试通过")
        
    finally:
        if temp_dir.exists():
            shutil.rmtree(temp_dir)


def run_cache_tests():
    """运行所有缓存相关测试"""
    print("🚀 开始清除缓存功能测试...")
    print("=" * 50)
    
    try:
        test_clear_cache_functionality()
        test_cache_statistics()
        
        print("=" * 50)
        print("🎉 所有清除缓存测试通过！")
        
    except Exception as e:
        print("=" * 50)
        print(f"❌ 测试失败: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    return True


if __name__ == "__main__":
    success = run_cache_tests()
    sys.exit(0 if success else 1)
