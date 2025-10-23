"""
测试改进后的智能查重机制
验证System Prompt标准化对查重准确性的提升
"""

import sys
import tempfile
import shutil
from pathlib import Path

# 添加项目根目录到Python路径
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from core.duplicate_detection import (
    ProcessingConfig, 
    SimpleRelationshipManager,
    check_processing_needed_simple
)


def test_improved_deduplication_accuracy():
    """测试改进后的查重准确性"""
    print("🧪 测试改进后的智能查重准确性...")
    
    temp_dir = Path(tempfile.mkdtemp())
    
    try:
        manager = SimpleRelationshipManager(temp_dir)
        
        # 模拟用户第一次输入System Prompt（包含格式问题）
        original_prompt = """你是一个专业的英语学习助手。

请帮助用户：
1. 理解单词含义    
2. 提供例句
3. 解释语法"""
        
        config1 = ProcessingConfig(
            system_prompt=original_prompt,
            model="gpt-4",
            target_deck="英语学习",
            target_note_type="基础"
        )
        
        # 模拟第一次处理
        source_note_id = 12345
        target_note_id = 67890
        content_hash = "content_hash_123"

        # 手动添加关系（绕过需要真实Anki笔记的限制）
        source_key = f"note_{source_note_id}"
        manager.processing_history[source_key] = {
            "relationships": [
                {
                    "target_note_id": target_note_id,
                    "config_hash": config1.hash,
                    "content_hash": content_hash,
                    "last_processed": "2025-09-07T10:00:00Z",
                    "processing_count": 1,
                    "created_at": "2025-09-07T10:00:00Z",
                    "config_info": {
                        "model": config1.model,
                        "target_deck": config1.target_deck,
                        "target_note_type": config1.target_note_type,
                        "short_hash": config1.short_hash
                    }
                }
            ]
        }
        manager._save_history()
        
        print(f"✅ 第一次处理完成，建立关系: {source_note_id} -> {target_note_id}")
        print(f"   配置哈希: {config1.short_hash}")
        print(f"   标准化后的System Prompt: {repr(config1.normalized_system_prompt)}")
        
        # 模拟用户第二次输入相同内容但格式略有不同的System Prompt
        similar_prompts = [
            # 多了一些空格
            "  你是一个专业的英语学习助手。  \n\n请帮助用户：\n1. 理解单词含义    \n2. 提供例句\n3. 解释语法  ",
            
            # 使用了制表符
            "你是一个专业的英语学习助手。\n\n请帮助用户：\n\t1. 理解单词含义\n\t2. 提供例句\n\t3. 解释语法",
            
            # 不同的换行符
            "你是一个专业的英语学习助手。\r\n\r\n请帮助用户：\r\n1. 理解单词含义\r\n2. 提供例句\r\n3. 解释语法",
            
            # 行内多个空格
            "你是一个专业的    英语学习助手。\n\n请帮助    用户：\n1.    理解单词含义\n2.    提供例句\n3.    解释语法",
        ]
        
        print(f"\n🔍 测试格式变化的查重效果:")
        
        for i, prompt in enumerate(similar_prompts, 1):
            config_similar = ProcessingConfig(
                system_prompt=prompt,
                model="gpt-4",
                target_deck="英语学习",
                target_note_type="基础"
            )
            
            # 检查是否需要处理
            detection_result = check_processing_needed_simple(
                source_note_id=source_note_id,
                config=config_similar,
                relationship_manager=manager
            )
            
            print(f"  测试{i}: {detection_result.action.value}")
            print(f"    原因: {detection_result.reason}")
            print(f"    配置哈希: {config_similar.short_hash}")
            print(f"    哈希匹配: {config1.hash == config_similar.hash}")
            
            # 验证应该跳过处理（因为内容和配置实质上都相同）
            assert detection_result.action.value == "SKIP", f"测试{i}应该跳过处理，但得到了{detection_result.action.value}"
        
        print(f"✅ 所有格式变化都被正确识别为相同配置，跳过处理")
        
        # 测试真正的内容变化
        print(f"\n🔍 测试真正的内容变化:")
        
        different_prompt = """你是一个专业的数学学习助手。

请帮助用户：
1. 理解数学概念
2. 提供解题步骤
3. 解释公式"""
        
        config_different = ProcessingConfig(
            system_prompt=different_prompt,
            model="gpt-4",
            target_deck="英语学习",
            target_note_type="基础"
        )
        
        detection_result = check_processing_needed_simple(
            source_note_id=source_note_id,
            config=config_different,
            relationship_manager=manager
        )
        
        print(f"  不同内容测试: {detection_result.action.value}")
        print(f"    原因: {detection_result.reason}")
        print(f"    配置哈希: {config_different.short_hash}")
        print(f"    哈希匹配: {config1.hash == config_different.hash}")
        
        # 验证应该创建新笔记（因为配置确实不同）
        assert detection_result.action.value == "CREATE", f"不同内容应该创建新笔记，但得到了{detection_result.action.value}"
        
        print(f"✅ 真正的内容变化被正确识别，需要创建新笔记")
        
    finally:
        if temp_dir.exists():
            shutil.rmtree(temp_dir)


def test_before_after_comparison():
    """对比改进前后的效果"""
    print("\n🧪 对比改进前后的效果...")
    
    # 模拟改进前的简单字符串比较
    def old_simple_comparison(prompt1: str, prompt2: str) -> bool:
        """旧的简单字符串比较方法"""
        return prompt1 == prompt2
    
    # 使用新的标准化比较
    def new_normalized_comparison(prompt1: str, prompt2: str) -> bool:
        """新的标准化比较方法"""
        config1 = ProcessingConfig("", "", "", "")
        config2 = ProcessingConfig("", "", "", "")
        return config1.normalize_text(prompt1) == config2.normalize_text(prompt2)
    
    test_cases = [
        ("基础文本", "你是一个英语学习助手"),
        ("多余空格", "  你是一个英语学习助手  "),
        ("制表符", "你是一个\t英语学习助手"),
        ("多个空格", "你是一个    英语学习助手"),
        ("换行符", "你是一个英语学习助手\n"),
        ("混合格式", "  \n你是一个\t   英语学习助手\n  "),
    ]
    
    base_prompt = test_cases[0][1]
    
    print(f"基准文本: '{base_prompt}'")
    print(f"\n{'测试用例':<12} {'旧方法':<8} {'新方法':<8} {'改进效果'}")
    print("-" * 50)
    
    improvements = 0
    total_tests = len(test_cases) - 1  # 除了基准文本
    
    for name, prompt in test_cases[1:]:
        old_result = old_simple_comparison(base_prompt, prompt)
        new_result = new_normalized_comparison(base_prompt, prompt)
        
        old_status = "✅匹配" if old_result else "❌不匹配"
        new_status = "✅匹配" if new_result else "❌不匹配"
        
        if not old_result and new_result:
            improvement = "🎯改进"
            improvements += 1
        elif old_result and new_result:
            improvement = "✅保持"
        else:
            improvement = "⚠️其他"
        
        print(f"{name:<12} {old_status:<8} {new_status:<8} {improvement}")
    
    improvement_rate = (improvements / total_tests) * 100
    print(f"\n📊 改进统计:")
    print(f"   总测试用例: {total_tests}")
    print(f"   改进用例数: {improvements}")
    print(f"   改进率: {improvement_rate:.1f}%")
    
    assert improvements > 0, "应该有改进效果"
    print(f"✅ 标准化处理显著提升了查重准确性")


def run_improved_deduplication_tests():
    """运行所有改进测试"""
    print("🚀 开始测试改进后的智能查重机制...")
    print("=" * 60)
    
    try:
        test_improved_deduplication_accuracy()
        test_before_after_comparison()
        
        print("=" * 60)
        print("🎉 所有改进测试通过！")
        print("✅ System Prompt标准化显著提升了查重准确性")
        print("✅ 用户现在可以放心地调整格式，不会影响查重效果")
        
    except Exception as e:
        print("=" * 60)
        print(f"❌ 测试失败: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    return True


if __name__ == "__main__":
    success = run_improved_deduplication_tests()
    sys.exit(0 if success else 1)
