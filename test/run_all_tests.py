#!/usr/bin/env python3
"""
运行所有测试的主脚本
"""

import sys
import os
import subprocess
from pathlib import Path


def run_test_file(test_file):
    """运行单个测试文件"""
    print(f"\n{'='*60}")
    print(f"🧪 运行测试: {test_file.name}")
    print(f"{'='*60}")
    
    try:
        # 运行测试文件
        result = subprocess.run([
            sys.executable, str(test_file)
        ], capture_output=True, text=True, cwd=test_file.parent.parent)
        
        # 输出结果
        if result.stdout:
            print(result.stdout)
        if result.stderr:
            print("STDERR:", result.stderr)
        
        # 返回是否成功
        return result.returncode == 0
        
    except Exception as e:
        print(f"❌ 运行测试文件失败: {e}")
        return False


def main():
    """运行所有测试"""
    print("🚀 开始运行所有测试")
    
    # 获取测试目录
    test_dir = Path(__file__).parent
    
    # 查找所有测试文件
    test_files = []
    for file in test_dir.glob("test_*.py"):
        if file.name != "test_template.py":  # 排除模板文件
            test_files.append(file)
    
    if not test_files:
        print("❌ 未找到测试文件")
        return False
    
    print(f"📋 找到 {len(test_files)} 个测试文件:")
    for test_file in test_files:
        print(f"  - {test_file.name}")
    
    # 运行所有测试
    passed = 0
    total = len(test_files)
    
    for test_file in test_files:
        if run_test_file(test_file):
            passed += 1
            print(f"✅ {test_file.name} 通过")
        else:
            print(f"❌ {test_file.name} 失败")
    
    # 输出总结
    print(f"\n{'='*60}")
    print(f"🎯 测试总结: {passed}/{total} 个测试文件通过")
    
    if passed == total:
        print("🎉 所有测试通过！")
        return True
    else:
        print("⚠️ 部分测试失败")
        return False


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
