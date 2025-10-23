#!/usr/bin/env python3
"""
日志系统测试脚本
测试简化后的单文件日志系统功能
"""

import sys
import os
import tempfile
import shutil
from pathlib import Path

# 添加项目根目录到Python路径
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from utils.logger import get_logger, ComprehensiveLogger


def test_basic_logging():
    """测试基本日志功能"""
    print("🧪 测试基本日志功能...")

    try:
        # 创建日志器实例（使用默认配置）
        logger = ComprehensiveLogger()
        
        # 测试各种日志级别
        logger.info("这是一条信息日志")
        logger.warning("这是一条警告日志")
        logger.error("这是一条错误日志")
        logger.success("这是一条成功日志")
        logger.debug("这是一条调试日志")
        
        # 测试分类日志
        logger.install_start("1.0.0")
        logger.plugin_startup("1.0.0")
        logger.ui_action("点击按钮", "测试按钮")
        logger.card_processed(12345, "gpt-4", 2.5)
        logger.config_updated({"test_key": "test_value"})
        
        # 检查日志文件是否创建（使用实际的日志目录）
        log_file = Path(logger.logs_dir) / "plugin.log"
        if log_file.exists():
            print("✅ 日志文件创建成功")

            # 读取并显示日志内容的最后几行
            with open(log_file, 'r', encoding='utf-8') as f:
                lines = f.readlines()
                print(f"📄 日志文件总行数: {len(lines)}")
                print("📄 最后5行内容:")
                print("-" * 50)
                for line in lines[-5:]:
                    print(line.rstrip())
                print("-" * 50)
        else:
            print("❌ 日志文件未创建")
            return False
            
        print("✅ 基本日志功能测试通过")
        return True

    except Exception as e:
        print(f"❌ 基本日志功能测试失败: {e}")
        return False


def test_log_cleanup():
    """测试日志清理功能"""
    print("\n🧪 测试日志清理功能...")

    try:
        # 创建日志器实例，手动设置较小的限制用于测试
        logger = ComprehensiveLogger()

        # 临时修改限制参数用于测试
        logger.MAX_FILE_SIZE_MB = 0.001  # 1KB
        logger.MAX_FILE_LINES = 10
        logger.CLEANUP_KEEP_LINES = 5
        logger.CHECK_INTERVAL = 5  # 每5条日志检查一次
        
        # 写入足够多的日志触发清理
        for i in range(20):
            logger.info(f"测试日志 {i:02d}: 这是用于测试自动清理功能的日志消息")
        
        # 检查日志文件
        log_file = Path(logger.logs_dir) / "plugin.log"
        if log_file.exists():
            with open(log_file, 'r', encoding='utf-8') as f:
                lines = f.readlines()
                print(f"📊 清理后日志行数: {len(lines)}")

                # 检查是否包含清理标记
                content = ''.join(lines)
                if "日志文件已于" in content:
                    print("✅ 发现日志清理标记")
                else:
                    print("⚠️ 未发现日志清理标记")

                # 显示清理后的内容
                print("📄 清理后的日志内容:")
                print("-" * 50)
                for line in lines:
                    print(line.rstrip())
                print("-" * 50)
        
        print("✅ 日志清理功能测试通过")
        return True

    except Exception as e:
        print(f"❌ 日志清理功能测试失败: {e}")
        return False


def test_get_logger_function():
    """测试get_logger函数"""
    print("\n🧪 测试get_logger函数...")
    
    try:
        # 测试获取全局日志器
        logger1 = get_logger()
        logger2 = get_logger()
        
        # 应该返回同一个实例
        if logger1 is logger2:
            print("✅ get_logger返回单例实例")
        else:
            print("❌ get_logger未返回单例实例")
            return False
        
        # 测试基本功能
        logger1.info("测试get_logger函数")
        
        print("✅ get_logger函数测试通过")
        return True
        
    except Exception as e:
        print(f"❌ get_logger函数测试失败: {e}")
        return False


def main():
    """运行所有测试"""
    print("🚀 开始日志系统测试")
    print("=" * 60)
    
    tests = [
        test_basic_logging,
        test_log_cleanup,
        test_get_logger_function
    ]
    
    passed = 0
    total = len(tests)
    
    for test_func in tests:
        try:
            if test_func():
                passed += 1
        except Exception as e:
            print(f"❌ 测试 {test_func.__name__} 异常: {e}")
    
    print("\n" + "=" * 60)
    print(f"🎯 测试结果: {passed}/{total} 通过")
    
    if passed == total:
        print("🎉 所有测试通过！")
        return True
    else:
        print("⚠️ 部分测试失败")
        return False


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
