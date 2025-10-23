"""
三级分层日志系统模块
提供UI日志、调试日志、API通信日志的分层记录和管理功能
"""

import os
import sys
import logging
import datetime
import traceback
import threading
import uuid
import json
from pathlib import Path
from typing import Optional, Callable, Dict, Any
from aqt import mw


class ComprehensiveLogger:
    """三级分层日志记录器"""

    def __init__(self, log_callback: Optional[Callable] = None):
        self.log_callback = log_callback  # UI日志回调函数

        # 四个独立的日志记录器
        self.ui_logger = None           # UI级别日志
        self.debug_logger = None        # 调试级别日志
        self.api_request_logger = None  # API请求日志
        self.api_response_logger = None # API响应日志

        # 日志文件限制配置
        self.MAX_FILE_SIZE_MB = 10  # 单个日志文件最大大小（MB）
        self.MAX_FILE_LINES = 10000  # 单个日志文件最大行数
        self.CLEANUP_KEEP_LINES = 5000  # 清理时保留的最新行数
        self.CHECK_INTERVAL = 100  # 每写入多少条日志检查一次文件大小

        # 检查计数器和锁（每个日志文件独立）
        self.log_counts = {"ui": 0, "debug": 0, "api_requests": 0, "api_responses": 0}
        self.cleanup_locks = {
            "ui": threading.Lock(),
            "debug": threading.Lock(),
            "api_requests": threading.Lock(),
            "api_responses": threading.Lock()
        }

        # API通信追踪
        self.api_request_counter = 0
        self.api_counter_lock = threading.Lock()

        self.setup_logging_system()

    def setup_logging_system(self):
        """设置三级分层日志系统，带最终回退方案
        回退策略：
        1) 优先选择开发路径(.dev_version) → 若无或无写权限，则根据情况回退
        2) 生产路径(插件目录/logs)不可写 → 回退到用户主目录 ~/anki_ai_optimizer_logs/
        3) 回退路径也不可用 → 降级为仅输出到控制台（不崩溃）
        """
        addon_dir = os.path.dirname(os.path.dirname(__file__))
        dev_version_file = os.path.join(addon_dir, ".dev_version")

        project_root = None
        fallback_reason = None

        # 首先尝试开发环境路径
        if os.path.exists(dev_version_file):
            try:
                with open(dev_version_file, 'r', encoding='utf-8') as f:
                    dev_project_path = f.read().strip()
                # 开发环境：只有当路径存在且可写时才使用，否则直接进入最终回退
                if dev_project_path and os.path.exists(dev_project_path) and self._ensure_writable_dir(os.path.join(dev_project_path, "logs")):
                    project_root = dev_project_path
                else:
                    fallback_reason = "dev_path_invalid_or_not_writable"
            except Exception as e:
                fallback_reason = f"dev_path_read_error: {e}"

        # 如果不是开发环境或开发路径不可用，则尝试生产路径（插件目录/logs）
        if project_root is None and fallback_reason is None:
            project_root = addon_dir
            logs_dir_candidate = os.path.join(project_root, "logs")
            if not self._ensure_writable_dir(logs_dir_candidate):
                fallback_reason = "addon_logs_dir_not_writable"

        # 根据结果设置日志目录/文件，或进入回退
        if fallback_reason:
            # 尝试启用回退路径
            self._activate_fallback_logging(fallback_reason)
            return

        # 正常可写：设置日志目录与文件
        self.logs_dir = os.path.join(project_root, "logs")
        self.log_files = {
            "ui": os.path.join(self.logs_dir, "ui.log"),
            "debug": os.path.join(self.logs_dir, "debug.log"),
            "api_requests": os.path.join(self.logs_dir, "api_requests.log"),
            "api_responses": os.path.join(self.logs_dir, "api_responses.log")
        }

        try:
            # 创建四个独立的日志记录器
            self.setup_loggers()
        except Exception as e:
            # FileHandler 创建失败等情况，直接回退
            self._activate_fallback_logging(f"filehandler_error: {e}")
            return

        # 启动时检查所有日志文件
        self._check_all_log_files_on_startup()

    def _ensure_writable_dir(self, dir_path: str) -> bool:
        """确保目录可写：可创建且能写入测试文件"""
        try:
            os.makedirs(dir_path, exist_ok=True)
            test_file = os.path.join(dir_path, ".write_test")
            with open(test_file, 'a', encoding='utf-8') as tf:
                tf.write("ok\n")
            try:
                os.remove(test_file)
            except Exception:
                pass
            return True
        except Exception:
            return False

    def _activate_fallback_logging(self, reason: str):
        """启用回退日志路径或降级为控制台输出"""
        from pathlib import Path as _Path
        fallback_dir = os.path.join(str(_Path.home()), "anki_ai_optimizer_logs")

        # 控制台告警
        print(f"⚠️ 日志系统初始化回退：{reason}")

        if self._ensure_writable_dir(fallback_dir):
            # 使用回退路径
            self.logs_dir = fallback_dir
            self.log_files = {
                "ui": os.path.join(self.logs_dir, "ui.log"),
                "debug": os.path.join(self.logs_dir, "debug.log"),
                "api_requests": os.path.join(self.logs_dir, "api_requests.log"),
                "api_responses": os.path.join(self.logs_dir, "api_responses.log")
            }
            try:
                self.setup_loggers()
                # 记录回退事件（文件与UI）
                try:
                    self.debug_log(f"日志系统已回退到备用位置: {self.logs_dir}", level="warning", category="SYSTEM")
                except Exception:
                    pass
                try:
                    self.ui_log("⚠️ 日志系统已回退到备用位置")
                except Exception:
                    pass
                print(f"⚠️ 日志已写入回退位置: {self.logs_dir}")
                # 启动时检查
                self._check_all_log_files_on_startup()
                return
            except Exception as e:
                print(f"⚠️ 回退路径设置文件日志失败，将降级为控制台输出: {e}")
                # 继续降级为控制台
        else:
            print(f"⚠️ 无法创建回退目录: {fallback_dir}，将降级为控制台输出")

        # 最终降级：仅控制台输出，不崩溃
        self._setup_stream_loggers()
        try:
            self.ui_log("⚠️ 日志系统已回退到仅控制台输出")
        except Exception:
            pass

    def _setup_stream_loggers(self):
        """使用控制台输出（StreamHandler）作为最终降级方案，确保不崩溃"""
        # 定义日志器
        self.ui_logger = logging.getLogger("anki_ai_plugin_ui")
        self.ui_logger.setLevel(logging.INFO)
        self.ui_logger.handlers.clear()

        self.debug_logger = logging.getLogger("anki_ai_plugin_debug")
        self.debug_logger.setLevel(logging.DEBUG)
        self.debug_logger.handlers.clear()

        self.api_request_logger = logging.getLogger("anki_ai_plugin_api_requests")
        self.api_request_logger.setLevel(logging.INFO)
        self.api_request_logger.handlers.clear()

        self.api_response_logger = logging.getLogger("anki_ai_plugin_api_responses")
        self.api_response_logger.setLevel(logging.INFO)
        self.api_response_logger.handlers.clear()

        # 控制台处理器
        stream_formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s',
                                             datefmt='%Y-%m-%d %H:%M:%S')
        for lg in [self.ui_logger, self.debug_logger, self.api_request_logger, self.api_response_logger]:
            sh = logging.StreamHandler(stream=sys.stdout)
            sh.setFormatter(stream_formatter)
            lg.addHandler(sh)

    def setup_loggers(self):
        """设置四个独立的日志记录器"""

        # 1. UI日志记录器 - 简洁格式，面向用户
        self.ui_logger = logging.getLogger("anki_ai_plugin_ui")
        self.ui_logger.setLevel(logging.INFO)
        self.ui_logger.handlers.clear()

        ui_handler = logging.FileHandler(self.log_files["ui"], encoding='utf-8')
        ui_formatter = logging.Formatter(
            '%(asctime)s - %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        ui_handler.setFormatter(ui_formatter)
        self.ui_logger.addHandler(ui_handler)

        # 2. 调试日志记录器 - 详细格式，包含所有调试信息
        self.debug_logger = logging.getLogger("anki_ai_plugin_debug")
        self.debug_logger.setLevel(logging.DEBUG)
        self.debug_logger.handlers.clear()

        debug_handler = logging.FileHandler(self.log_files["debug"], encoding='utf-8')
        debug_formatter = logging.Formatter(
            '%(asctime)s - %(levelname)s - %(funcName)s:%(lineno)d - %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        debug_handler.setFormatter(debug_formatter)
        self.debug_logger.addHandler(debug_handler)

        # 3. API请求日志记录器 - 专门记录API请求报文
        self.api_request_logger = logging.getLogger("anki_ai_plugin_api_requests")
        self.api_request_logger.setLevel(logging.INFO)
        self.api_request_logger.handlers.clear()

        api_request_handler = logging.FileHandler(self.log_files["api_requests"], encoding='utf-8')
        api_request_formatter = logging.Formatter(
            '%(asctime)s - %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S.%f'  # 包含微秒的精确时间戳
        )
        api_request_handler.setFormatter(api_request_formatter)
        self.api_request_logger.addHandler(api_request_handler)

        # 4. API响应日志记录器 - 专门记录API响应报文
        self.api_response_logger = logging.getLogger("anki_ai_plugin_api_responses")
        self.api_response_logger.setLevel(logging.INFO)
        self.api_response_logger.handlers.clear()

        api_response_handler = logging.FileHandler(self.log_files["api_responses"], encoding='utf-8')
        api_response_formatter = logging.Formatter(
            '%(asctime)s - %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S.%f'  # 包含微秒的精确时间戳
        )
        api_response_handler.setFormatter(api_response_formatter)
        self.api_response_logger.addHandler(api_response_handler)

    def _check_all_log_files_on_startup(self):
        """启动时检查所有日志文件是否需要清理"""
        for log_type in ["ui", "debug", "api_requests", "api_responses"]:
            try:
                if os.path.exists(self.log_files[log_type]):
                    self._check_and_cleanup_log_file(log_type)
            except Exception as e:
                # 启动时的错误不应该影响正常功能
                print(f"启动时检查{log_type}日志文件失败: {e}")

    def _get_file_size_mb(self, file_path: str) -> float:
        """获取文件大小（MB）"""
        try:
            if os.path.exists(file_path):
                size_bytes = os.path.getsize(file_path)
                return size_bytes / (1024 * 1024)
            return 0.0
        except Exception:
            return 0.0

    def _get_file_line_count(self, file_path: str) -> int:
        """获取文件行数"""
        try:
            if not os.path.exists(file_path):
                return 0
            with open(file_path, 'r', encoding='utf-8') as f:
                return sum(1 for _ in f)
        except Exception:
            return 0

    def _should_cleanup_file(self, log_type: str) -> bool:
        """判断指定类型的日志文件是否需要清理"""
        log_file = self.log_files[log_type]
        if not os.path.exists(log_file):
            return False

        # 检查文件大小
        size_mb = self._get_file_size_mb(log_file)
        if size_mb > self.MAX_FILE_SIZE_MB:
            return True

        # 检查行数
        line_count = self._get_file_line_count(log_file)
        if line_count > self.MAX_FILE_LINES:
            return True

        return False

    def _cleanup_log_file(self, log_type: str) -> bool:
        """清理指定类型的日志文件，保留最新的指定行数"""
        try:
            log_file = self.log_files[log_type]
            if not os.path.exists(log_file):
                return True

            # 读取文件的最后 CLEANUP_KEEP_LINES 行
            with open(log_file, 'r', encoding='utf-8') as f:
                lines = f.readlines()

            if len(lines) <= self.CLEANUP_KEEP_LINES:
                return True  # 不需要清理

            # 保留最新的行
            keep_lines = lines[-self.CLEANUP_KEEP_LINES:]

            # 创建临时文件
            temp_file = log_file + '.tmp'
            with open(temp_file, 'w', encoding='utf-8') as f:
                # 添加清理标记
                cleanup_time = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                f.write(f"# {log_type.upper()}日志文件已于 {cleanup_time} 清理，保留最新 {self.CLEANUP_KEEP_LINES} 行\n")
                f.write(f"# 原文件共 {len(lines)} 行，已删除 {len(lines) - self.CLEANUP_KEEP_LINES} 行\n")
                f.write("# " + "="*60 + "\n")
                f.writelines(keep_lines)

            # 原子性替换文件
            if os.name == 'nt':  # Windows
                if os.path.exists(log_file):
                    os.remove(log_file)
                os.rename(temp_file, log_file)
            else:  # Unix/Linux/macOS
                os.rename(temp_file, log_file)

            return True

        except Exception as e:
            # 清理临时文件
            temp_file = self.log_files[log_type] + '.tmp'
            if os.path.exists(temp_file):
                try:
                    os.remove(temp_file)
                except:
                    pass
            print(f"清理{log_type}日志文件失败 {self.log_files[log_type]}: {e}")
            return False

    def _check_and_cleanup_log_file(self, log_type: str):
        """检查并清理指定类型的日志文件"""
        with self.cleanup_locks[log_type]:
            if self._should_cleanup_file(log_type):
                log_file = self.log_files[log_type]
                old_size = self._get_file_size_mb(log_file)
                old_lines = self._get_file_line_count(log_file)

                if self._cleanup_log_file(log_type):
                    new_size = self._get_file_size_mb(log_file)
                    new_lines = self._get_file_line_count(log_file)

                    # 记录清理信息（避免递归调用）
                    cleanup_msg = (f"{log_type.upper()}日志文件已清理: "
                                 f"{old_size:.1f}MB({old_lines}行) -> "
                                 f"{new_size:.1f}MB({new_lines}行)")
                    print(cleanup_msg)

    # === 生成API处理ID ===
    def generate_api_request_id(self) -> str:
        """生成唯一的API请求ID"""
        with self.api_counter_lock:
            self.api_request_counter += 1
            timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
            return f"REQ_{timestamp}_{self.api_request_counter:04d}"

    # === UI级别日志方法 ===
    def ui_log(self, message: str):
        """记录UI级别日志 - 面向用户的简洁状态消息"""
        # 1) 始终写入文件（线程安全）
        self.ui_logger.info(message)

        # 2) 尝试安全地调用UI回调
        if self.log_callback:
            try:
                # 尝试使用 QTimer.singleShot 派发到主线程
                from aqt.qt import QTimer, QApplication
                app = QApplication.instance()
                if app is not None:
                    # 使用QTimer将回调派发到主线程
                    self.debug_logger.debug(f"[UI_LOG] 使用QTimer派发UI回调到主线程")
                    QTimer.singleShot(0, lambda: self._safe_invoke_ui_callback(message))
                else:
                    # 如果没有QApplication，直接调用（接受跨线程风险）
                    self.debug_logger.debug(f"[UI_LOG] QApplication不存在，直接调用UI回调")
                    self._safe_invoke_ui_callback(message)
            except Exception as e:
                # 如果QTimer失败，直接调用UI回调（确保UI功能不被完全破坏）
                self.debug_logger.error(f"[UI_LOG] QTimer派发失败: {str(e)}，尝试直接调用")
                try:
                    self._safe_invoke_ui_callback(message)
                except Exception as e2:
                    # 记录到debug日志，但不影响主流程
                    self.debug_logger.error(f"[UI_LOG] 直接调用UI回调也失败: {str(e2)}")
        else:
            self.debug_logger.warning(f"[UI_LOG] log_callback为None，跳过UI回调")

        # 3) 定期检查UI日志文件大小
        self.log_counts["ui"] += 1
        if self.log_counts["ui"] % self.CHECK_INTERVAL == 0:
            self._check_and_cleanup_log_file("ui")

    def _safe_invoke_ui_callback(self, message: str):
        """安全调用 UI 回调，确保不会因异常中断后台线程"""
        try:
            if self.log_callback:
                # 添加调试信息
                self.debug_logger.debug(f"[UI_CALLBACK] 尝试调用UI回调: {message[:50]}...")
                self.log_callback(message, "info")
                self.debug_logger.debug(f"[UI_CALLBACK] UI回调调用成功")
            else:
                self.debug_logger.warning(f"[UI_CALLBACK] log_callback为None，无法调用UI回调")
        except Exception as e:
            # 记录异常但不抛出
            self.debug_logger.error(f"[UI_CALLBACK] UI回调异常: {str(e)}")
            pass

    # === 调试级别日志方法 ===
    def debug_log(self, message: str, level: str = "info", category: str = "RUNTIME",
                  extra_info: Optional[Dict[str, Any]] = None):
        """记录调试级别日志 - 详细的程序执行信息"""
        # 添加类别标识
        formatted_message = f"[{category.upper()}] {message}"

        # 添加额外信息
        if extra_info:
            extra_str = " | ".join([f"{k}={v}" for k, v in extra_info.items()])
            formatted_message = f"{formatted_message} | {extra_str}"

        # 记录到调试日志文件
        if level == "info":
            self.debug_logger.info(formatted_message)
        elif level == "warning":
            self.debug_logger.warning(formatted_message)
        elif level == "error":
            self.debug_logger.error(formatted_message)
        elif level == "success":
            self.debug_logger.info(f"SUCCESS: {formatted_message}")
        elif level == "debug":
            self.debug_logger.debug(formatted_message)

        # 定期检查调试日志文件大小
        self.log_counts["debug"] += 1
        if self.log_counts["debug"] % self.CHECK_INTERVAL == 0:
            self._check_and_cleanup_log_file("debug")

    # === API通信日志方法 ===
    def api_request_log(self, request_id: str, provider: str, url: str, payload: Dict[str, Any],
                       headers: Optional[Dict[str, str]] = None):
        """记录API请求报文到专用的请求日志文件"""
        payload_json = json.dumps(payload, ensure_ascii=False, indent=2)

        # 构建请求信息
        request_info = {
            "url": url,
            "payload": payload
        }
        if headers:
            # 过滤敏感信息（API密钥等）
            safe_headers = {}
            for key, value in headers.items():
                if key.lower() in ['authorization', 'x-api-key', 'api-key']:
                    safe_headers[key] = f"{value[:10]}..." if len(value) > 10 else "***"
                else:
                    safe_headers[key] = value
            request_info["headers"] = safe_headers

        request_json = json.dumps(request_info, ensure_ascii=False, indent=2)
        message = f"REQUEST {request_id} -> {provider.upper()} | {request_json}"

        self.api_request_logger.info(message)

        # 定期检查API请求日志文件大小
        self.log_counts["api_requests"] += 1
        if self.log_counts["api_requests"] % self.CHECK_INTERVAL == 0:
            self._check_and_cleanup_log_file("api_requests")

    def api_response_log(self, request_id: str, provider: str, status_code: int,
                        response_content: str, response_time: float, usage: Optional[Dict] = None,
                        response_headers: Optional[Dict[str, str]] = None,
                        raw: Optional[Any] = None):
        """记录API响应报文到专用的响应日志文件"""

        # 构建响应信息
        response_info = {
            "status_code": status_code,
            "response_time": f"{response_time:.3f}s",
            "content": response_content
        }
        if usage:
            response_info["usage"] = usage
        if response_headers:
            # 过滤敏感的响应头
            safe_headers = {}
            for key, value in response_headers.items():
                if key.lower() not in ['set-cookie', 'authorization']:
                    safe_headers[key] = value
            if safe_headers:
                response_info["headers"] = safe_headers
        if raw is not None:
            # 原始响应体（字典/列表/字符串均可），方便调试定位解析问题
            try:
                response_info["raw"] = raw
            except Exception:
                # 保底：字符串化
                response_info["raw"] = str(raw)

        response_json = json.dumps(response_info, ensure_ascii=False, indent=2)
        message = f"RESPONSE {request_id} <- {provider.upper()} | {response_json}"

        self.api_response_logger.info(message)

        # 定期检查API响应日志文件大小
        self.log_counts["api_responses"] += 1
        if self.log_counts["api_responses"] % self.CHECK_INTERVAL == 0:
            self._check_and_cleanup_log_file("api_responses")

    # === 向后兼容的统一日志方法 ===
    def log(self, message: str, level: str = "info", category: str = "RUNTIME",
            extra_info: Optional[Dict[str, Any]] = None):
        """向后兼容的统一日志方法 - 同时记录到UI和调试日志"""
        # 记录到调试日志（详细信息）
        self.debug_log(message, level, category, extra_info)

        # 如果是用户关心的信息，也记录到UI日志（简化版本）
        if level in ["success", "error"] or category in ["INSTALL", "PROCESSING"]:
            # 简化消息用于UI显示
            ui_message = self._simplify_message_for_ui(message, level, category)
            self.ui_log(ui_message)

    def _simplify_message_for_ui(self, message: str, level: str, category: str) -> str:
        """将详细日志消息简化为用户友好的UI消息"""
        # 根据级别添加表情符号
        emoji_map = {
            "success": "✅",
            "error": "❌",
            "warning": "⚠️",
            "info": "ℹ️"
        }

        emoji = emoji_map.get(level, "")

        # 简化消息内容
        if "API" in message and "请求" in message:
            return f"{emoji} 正在发送API请求..."
        elif "API" in message and "响应" in message:
            return f"{emoji} 收到API响应"
        elif "处理完成" in message:
            return f"{emoji} {message}"
        elif "安装" in message:
            return f"{emoji} {message}"
        else:
            return f"{emoji} {message}".strip()

    def info(self, message: str, category: str = "RUNTIME", **kwargs):
        """记录信息日志"""
        self.log(message, "info", category, kwargs)

    def success(self, message: str, category: str = "RUNTIME", **kwargs):
        """记录成功日志"""
        self.log(message, "success", category, kwargs)

    def warning(self, message: str, category: str = "RUNTIME", **kwargs):
        """记录警告日志"""
        self.log(message, "warning", category, kwargs)

    def error(self, message: str, category: str = "ERROR", **kwargs):
        """记录错误日志"""
        self.log(message, "error", category, kwargs)

    def debug(self, message: str, category: str = "DEBUG", **kwargs):
        """记录调试日志"""
        self.log(message, "debug", category, kwargs)



    def exception(self, message: str, category: str = "ERROR", **kwargs):
        """记录异常日志（包含堆栈信息）"""
        exc_info = traceback.format_exc()
        full_message = f"{message}\n堆栈信息:\n{exc_info}"
        self.log(full_message, "error", category, kwargs)

    # === 安装相关日志 ===
    def install_start(self, version: str = "dev"):
        """记录安装开始"""
        self.info(f"开始安装AI改写卡片插件（{version}版）", "INSTALL", version=version)

    def install_step(self, step: str, details: str = ""):
        """记录安装步骤"""
        message = f"安装步骤: {step}"
        if details:
            message += f" - {details}"
        self.info(message, "INSTALL")

    def install_file_copy(self, file_path: str, success: bool = True):
        """记录文件复制"""
        if success:
            self.info(f"已复制文件: {file_path}", "INSTALL", file_path=file_path)
        else:
            self.error(f"复制文件失败: {file_path}", "INSTALL", file_path=file_path)

    def install_complete(self, target_path: str):
        """记录安装完成"""
        self.success(f"插件安装完成: {target_path}", "INSTALL", target_path=target_path)

    def install_error(self, error_msg: str, step: str = ""):
        """记录安装错误"""
        message = f"安装失败: {error_msg}"
        if step:
            message = f"安装失败 [{step}]: {error_msg}"
        self.error(message, "INSTALL")



    # === 插件运行时日志 ===
    def plugin_startup(self, plugin_version: str = None):
        """记录插件启动"""
        self.info(f"插件启动", "RUNTIME", version=plugin_version)

    def ui_action(self, action: str, details: str = "", user_input: Any = None):
        """记录用户界面操作"""
        message = f"用户操作: {action}"
        if details:
            message += f" - {details}"
        extra_info = {"action": action}
        if user_input is not None:
            extra_info["user_input"] = str(user_input)[:100]  # 限制长度
        self.info(message, "UI", **extra_info)

    def dialog_open(self, dialog_name: str):
        """记录对话框打开"""
        self.info(f"打开对话框: {dialog_name}", "UI", dialog=dialog_name)

    def dialog_close(self, dialog_name: str, result: str = ""):
        """记录对话框关闭"""
        message = f"关闭对话框: {dialog_name}"
        if result:
            message += f" - {result}"
        self.info(message, "UI", dialog=dialog_name, result=result)


    # === 卡片处理相关日志 ===
    def processing_start(self, total_cards: int, source_deck: str = "", target_deck: str = ""):
        """记录处理开始"""
        self.info(f"开始处理 {total_cards} 张卡片", "PROCESSING",
                 total_cards=total_cards, source_deck=source_deck, target_deck=target_deck)

    def processing_progress(self, current: int, total: int, card_id: int = None):
        """记录处理进度"""
        progress_msg = f"处理进度: {current}/{total}"
        if card_id:
            progress_msg += f" (卡片ID: {card_id})"
        self.info(progress_msg, "PROCESSING", current=current, total=total, card_id=card_id)

    def processing_complete(self, processed: int, skipped: int, errors: int):
        """记录处理完成"""
        self.success(f"处理完成 - 已处理: {processed}, 跳过: {skipped}, 错误: {errors}",
                    "PROCESSING", processed=processed, skipped=skipped, errors=errors)

    def card_processed(self, card_id: int, model: str, processing_time: float = None):
        """记录单张卡片处理完成"""
        extra_info = {"card_id": card_id, "model": model}
        if processing_time:
            extra_info["processing_time"] = f"{processing_time:.2f}s"
        self.info(f"卡片 {card_id} 处理完成 (使用模型: {model})", "PROCESSING", **extra_info)

    def card_skipped(self, card_id: int, reason: str):
        """记录单张卡片跳过"""
        self.info(f"卡片 {card_id} 跳过 - {reason}", "PROCESSING",
                 card_id=card_id, skip_reason=reason)

    def card_error(self, card_id: int, error: str):
        """记录单张卡片处理错误"""
        self.error(f"卡片 {card_id} 处理失败 - {error}", "PROCESSING",
                  card_id=card_id, error_detail=error)

    # === 配置相关日志 ===
    def config_updated(self, changes: dict):
        """记录配置更新"""
        change_list = [f"{k}: {v}" for k, v in changes.items()]
        self.info(f"配置已更新 - {', '.join(change_list)}", "CONFIG", changes=changes)

    def config_loaded(self, config: dict):
        """记录配置加载"""
        self.info("配置已加载", "CONFIG", config_keys=list(config.keys()))

    # === 工具方法 ===
    def get_log_file_paths(self) -> Dict[str, str]:
        """获取所有日志文件路径"""
        return self.log_files.copy()

    def get_log_content(self, log_type: str = "debug", lines: int = 100) -> str:
        """获取指定类型日志文件的最新内容"""
        if log_type not in self.log_files:
            return f"未知的日志类型: {log_type}"

        log_file = self.log_files[log_type]
        if not os.path.exists(log_file):
            return f"日志文件不存在: {log_file}"

        try:
            with open(log_file, 'r', encoding='utf-8') as f:
                all_lines = f.readlines()
                return ''.join(all_lines[-lines:])
        except Exception as e:
            return f"读取日志文件失败: {e}"

    def cleanup_log_files(self, log_types: Optional[list] = None):
        """手动清理指定类型的日志文件（如果超过限制）"""
        if log_types is None:
            log_types = ["ui", "debug", "api_requests", "api_responses"]

        results = {}

        for log_type in log_types:
            if log_type not in self.log_files:
                results[log_type] = {'cleaned': False, 'reason': f'未知的日志类型: {log_type}'}
                continue

            try:
                if self._should_cleanup_file(log_type):
                    log_file = self.log_files[log_type]
                    old_size = self._get_file_size_mb(log_file)
                    old_lines = self._get_file_line_count(log_file)

                    if self._cleanup_log_file(log_type):
                        new_size = self._get_file_size_mb(log_file)
                        new_lines = self._get_file_line_count(log_file)

                        results[log_type] = {
                            'cleaned': True,
                            'old_size': old_size,
                            'new_size': new_size,
                            'old_lines': old_lines,
                            'new_lines': new_lines
                        }
                    else:
                        results[log_type] = {'cleaned': False, 'reason': '清理操作失败'}
                else:
                    results[log_type] = {'cleaned': False, 'reason': '文件未超过限制'}

            except Exception as e:
                self.debug_log(f"手动清理{log_type}日志失败: {e}", "error", "SYSTEM")
                results[log_type] = {'cleaned': False, 'reason': str(e)}

        return results

    def get_log_status(self) -> Dict[str, Any]:
        """获取所有日志文件的状态信息"""
        status = {}

        for log_type, log_file in self.log_files.items():
            if os.path.exists(log_file):
                status[log_type] = {
                    'path': log_file,
                    'size_mb': self._get_file_size_mb(log_file),
                    'lines': self._get_file_line_count(log_file),
                    'needs_cleanup': self._should_cleanup_file(log_type),
                    'max_size_mb': self.MAX_FILE_SIZE_MB,
                    'max_lines': self.MAX_FILE_LINES
                }
            else:
                status[log_type] = {
                    'path': log_file,
                    'size_mb': 0,
                    'lines': 0,
                    'needs_cleanup': False,
                    'max_size_mb': self.MAX_FILE_SIZE_MB,
                    'max_lines': self.MAX_FILE_LINES
                }

        return status

    def get_log_file_paths(self) -> Dict[str, str]:
        """获取所有日志文件的路径"""
        return self.log_files.copy()


# 全局日志实例
_logger_instance = None


def get_logger(log_callback: Optional[Callable] = None) -> ComprehensiveLogger:
    """获取日志记录器实例"""
    global _logger_instance
    if _logger_instance is None or log_callback:
        _logger_instance = ComprehensiveLogger(log_callback)
    return _logger_instance


# 向后兼容的别名
PluginLogger = ComprehensiveLogger
