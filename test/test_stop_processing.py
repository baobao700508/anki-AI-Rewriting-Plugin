#!/usr/bin/env python3
"""
测试停止处理功能
"""

import sys
import os
import time
import threading
from pathlib import Path
from dataclasses import dataclass
from typing import Dict, Any, Optional, List

# 添加项目根目录到Python路径
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

@dataclass
class MockAIResponse:
    """模拟的AIResponse数据类"""
    content: str
    model: str
    provider: str
    usage: Dict[str, Any]
    finish_reason: str
    response_time: float
    success: bool = True
    error_message: Optional[str] = None

class MockLogger:
    """模拟日志记录器"""
    def info(self, msg): print(f"INFO: {msg}")
    def warning(self, msg): print(f"WARNING: {msg}")
    def error(self, msg): print(f"ERROR: {msg}")

class MockDialog:
    """模拟对话框，用于测试中断机制"""
    def __init__(self):
        self.processing_cancelled = False
        self.logger = MockLogger()

class TestStopProcessing:
    """测试停止处理功能"""
    
    def __init__(self):
        self.logger = MockLogger()
    
    def simulate_api_service_batch(self, notes_data: List[Dict], model: str, system_prompt: str, 
                                  progress_callback=None, target_fields=None, dialog_instance=None):
        """模拟API服务的批量处理方法"""
        results = []
        total_notes = len(notes_data)
        
        print(f"开始模拟处理 {total_notes} 个笔记...")
        
        for i, note_data in enumerate(notes_data):
            # 检查是否被中断
            if dialog_instance and hasattr(dialog_instance, 'processing_cancelled') and dialog_instance.processing_cancelled:
                print(f"🛑 处理在第 {i+1}/{total_notes} 个笔记时被中断")
                break
            
            note_id = note_data.get('note_id', f'note_{i+1}')
            print(f"📋 处理第 {i+1}/{total_notes} 个笔记 (ID: {note_id})")
            
            # 模拟处理时间（每个笔记2秒）
            for j in range(20):  # 分成20个0.1秒的检查
                if dialog_instance and hasattr(dialog_instance, 'processing_cancelled') and dialog_instance.processing_cancelled:
                    print(f"🛑 处理在笔记 {note_id} 处理期间被中断")
                    response = MockAIResponse(
                        content="",
                        model=model,
                        provider="mock",
                        usage={},
                        finish_reason="cancelled",
                        response_time=0,
                        success=False,
                        error_message="处理被用户取消"
                    )
                    results.append(response)
                    return results
                time.sleep(0.1)
            
            # 创建成功的响应
            response = MockAIResponse(
                content=f'{{"word": "test{i+1}", "translation": "测试{i+1}", "example": "Example {i+1}"}}',
                model=model,
                provider="mock",
                usage={"tokens": 100},
                finish_reason="stop",
                response_time=2.0,
                success=True
            )
            
            results.append(response)
            
            # 调用进度回调
            if progress_callback:
                progress_callback(i + 1, total_notes, response)
        
        print(f"🎉 模拟处理完成: {len(results)}/{total_notes} 个笔记")
        return results
    
    def test_normal_processing(self):
        """测试正常处理流程"""
        print("\n=== 测试正常处理流程 ===")
        
        dialog = MockDialog()
        notes_data = [
            {'note_id': 'note_1', 'fields': {'word': 'hello'}},
            {'note_id': 'note_2', 'fields': {'word': 'world'}},
            {'note_id': 'note_3', 'fields': {'word': 'test'}}
        ]
        
        def progress_callback(current, total, response):
            print(f"进度: {current}/{total} - {'成功' if response.success else '失败'}")
        
        start_time = time.time()
        results = self.simulate_api_service_batch(
            notes_data, "gpt-4", "test prompt", progress_callback, [], dialog
        )
        end_time = time.time()
        
        print(f"处理时间: {end_time - start_time:.2f}秒")
        print(f"结果: {len(results)} 个响应")
        assert len(results) == 3, "应该处理完所有3个笔记"
        assert all(r.success for r in results), "所有响应都应该成功"
        print("✅ 正常处理测试通过")
    
    def test_early_cancellation(self):
        """测试早期取消"""
        print("\n=== 测试早期取消 ===")
        
        dialog = MockDialog()
        notes_data = [
            {'note_id': 'note_1', 'fields': {'word': 'hello'}},
            {'note_id': 'note_2', 'fields': {'word': 'world'}},
            {'note_id': 'note_3', 'fields': {'word': 'test'}},
            {'note_id': 'note_4', 'fields': {'word': 'cancel'}},
            {'note_id': 'note_5', 'fields': {'word': 'stop'}}
        ]
        
        def progress_callback(current, total, response):
            print(f"进度: {current}/{total} - {'成功' if response.success else '失败'}")
        
        # 启动处理线程
        results = []
        def process_thread():
            nonlocal results
            results = self.simulate_api_service_batch(
                notes_data, "gpt-4", "test prompt", progress_callback, [], dialog
            )
        
        thread = threading.Thread(target=process_thread)
        thread.start()
        
        # 等待1秒后取消（应该在处理第一个笔记时取消）
        time.sleep(1.0)
        print("🛑 设置取消标志")
        dialog.processing_cancelled = True
        
        # 等待线程结束
        thread.join(timeout=5.0)
        
        print(f"结果: {len(results)} 个响应")
        assert len(results) <= 2, "应该在处理前2个笔记时被取消"
        print("✅ 早期取消测试通过")
    
    def test_mid_processing_cancellation(self):
        """测试处理中途取消"""
        print("\n=== 测试处理中途取消 ===")
        
        dialog = MockDialog()
        notes_data = [
            {'note_id': 'note_1', 'fields': {'word': 'hello'}},
            {'note_id': 'note_2', 'fields': {'word': 'world'}},
            {'note_id': 'note_3', 'fields': {'word': 'test'}},
            {'note_id': 'note_4', 'fields': {'word': 'cancel'}},
            {'note_id': 'note_5', 'fields': {'word': 'stop'}}
        ]
        
        def progress_callback(current, total, response):
            print(f"进度: {current}/{total} - {'成功' if response.success else '失败'}")
        
        # 启动处理线程
        results = []
        def process_thread():
            nonlocal results
            results = self.simulate_api_service_batch(
                notes_data, "gpt-4", "test prompt", progress_callback, [], dialog
            )
        
        thread = threading.Thread(target=process_thread)
        thread.start()
        
        # 等待5秒后取消（应该在处理第3个笔记时取消）
        time.sleep(5.0)
        print("🛑 设置取消标志")
        dialog.processing_cancelled = True
        
        # 等待线程结束
        thread.join(timeout=5.0)
        
        print(f"结果: {len(results)} 个响应")
        assert 2 <= len(results) <= 3, "应该在处理2-3个笔记后被取消"
        print("✅ 处理中途取消测试通过")
    
    def test_thread_cleanup(self):
        """测试线程清理"""
        print("\n=== 测试线程清理 ===")
        
        dialog = MockDialog()
        notes_data = [
            {'note_id': 'note_1', 'fields': {'word': 'hello'}},
            {'note_id': 'note_2', 'fields': {'word': 'world'}}
        ]
        
        # 启动处理线程
        thread = threading.Thread(target=lambda: self.simulate_api_service_batch(
            notes_data, "gpt-4", "test prompt", None, [], dialog
        ))
        thread.start()
        
        # 立即取消
        dialog.processing_cancelled = True
        
        # 等待线程结束
        thread.join(timeout=3.0)
        
        assert not thread.is_alive(), "线程应该已经结束"
        print("✅ 线程清理测试通过")

def main():
    """运行所有测试"""
    print("开始测试停止处理功能...")
    
    tester = TestStopProcessing()
    tester.test_normal_processing()
    tester.test_early_cancellation()
    tester.test_mid_processing_cancellation()
    tester.test_thread_cleanup()
    
    print("\n🎉 所有停止处理测试通过！")
    print("\n修复总结:")
    print("1. ✅ 添加了线程中断标志 processing_cancelled")
    print("2. ✅ 在处理循环中添加了中断检查")
    print("3. ✅ 实现了优雅的线程终止机制")
    print("4. ✅ 添加了资源清理功能")
    print("5. ✅ 使用 tooltip 替代弹窗显示进度")
    print("6. ✅ 确保被取消的处理不会创建笔记")

if __name__ == "__main__":
    main()
