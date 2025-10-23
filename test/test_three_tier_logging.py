#!/usr/bin/env python3
"""
三级分层日志系统测试脚本
测试UI日志、调试日志、API通信日志的分层记录功能
"""

import os
import sys
import time
import json
from pathlib import Path

# 添加项目根目录到Python路径
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from utils.logger import ComprehensiveLogger


def test_three_tier_logging():
    """测试三级分层日志系统"""
    print("🧪 开始测试三级分层日志系统...")
    
    try:
        # 创建日志器实例
        logger = ComprehensiveLogger()
        
        print(f"📁 日志目录: {logger.logs_dir}")
        print(f"📄 日志文件:")
        for log_type, log_file in logger.log_files.items():
            print(f"  - {log_type}: {log_file}")
        
        # 测试1: UI级别日志
        print("\n🔍 测试1: UI级别日志")
        logger.ui_log("✅ 插件启动成功")
        logger.ui_log("🔄 正在加载配置...")
        logger.ui_log("✅ 配置加载完成")
        logger.ui_log("❌ 发现配置错误")
        
        # 测试2: 调试级别日志
        print("\n🔍 测试2: 调试级别日志")
        logger.debug_log("插件初始化开始", "info", "STARTUP")
        logger.debug_log("加载API客户端", "info", "API", {"clients": ["openai", "claude", "gemini"]})
        logger.debug_log("配置验证失败", "warning", "CONFIG", {"missing_keys": ["api_key"]})
        logger.debug_log("数据库连接失败", "error", "DATABASE", {"error": "Connection timeout"})
        logger.debug_log("调试信息", "debug", "DEBUG", {"variable": "test_value"})
        
        # 测试3: API通信日志
        print("\n🔍 测试3: API通信日志")
        
        # 模拟OpenAI API请求
        request_id_1 = logger.generate_api_request_id()
        openai_payload = {
            "model": "gpt-4",
            "messages": [
                {"role": "system", "content": "你是一个专业的英语学习助手"},
                {"role": "user", "content": "请分析这个英语句子"}
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.7,
            "max_tokens": 2000
        }
        
        logger.api_request_log(
            request_id=request_id_1,
            provider="openai",
            url="https://api.openai.com/v1/chat/completions",
            payload=openai_payload
        )
        
        # 模拟响应延迟
        time.sleep(0.1)
        
        logger.api_response_log(
            request_id=request_id_1,
            provider="openai",
            status_code=200,
            response_content='{"vocabulary": ["analyze", "sentence"], "grammar": "present tense"}',
            response_time=1.234,
            usage={"prompt_tokens": 45, "completion_tokens": 23, "total_tokens": 68}
        )
        
        # 模拟Claude API请求
        request_id_2 = logger.generate_api_request_id()
        claude_payload = {
            "model": "claude-3-5-sonnet-latest",
            "messages": [{"role": "user", "content": "Hello"}],
            "system": "You are a helpful assistant.",
            "max_tokens": 1000
        }
        
        logger.api_request_log(
            request_id=request_id_2,
            provider="claude",
            url="https://api.anthropic.com/v1/messages",
            payload=claude_payload
        )
        
        time.sleep(0.1)
        
        logger.api_response_log(
            request_id=request_id_2,
            provider="claude",
            status_code=200,
            response_content="Hello! How can I help you today?",
            response_time=0.856,
            usage={"input_tokens": 12, "output_tokens": 8}
        )
        
        # 模拟失败的API请求
        request_id_3 = logger.generate_api_request_id()
        gemini_payload = {
            "contents": [{"parts": [{"text": "Test"}]}],
            "generationConfig": {"maxOutputTokens": 100}
        }
        
        logger.api_request_log(
            request_id=request_id_3,
            provider="gemini",
            url="https://generativelanguage.googleapis.com/v1beta/models/gemini-pro:generateContent",
            payload=gemini_payload
        )
        
        time.sleep(0.1)
        
        logger.api_response_log(
            request_id=request_id_3,
            provider="gemini",
            status_code=401,
            response_content='{"error": {"code": 401, "message": "Invalid API key"}}',
            response_time=0.234
        )
        
        # 测试4: 统一日志方法（向后兼容）
        print("\n🔍 测试4: 统一日志方法（向后兼容）")
        logger.log("处理开始", "info", "PROCESSING", {"total_cards": 10})
        logger.log("处理完成", "success", "PROCESSING", {"processed": 8, "failed": 2})
        logger.log("API密钥验证失败", "error", "API", {"provider": "openai"})
        
        # 测试5: 便捷方法
        print("\n🔍 测试5: 便捷方法")
        logger.info("这是一条信息日志", "RUNTIME")
        logger.success("操作成功完成", "PROCESSING")
        logger.warning("发现潜在问题", "CONFIG")
        logger.error("发生错误", "ERROR")
        logger.debug("调试信息", "DEBUG")
        
        # 检查日志文件
        print("\n📊 检查日志文件状态:")
        status = logger.get_log_status()
        for log_type, info in status.items():
            print(f"  {log_type.upper()}日志:")
            print(f"    - 文件: {info['path']}")
            print(f"    - 大小: {info['size_mb']:.3f} MB")
            print(f"    - 行数: {info['lines']}")
            print(f"    - 需要清理: {info['needs_cleanup']}")
        
        # 显示日志内容示例
        print("\n📄 日志内容示例:")
        for log_type in ["ui", "debug", "api"]:
            print(f"\n--- {log_type.upper()}日志 (最后5行) ---")
            content = logger.get_log_content(log_type, lines=5)
            print(content)
        
        print("\n✅ 三级分层日志系统测试完成!")
        return True
        
    except Exception as e:
        print(f"❌ 测试失败: {e}")
        import traceback
        traceback.print_exc()
        return False


def test_log_cleanup():
    """测试日志清理功能"""
    print("\n🧪 测试日志清理功能...")
    
    try:
        logger = ComprehensiveLogger()
        
        # 临时修改限制参数用于测试
        original_max_lines = logger.MAX_FILE_LINES
        original_keep_lines = logger.CLEANUP_KEEP_LINES
        
        logger.MAX_FILE_LINES = 10
        logger.CLEANUP_KEEP_LINES = 5
        
        # 写入大量日志触发清理
        print("📝 写入大量日志以触发清理...")
        for i in range(15):
            logger.ui_log(f"UI测试日志 {i:02d}")
            logger.debug_log(f"调试测试日志 {i:02d}", "info", "TEST")
            logger.api_request_log(
                request_id=f"TEST_{i:02d}",
                provider="test",
                url="https://test.api.com/test",
                payload={"test": f"data_{i}"}
            )
        
        # 检查清理结果
        print("🔍 检查清理结果...")
        status = logger.get_log_status()
        for log_type, info in status.items():
            print(f"  {log_type.upper()}日志: {info['lines']} 行")
        
        # 恢复原始设置
        logger.MAX_FILE_LINES = original_max_lines
        logger.CLEANUP_KEEP_LINES = original_keep_lines
        
        print("✅ 日志清理功能测试完成!")
        return True
        
    except Exception as e:
        print(f"❌ 清理测试失败: {e}")
        import traceback
        traceback.print_exc()
        return False


if __name__ == "__main__":
    print("🚀 开始三级分层日志系统测试")
    print("=" * 60)
    
    success = True
    
    # 运行基本功能测试
    if not test_three_tier_logging():
        success = False
    
    # 运行清理功能测试
    if not test_log_cleanup():
        success = False
    
    print("\n" + "=" * 60)
    if success:
        print("🎉 所有测试通过!")
        sys.exit(0)
    else:
        print("❌ 部分测试失败!")
        sys.exit(1)
