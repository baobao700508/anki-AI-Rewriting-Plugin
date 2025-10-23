"""
简化的智能查重机制测试
专注于核心逻辑测试
"""

import sys
import os
from pathlib import Path

# 添加项目根目录到Python路径
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from core.duplicate_detection import ProcessingConfig


def test_basic_functionality():
    """测试基本功能"""
    print("🧪 测试基本功能...")
    
    # 测试配置类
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
    print(f"配置1哈希: {config1.short_hash}")
    print(f"配置2哈希: {config2.short_hash}")
    print(f"配置3哈希: {config3.short_hash}")
    
    assert config1.hash == config2.hash, "相同配置应该有相同哈希"
    assert config1.hash != config3.hash, "不同配置应该有不同哈希"
    assert len(config1.short_hash) == 8, "短哈希应该是8位"
    
    print("✅ 配置类测试通过")
    
    # 测试配置序列化
    config_dict = config1.to_dict()
    config_restored = ProcessingConfig.from_dict(config_dict)
    
    assert config_restored.hash == config1.hash, "序列化后的配置应该有相同哈希"
    print("✅ 配置序列化测试通过")


def test_different_scenarios():
    """测试不同场景的配置变化"""
    print("🧪 测试不同场景...")
    
    base_config = ProcessingConfig(
        system_prompt="基础提示词",
        model="gpt-4",
        target_deck="卡组A",
        target_note_type="基础"
    )
    
    # 场景1：只改变提示词
    config_prompt_change = ProcessingConfig(
        system_prompt="修改后的提示词",
        model="gpt-4",
        target_deck="卡组A",
        target_note_type="基础"
    )
    
    # 场景2：只改变模型
    config_model_change = ProcessingConfig(
        system_prompt="基础提示词",
        model="claude-3-sonnet",
        target_deck="卡组A",
        target_note_type="基础"
    )
    
    # 场景3：只改变目标卡组
    config_deck_change = ProcessingConfig(
        system_prompt="基础提示词",
        model="gpt-4",
        target_deck="卡组B",
        target_note_type="基础"
    )
    
    # 场景4：只改变模板
    config_template_change = ProcessingConfig(
        system_prompt="基础提示词",
        model="gpt-4",
        target_deck="卡组A",
        target_note_type="高级"
    )
    
    configs = [
        ("基础配置", base_config),
        ("提示词变化", config_prompt_change),
        ("模型变化", config_model_change),
        ("卡组变化", config_deck_change),
        ("模板变化", config_template_change)
    ]
    
    print("\n配置哈希对比：")
    for name, config in configs:
        print(f"{name:12}: {config.short_hash}")
    
    # 验证所有配置都不相同
    hashes = [config.hash for _, config in configs]
    unique_hashes = set(hashes)
    
    assert len(unique_hashes) == len(hashes), "所有不同配置应该有不同的哈希"
    print("✅ 不同场景配置测试通过")


def test_card_movement_logic():
    """测试卡组移动的逻辑"""
    print("🧪 测试卡组移动逻辑...")
    
    # 原始处理：源卡组A → 目标卡组B
    original_config = ProcessingConfig(
        system_prompt="处理英语单词",
        model="gpt-4",
        target_deck="英语学习-AI优化",
        target_note_type="基础"
    )
    
    # 卡片移动后：源卡组C → 目标卡组D（但内容和其他配置相同）
    moved_config = ProcessingConfig(
        system_prompt="处理英语单词",  # 相同
        model="gpt-4",               # 相同
        target_deck="新的目标卡组",    # 不同
        target_note_type="基础"       # 相同
    )
    
    print(f"原始配置哈希: {original_config.short_hash}")
    print(f"移动后配置哈希: {moved_config.short_hash}")
    
    # 由于目标卡组不同，配置哈希应该不同
    assert original_config.hash != moved_config.hash, "不同目标卡组应该产生不同配置"
    
    # 这意味着系统会创建新的关系，这是正确的行为
    print("✅ 卡组移动逻辑测试通过")


def test_edge_cases():
    """测试边界情况"""
    print("🧪 测试边界情况...")
    
    # 空字符串配置
    empty_config = ProcessingConfig(
        system_prompt="",
        model="",
        target_deck="",
        target_note_type=""
    )
    
    # 包含特殊字符的配置
    special_config = ProcessingConfig(
        system_prompt="包含特殊字符: !@#$%^&*()",
        model="gpt-4",
        target_deck="卡组/子卡组",
        target_note_type="模板-v2"
    )
    
    # 很长的配置
    long_config = ProcessingConfig(
        system_prompt="这是一个非常长的提示词" * 100,
        model="gpt-4",
        target_deck="目标卡组",
        target_note_type="基础"
    )
    
    configs = [empty_config, special_config, long_config]
    
    for i, config in enumerate(configs):
        print(f"边界情况{i+1}哈希: {config.short_hash}")
        assert len(config.hash) == 64, f"配置{i+1}哈希长度应该是64"
        assert len(config.short_hash) == 8, f"配置{i+1}短哈希长度应该是8"
    
    print("✅ 边界情况测试通过")


def run_simple_tests():
    """运行简化测试"""
    print("🚀 开始智能查重机制简化测试...")
    print("=" * 50)
    
    try:
        test_basic_functionality()
        test_different_scenarios()
        test_card_movement_logic()
        test_edge_cases()
        
        print("=" * 50)
        print("🎉 所有简化测试通过！核心逻辑工作正常")
        
    except Exception as e:
        print("=" * 50)
        print(f"❌ 测试失败: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    return True


if __name__ == "__main__":
    success = run_simple_tests()
    sys.exit(0 if success else 1)
