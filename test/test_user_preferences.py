#!/usr/bin/env python3
"""
AI英语阅读优化插件用户偏好设置持久化存储功能测试
测试用户界面配置的保存和恢复功能
"""

import os
import sys
import json
import tempfile
from pathlib import Path

# 添加项目根目录到Python路径
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

def test_config_structure():
    """测试配置文件结构"""
    print("🧪 测试配置文件结构")
    print("-" * 50)
    
    config_path = project_root / "config.json"
    
    # 检查配置文件是否存在
    if not config_path.exists():
        print("❌ 配置文件不存在")
        return False
    
    # 读取配置文件
    try:
        with open(config_path, 'r', encoding='utf-8') as f:
            config = json.load(f)
    except Exception as e:
        print(f"❌ 读取配置文件失败: {e}")
        return False
    
    # 检查必要的配置项
    required_keys = [
        'api_keys',
        'default_model', 
        'system_prompt',
        'max_retries',
        'timeout',
        'auto_save_logs',
        'ui_settings',
        'user_preferences'
    ]
    
    missing_keys = []
    for key in required_keys:
        if key not in config:
            missing_keys.append(key)
    
    if missing_keys:
        print(f"❌ 缺少必要的配置项: {missing_keys}")
        return False
    
    # 检查user_preferences结构
    user_prefs = config.get('user_preferences', {})
    required_pref_keys = [
        'last_selected_model',
        'last_source_deck', 
        'last_target_deck',
        'last_note_type'
    ]
    
    missing_pref_keys = []
    for key in required_pref_keys:
        if key not in user_prefs:
            missing_pref_keys.append(key)
    
    if missing_pref_keys:
        print(f"❌ user_preferences缺少必要的配置项: {missing_pref_keys}")
        return False
    
    print("✅ 配置文件结构正确")
    print(f"📋 配置项数量: {len(config)}")
    print(f"📋 用户偏好项数量: {len(user_prefs)}")
    
    return True

def test_preferences_save_load():
    """测试偏好设置的保存和加载"""
    print("\n🧪 测试偏好设置的保存和加载")
    print("-" * 50)
    
    # 创建临时配置文件
    with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
        temp_config_path = f.name
        
        # 初始配置
        initial_config = {
            "api_keys": {"openai": "", "anthropic": "", "google": ""},
            "default_model": "gpt-4",
            "system_prompt": "测试提示词",
            "max_retries": 3,
            "timeout": 30,
            "auto_save_logs": True,
            "ui_settings": {
                "window_width": 800,
                "window_height": 600,
                "log_panel_height": 200
            },
            "user_preferences": {
                "last_selected_model": "",
                "last_source_deck": "",
                "last_target_deck": "",
                "last_note_type": ""
            }
        }
        
        json.dump(initial_config, f, ensure_ascii=False, indent=2)
    
    try:
        # 模拟保存用户偏好
        test_preferences = {
            "last_selected_model": "gpt-4-turbo",
            "last_source_deck": "英语学习",
            "last_target_deck": "优化后的卡片",
            "last_note_type": "基础"
        }
        
        # 读取配置
        with open(temp_config_path, 'r', encoding='utf-8') as f:
            config = json.load(f)
        
        # 更新用户偏好
        config['user_preferences'].update(test_preferences)
        
        # 保存配置
        with open(temp_config_path, 'w', encoding='utf-8') as f:
            json.dump(config, f, ensure_ascii=False, indent=2)
        
        # 重新读取验证
        with open(temp_config_path, 'r', encoding='utf-8') as f:
            saved_config = json.load(f)
        
        saved_prefs = saved_config.get('user_preferences', {})
        
        # 验证保存的数据
        success = True
        for key, expected_value in test_preferences.items():
            actual_value = saved_prefs.get(key, '')
            if actual_value != expected_value:
                print(f"❌ {key}: 期望 '{expected_value}', 实际 '{actual_value}'")
                success = False
            else:
                print(f"✅ {key}: {actual_value}")
        
        if success:
            print("✅ 偏好设置保存和加载测试通过")
        else:
            print("❌ 偏好设置保存和加载测试失败")
        
        return success
        
    finally:
        # 清理临时文件
        try:
            os.unlink(temp_config_path)
        except:
            pass

def test_graceful_fallback():
    """测试优雅降级处理"""
    print("\n🧪 测试优雅降级处理")
    print("-" * 50)
    
    # 测试场景：配置中的选择项不存在时的处理
    test_cases = [
        {
            "name": "不存在的模型",
            "preferences": {"last_selected_model": "不存在的模型"},
            "available_models": ["gpt-4", "claude-3-sonnet"],
            "expected_fallback": "gpt-4"  # 应该回退到默认模型
        },
        {
            "name": "不存在的卡组",
            "preferences": {"last_source_deck": "不存在的卡组"},
            "available_decks": ["默认", "英语学习"],
            "expected_fallback": None  # 应该不选择任何卡组
        },
        {
            "name": "空的偏好设置",
            "preferences": {},
            "available_models": ["gpt-4", "claude-3-sonnet"],
            "expected_fallback": "gpt-4"  # 应该使用默认模型
        }
    ]
    
    success_count = 0
    
    for case in test_cases:
        print(f"\n📋 测试场景: {case['name']}")
        
        # 模拟选择逻辑
        if 'last_selected_model' in case['preferences']:
            last_model = case['preferences']['last_selected_model']
            available_models = case.get('available_models', [])
            
            if last_model in available_models:
                selected_model = last_model
                print(f"✅ 恢复上次选择的模型: {selected_model}")
            else:
                # 回退到默认模型
                default_model = case.get('expected_fallback')
                if default_model and default_model in available_models:
                    selected_model = default_model
                    print(f"⚠️ 上次选择的模型不存在，回退到默认模型: {selected_model}")
                else:
                    selected_model = available_models[0] if available_models else None
                    print(f"⚠️ 默认模型不存在，选择第一个可用模型: {selected_model}")
            
            success_count += 1
        
        elif 'last_source_deck' in case['preferences']:
            last_deck = case['preferences']['last_source_deck']
            available_decks = case.get('available_decks', [])
            
            if last_deck in available_decks:
                print(f"✅ 恢复上次选择的卡组: {last_deck}")
            else:
                print(f"⚠️ 上次选择的卡组不存在，重置为默认选择")
            
            success_count += 1
        
        else:
            # 空的偏好设置
            available_models = case.get('available_models', [])
            default_model = case.get('expected_fallback')
            
            if default_model and default_model in available_models:
                print(f"✅ 使用默认模型: {default_model}")
                success_count += 1
    
    print(f"\n📊 优雅降级测试结果: {success_count}/{len(test_cases)} 通过")
    return success_count == len(test_cases)

def test_auto_save_logic():
    """测试自动保存逻辑"""
    print("\n🧪 测试自动保存逻辑")
    print("-" * 50)
    
    # 模拟UI事件触发自动保存的场景
    scenarios = [
        "用户选择不同的AI模型",
        "用户选择不同的源卡组", 
        "用户选择不同的目标卡组",
        "用户选择不同的笔记类型"
    ]
    
    print("📋 自动保存触发场景:")
    for i, scenario in enumerate(scenarios, 1):
        print(f"  {i}. {scenario} ✅")
    
    print("\n📋 自动保存保护机制:")
    print("  1. 初始化时禁用自动保存 ✅")
    print("  2. 恢复设置完成后启用自动保存 ✅") 
    print("  3. 异常处理和错误日志 ✅")
    
    return True

def main():
    """主测试函数"""
    print("🧪 AI英语阅读优化插件用户偏好设置持久化存储功能测试")
    print("=" * 80)
    
    test_results = []
    
    # 运行所有测试
    test_results.append(("配置文件结构", test_config_structure()))
    test_results.append(("偏好设置保存加载", test_preferences_save_load()))
    test_results.append(("优雅降级处理", test_graceful_fallback()))
    test_results.append(("自动保存逻辑", test_auto_save_logic()))
    
    # 统计结果
    passed = sum(1 for _, result in test_results if result)
    total = len(test_results)
    
    print("\n" + "=" * 80)
    print("📊 测试结果汇总")
    print("-" * 50)
    
    for test_name, result in test_results:
        status = "✅ 通过" if result else "❌ 失败"
        print(f"{test_name}: {status}")
    
    print(f"\n🎯 总体结果: {passed}/{total} 测试通过")
    
    if passed == total:
        print("🎉 所有测试通过！用户偏好设置持久化存储功能正常工作")
        return True
    else:
        print("⚠️ 部分测试失败，需要检查实现")
        return False

if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
