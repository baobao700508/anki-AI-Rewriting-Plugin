#!/usr/bin/env python3
"""
日志系统回退方案测试
- 场景1：.dev_version 指向无效路径 → 回退到用户主目录 ~/anki_ai_optimizer_logs/
- 场景2：主路径与回退路径均不可写 → 降级为仅控制台输出（StreamHandler）

测试要求：非交互、可独立运行
"""

import os
import sys
from pathlib import Path
import logging

# 将项目根目录加入 Python 路径
PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from utils import logger as logger_module
from utils.logger import ComprehensiveLogger


def _create_invalid_dev_version(addon_dir: Path):
    dev_file = addon_dir / ".dev_version"
    backup = None
    if dev_file.exists():
        try:
            backup = dev_file.read_text(encoding="utf-8")
        except Exception:
            backup = ""
    # 写入一个无效路径
    dev_file.write_text("/this/path/does/not/exist_12345", encoding="utf-8")
    return dev_file, backup


def _restore_dev_version(dev_file: Path, backup_content):
    try:
        if backup_content is None:
            dev_file.unlink(missing_ok=True)
        else:
            dev_file.write_text(backup_content, encoding="utf-8")
    except Exception:
        pass


def test_fallback_to_home_dir_on_invalid_dev_path():
    print("\n🧪 测试：.dev_version 无效 → 回退到主目录日志")
    # addon_dir = 项目根目录（utils/logger.py 的上级目录）
    addon_dir = PROJECT_ROOT
    dev_file, backup = _create_invalid_dev_version(addon_dir)

    try:
        logger = ComprehensiveLogger()
        print(f"日志目录：{logger.logs_dir}")
        assert logger.logs_dir.endswith("anki_ai_optimizer_logs"), "未回退到主目录日志目录"
        # 四个日志文件应存在
        for name, path in logger.log_files.items():
            print(f"检查日志文件：{name} -> {path}")
            assert os.path.exists(path), f"日志文件未创建：{path}"
        # 回退提示应被记录到UI日志
        logger.ui_log("测试写入")
        ui_log_path = Path(logger.log_files["ui"])        
        content = ui_log_path.read_text(encoding="utf-8", errors="ignore")
        assert "回退" in content, "UI日志中未发现回退提示"
        print("✅ 回退到主目录日志：通过")
        return True
    except Exception as e:
        print(f"❌ 回退测试失败：{e}")
        return False
    finally:
        _restore_dev_version(dev_file, backup)


def test_console_only_when_all_dirs_fail():
    print("\n🧪 测试：主路径与回退路径均不可写 → 控制台输出")
    # 暂存原方法
    original_ensure = ComprehensiveLogger._ensure_writable_dir
    try:
        # 强制所有目录检测失败
        ComprehensiveLogger._ensure_writable_dir = lambda self, p: False
        logger = ComprehensiveLogger()
        # 检查是否使用了控制台处理器
        has_stream = any(isinstance(h, logging.StreamHandler) for h in logger.ui_logger.handlers)
        has_file = any(isinstance(h, logging.FileHandler) for h in logger.ui_logger.handlers)
        assert has_stream and not has_file, "未降级为控制台输出或仍存在文件处理器"
        # 基本调用不应崩溃
        logger.ui_log("控制台输出测试")
        print("✅ 控制台降级：通过")
        return True
    except Exception as e:
        print(f"❌ 控制台降级测试失败：{e}")
        return False
    finally:
        # 还原方法
        ComprehensiveLogger._ensure_writable_dir = original_ensure


if __name__ == "__main__":
    ok1 = test_fallback_to_home_dir_on_invalid_dev_path()
    ok2 = test_console_only_when_all_dirs_fail()
    success = ok1 and ok2
    print("\n🎯 结果：", "通过" if success else "失败")
    sys.exit(0 if success else 1)

