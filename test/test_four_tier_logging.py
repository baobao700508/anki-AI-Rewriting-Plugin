#!/usr/bin/env python3
"""
四级分层日志系统测试脚本
测试UI日志、调试日志、API请求日志、API响应日志的功能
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


def test_four_tier_logging():
    """测试四级分层日志系统"""
    print("🧪 开始测试四级分层日志系统")
    print("=" * 50)
    
    logger = ComprehensiveLogger()
    
    # 测试UI日志
    print("\n📱 测试UI日志...")
    logger.ui_log("✅ 插件启动成功")
    logger.ui_log("🔄 正在加载配置...")
    logger.ui_log("✅ 配置加载完成")
    logger.ui_log("❌ 发现配置错误")
    logger.ui_log("ℹ️ 处理开始")
    logger.ui_log("✅ 处理完成")
    logger.ui_log("❌ API密钥验证失败")
    logger.ui_log("✅ 操作成功完成")
    logger.ui_log("❌ 发生错误")
    
    # 测试调试日志
    print("🔧 测试调试日志...")
    logger.debug_log("系统初始化", "info", "STARTUP", {"version": "1.0.0", "mode": "test"})
    logger.debug_log("配置文件加载", "info", "CONFIG", {"file": "config.json", "size": 1024})
    logger.debug_log("数据库连接建立", "info", "DATABASE", {"host": "localhost", "port": 5432})
    logger.debug_log("内存使用过高", "warning", "SYSTEM", {"usage": "85%", "threshold": "80%"})
    logger.debug_log("网络连接超时", "error", "NETWORK", {"timeout": 30, "retry": 3})
    logger.debug_log("处理完成", "success", "PROCESSING", {"processed": 100, "failed": 0})
    
    # 测试API请求日志
    print("📤 测试API请求日志...")
    for i in range(3):
        request_id = logger.generate_api_request_id()
        
        # 测试OpenAI请求
        logger.api_request_log(
            request_id=request_id,
            provider="openai",
            url="https://api.openai.com/v1/chat/completions",
            payload={
                "model": "gpt-4",
                "messages": [
                    {"role": "system", "content": "你是一个AI助手"},
                    {"role": "user", "content": f"测试消息 {i+1}"}
                ],
                "temperature": 0.7,
                "max_tokens": 1000
            },
            headers={
                "Authorization": "Bearer sk-1234567890abcdef1234567890abcdef",
                "Content-Type": "application/json",
                "User-Agent": "AnkiAI/1.0"
            }
        )
        
        time.sleep(0.01)  # 模拟网络延迟
        
        # 测试API响应日志
        logger.api_response_log(
            request_id=request_id,
            provider="openai",
            status_code=200,
            response_content=json.dumps({
                "id": f"chatcmpl-{i+1}",
                "object": "chat.completion",
                "created": int(time.time()),
                "model": "gpt-4",
                "choices": [{
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": f"这是测试响应 {i+1}"
                    },
                    "finish_reason": "stop"
                }],
                "usage": {
                    "prompt_tokens": 20 + i*5,
                    "completion_tokens": 15 + i*3,
                    "total_tokens": 35 + i*8
                }
            }, ensure_ascii=False),
            response_time=0.5 + i*0.1,
            usage={
                "prompt_tokens": 20 + i*5,
                "completion_tokens": 15 + i*3,
                "total_tokens": 35 + i*8
            },
            response_headers={
                "Content-Type": "application/json",
                "X-RateLimit-Remaining": str(4999 - i),
                "X-RateLimit-Reset": str(int(time.time()) + 3600)
            }
        )
    
    # 测试Gemini请求
    request_id = logger.generate_api_request_id()
    logger.api_request_log(
        request_id=request_id,
        provider="gemini",
        url="https://generativelanguage.googleapis.com/v1/models/gemini-pro:generateContent",
        payload={
            "contents": [{
                "parts": [{"text": "测试Gemini API"}]
            }],
            "generationConfig": {
                "temperature": 0.7,
                "maxOutputTokens": 1000
            }
        }
    )
    
    logger.api_response_log(
        request_id=request_id,
        provider="gemini",
        status_code=200,
        response_content=json.dumps({
            "candidates": [{
                "content": {
                    "parts": [{"text": "这是Gemini的测试响应"}],
                    "role": "model"
                },
                "finishReason": "STOP"
            }],
            "usageMetadata": {
                "promptTokenCount": 15,
                "candidatesTokenCount": 20,
                "totalTokenCount": 35
            }
        }, ensure_ascii=False),
        response_time=0.8,
        usage={
            "promptTokenCount": 15,
            "candidatesTokenCount": 20,
            "totalTokenCount": 35
        },
        response_headers={
            "Content-Type": "application/json",
            "X-Goog-Api-Key": "***"
        }
    )
    
    # 测试错误响应
    error_request_id = logger.generate_api_request_id()
    logger.api_request_log(
        request_id=error_request_id,
        provider="openai",
        url="https://api.openai.com/v1/chat/completions",
        payload={"model": "gpt-4", "messages": [{"role": "user", "content": "test"}]},
        headers={"Authorization": "Bearer invalid-key"}
    )
    
    logger.api_response_log(
        request_id=error_request_id,
        provider="openai",
        status_code=401,
        response_content=json.dumps({
            "error": {
                "message": "Invalid API key provided",
                "type": "invalid_request_error",
                "code": "invalid_api_key"
            }
        }),
        response_time=0.2,
        response_headers={
            "Content-Type": "application/json",
            "X-RateLimit-Remaining": "0"
        }
    )
    
    print("✅ 四级分层日志测试完成")
    
    # 显示日志文件状态
    print("\n📊 日志文件状态:")
    status = logger.get_log_status()
    for log_type, info in status.items():
        print(f"  {log_type.upper()}: {info['lines']} 行, {info['size_mb']:.3f} MB")
    
    # 显示日志文件路径
    print("\n📁 日志文件路径:")
    paths = logger.get_log_file_paths()
    for log_type, path in paths.items():
        print(f"  {log_type.upper()}: {path}")
    
    return True


def test_log_separation():
    """测试日志分离效果"""
    print("\n🔍 测试日志分离效果")
    print("=" * 50)
    
    logger = ComprehensiveLogger()
    
    # 检查各个日志文件的内容
    log_types = ["ui", "debug", "api_requests", "api_responses"]
    
    for log_type in log_types:
        print(f"\n📄 {log_type.upper()}日志内容 (最后5行):")
        print("-" * 30)
        content = logger.get_log_content(log_type, lines=5)
        if content.strip():
            print(content)
        else:
            print("(暂无内容)")
    
    return True


def main():
    """主函数"""
    print("🚀 四级分层日志系统测试")
    print("=" * 60)
    print()
    print("本测试将验证四个独立的日志级别：")
    print("1. UI日志 - 用户界面显示的简洁状态消息")
    print("2. 调试日志 - 开发调试用的详细执行信息")
    print("3. API请求日志 - 专门记录API请求报文")
    print("4. API响应日志 - 专门记录API响应报文")
    print()
    
    try:
        # 运行测试
        test_four_tier_logging()
        test_log_separation()
        
        print("\n" + "=" * 60)
        print("✅ 所有测试通过！")
        print("四级分层日志系统工作正常")
        
    except Exception as e:
        print(f"\n❌ 测试失败: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    return True


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
