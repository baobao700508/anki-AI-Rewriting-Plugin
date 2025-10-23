"""
调试文本标准化功能
"""

import sys
from pathlib import Path

# 添加项目根目录到Python路径
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from core.duplicate_detection import ProcessingConfig


def debug_normalization():
    """调试标准化过程"""
    
    test_cases = [
        "你是一个英语学习助手",
        "你是一个    英语学习助手",  # 多个空格
        "你是一个\t英语学习助手",    # 制表符
    ]
    
    for i, text in enumerate(test_cases):
        print(f"\n=== 测试用例 {i+1} ===")
        print(f"原文: {repr(text)}")
        
        # 手动执行标准化步骤
        import re
        
        # 步骤1: 替换空白字符
        step1 = re.sub(r'[\t\u00A0\u1680\u2000-\u200B\u202F\u205F\u3000\uFEFF]', ' ', text)
        print(f"步骤1 (替换空白字符): {repr(step1)}")
        
        # 步骤2: 标准化换行符
        step2 = step1.replace('\r\n', '\n').replace('\r', '\n')
        print(f"步骤2 (标准化换行符): {repr(step2)}")
        
        # 步骤3: 合并多个空格
        step3 = re.sub(r' +', ' ', step2)
        print(f"步骤3 (合并多个空格): {repr(step3)}")
        
        # 步骤4: 分行
        lines = step3.split('\n')
        print(f"步骤4 (分行): {lines}")
        
        # 步骤5: 去除行首尾空格
        lines = [line.strip() for line in lines]
        print(f"步骤5 (去除行首尾空格): {lines}")
        
        # 最终结果
        result = '\n'.join(lines)
        print(f"最终结果: {repr(result)}")
        
        # 使用ProcessingConfig的方法
        config = ProcessingConfig(
            system_prompt=text,
            model="gpt-4",
            target_deck="测试",
            target_note_type="基础"
        )
        
        normalized = config.normalized_system_prompt
        print(f"ProcessingConfig结果: {repr(normalized)}")
        
        print(f"是否匹配: {result == normalized}")


if __name__ == "__main__":
    debug_normalization()
