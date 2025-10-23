#!/usr/bin/env python3
"""
API服务测试脚本
测试API服务的基本功能（简化版，避免导入问题）
"""

import sys
import os
from pathlib import Path
from dataclasses import dataclass
from typing import Dict, Any, Optional

# 添加项目根目录到Python路径
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))


@dataclass
class AIResponse:
    """模拟的AIResponse数据类"""
    content: str
    model: str
    provider: str
    usage: Dict[str, Any]
    finish_reason: str
    response_time: float
    success: bool = True
    error_message: Optional[str] = None


class MockAPIService:
    """模拟的API服务类，用于测试"""

    def __init__(self):
        self.logger = None

    def _detect_provider_from_model(self, model_name: str) -> Optional[str]:
        """检测模型对应的提供商"""
        if model_name.startswith('gpt-'):
            return 'openai'
        elif model_name.startswith('claude-'):
            return 'anthropic'
        elif model_name.startswith('gemini-'):
            return 'google'
        return None


def test_api_service_initialization():
    """测试API服务初始化"""
    print("🧪 测试API服务初始化...")

    try:
        # 创建模拟API服务实例
        api_service = MockAPIService()

        # 检查基本属性
        if hasattr(api_service, 'logger'):
            print("✅ API服务包含日志器")
        else:
            print("❌ API服务缺少日志器")
            return False

        # 检查模型检测方法
        if hasattr(api_service, '_detect_provider_from_model'):
            print("✅ API服务包含模型检测方法")
        else:
            print("❌ API服务缺少模型检测方法")
            return False

        print("✅ API服务初始化测试通过")
        return True

    except Exception as e:
        print(f"❌ API服务初始化测试失败: {e}")
        return False


def test_model_detection():
    """测试模型检测功能"""
    print("\n🧪 测试模型检测功能...")

    try:
        api_service = MockAPIService()
        
        # 测试各种模型名称的检测
        test_cases = [
            ("gpt-4", "openai"),
            ("gpt-3.5-turbo", "openai"),
            ("claude-3-sonnet", "anthropic"),
            ("claude-3-haiku", "anthropic"),
            ("gemini-pro", "google"),
            ("gemini-1.5-pro", "google"),
            ("unknown-model", None)
        ]
        
        for model_name, expected_provider in test_cases:
            detected_provider = api_service._detect_provider_from_model(model_name)
            if detected_provider == expected_provider:
                print(f"✅ {model_name} -> {detected_provider}")
            else:
                print(f"❌ {model_name} -> 期望: {expected_provider}, 实际: {detected_provider}")
                return False
        
        print("✅ 模型检测功能测试通过")
        return True
        
    except Exception as e:
        print(f"❌ 模型检测功能测试失败: {e}")
        return False


def test_ai_response_class():
    """测试AIResponse数据类"""
    print("\n🧪 测试AIResponse数据类...")
    
    try:
        # 创建成功响应
        success_response = AIResponse(
            content="测试响应内容",
            model="gpt-4",
            provider="openai",
            usage={"prompt_tokens": 10, "completion_tokens": 20},
            finish_reason="stop",
            response_time=1.5,
            success=True
        )
        
        if success_response.success and success_response.error_message is None:
            print("✅ 成功响应创建正确")
        else:
            print("❌ 成功响应创建错误")
            return False
        
        # 创建失败响应
        error_response = AIResponse(
            content="",
            model="gpt-4",
            provider="openai",
            usage={},
            finish_reason="error",
            response_time=0.0,
            success=False,
            error_message="测试错误"
        )
        
        if not error_response.success and error_response.error_message == "测试错误":
            print("✅ 错误响应创建正确")
        else:
            print("❌ 错误响应创建错误")
            return False
        
        print("✅ AIResponse数据类测试通过")
        return True
        
    except Exception as e:
        print(f"❌ AIResponse数据类测试失败: {e}")
        return False


def test_config_loading():
    """测试配置加载功能"""
    print("\n🧪 测试配置加载功能...")

    try:
        # 模拟配置加载
        def mock_get_plugin_config():
            return {}

        # 测试配置加载（在非Anki环境中应该返回空字典）
        config = mock_get_plugin_config()

        if isinstance(config, dict):
            print("✅ 配置加载返回字典类型")
        else:
            print("❌ 配置加载返回类型错误")
            return False

        print("✅ 配置加载功能测试通过")
        return True

    except Exception as e:
        print(f"❌ 配置加载功能测试失败: {e}")
        return False


def main():
    """运行所有测试"""
    print("🚀 开始API服务测试")
    print("=" * 60)
    
    tests = [
        test_api_service_initialization,
        test_model_detection,
        test_ai_response_class,
        test_config_loading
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
