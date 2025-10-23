"""
API配置对话框
支持OpenAI、Gemini、Claude三个AI提供商的API Key配置和实时验证
"""

from aqt.qt import (
    QDialog, QVBoxLayout, QHBoxLayout, QGridLayout,
    QPushButton, QLineEdit, QLabel, QGroupBox,
    QDialogButtonBox, QProgressBar, QFrame, QTimer,
    Qt, QFont, QIcon, QPixmap, QSize, pyqtSignal
)
from aqt import mw
from aqt.utils import showInfo, tooltip
import threading
from datetime import datetime
from ..utils import secure_storage
from ..utils.logger import get_logger
from ..core.api_service import get_api_service


class APIConfigDialog(QDialog):
    """API配置对话框"""

    # 信号：API配置更新完成
    api_config_updated = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)

        # 安全地获取配置
        config_result = mw.addonManager.getConfig(__name__.split('.')[0])
        if isinstance(config_result, dict):
            self.config = config_result
        else:
            self.config = {}

        self.api_keys = {}
        self.validation_status = {}
        self.logger = get_logger()

        # 自动验证相关
        self.validation_timers = {}
        self.validation_threads = {}

        # API服务
        self.api_service = get_api_service()

        self.setup_ui()
        self.load_api_keys()
        
    def setup_ui(self):
        """设置用户界面"""
        self.setWindowTitle("API Key配置")
        self.setModal(True)
        self.resize(500, 400)
        
        # 主布局
        main_layout = QVBoxLayout(self)
        main_layout.setSpacing(15)
        main_layout.setContentsMargins(20, 20, 20, 20)
        
        # 标题
        title_label = QLabel("AI服务API密钥配置")
        title_font = QFont()
        title_font.setPointSize(14)
        title_font.setBold(True)
        title_label.setFont(title_font)
        title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        main_layout.addWidget(title_label)
        
        # API配置区域
        self.create_api_sections(main_layout)
        
        # 按钮区域
        button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        main_layout.addWidget(button_box)
        
    def create_api_sections(self, main_layout):
        """创建API配置区域"""
        # API提供商配置
        providers = [
            ("OpenAI", "openai", "sk-..."),
            ("Gemini", "google", "AIza..."),
            ("Claude", "anthropic", "sk-ant-...")
        ]
        
        self.api_inputs = {}
        self.status_labels = {}
        
        for display_name, provider_key, placeholder in providers:
            group = QGroupBox(f"{display_name} API Key")
            layout = QVBoxLayout(group)
            
            # API Key输入区域
            input_layout = QHBoxLayout()
            
            # 输入框
            api_input = QLineEdit()
            api_input.setPlaceholderText(placeholder)
            api_input.setEchoMode(QLineEdit.EchoMode.Password)
            api_input.textChanged.connect(lambda text, p=provider_key: self.on_api_key_changed(p, text))
            self.api_inputs[provider_key] = api_input
            input_layout.addWidget(api_input)
            
            # 显示/隐藏按钮
            show_btn = QPushButton("显示")
            show_btn.setMaximumWidth(50)
            show_btn.setCheckable(True)
            show_btn.setToolTip("点击显示/隐藏API密钥")
            show_btn.toggled.connect(lambda checked, inp=api_input, btn=show_btn: self.toggle_password_visibility(checked, inp, btn))
            input_layout.addWidget(show_btn)
            
            layout.addLayout(input_layout)
            
            # 验证状态标签
            status_label = QLabel("待验证")
            status_label.setStyleSheet("QLabel { color: #666; padding: 5px; }")
            self.status_labels[provider_key] = status_label
            layout.addWidget(status_label)
            
            main_layout.addWidget(group)

    def toggle_password_visibility(self, checked: bool, input_field: QLineEdit, button: QPushButton):
        """切换密码可见性"""
        if checked:
            input_field.setEchoMode(QLineEdit.EchoMode.Normal)
            button.setText("隐藏")
        else:
            input_field.setEchoMode(QLineEdit.EchoMode.Password)
            button.setText("显示")

    def on_api_key_changed(self, provider: str, api_key: str):
        """API Key输入变化时的处理"""
        self.api_keys[provider] = api_key.strip()
        
        # 取消之前的验证定时器
        if provider in self.validation_timers:
            self.validation_timers[provider].stop()
            
        # 如果API Key为空，重置状态
        if not api_key.strip():
            self.update_validation_status(provider, "待验证", "#666")
            return
            
        # 设置新的验证定时器（延迟1秒验证，避免频繁请求）
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: self.validate_api_key_async(provider, api_key.strip()))
        timer.start(1000)  # 1秒延迟
        self.validation_timers[provider] = timer
        
        # 立即显示验证中状态
        self.update_validation_status(provider, "验证中...", "#ffc107")
        
    def validate_api_key_async(self, provider: str, api_key: str):
        """异步验证API Key"""
        if provider in self.validation_threads and self.validation_threads[provider].is_alive():
            return
        provider_name = self._get_provider_display_name(provider)
        self.logger.debug_log(
            f"[API验证] 用户触发 {provider_name} API Key 验证",
            level="info",
            category="API_VALIDATION",
            extra_info={"provider": provider}
        )
            
        def validate():
            start_time = datetime.now()
            error_msg = None
            try:
                self.logger.debug_log(
                    f"[API验证] 开始验证 {provider_name} API Key",
                    level="info",
                    category="API_VALIDATION",
                    extra_info={"provider": provider}
                )

                is_valid, error_msg = self.api_service.validate_api_key(provider, api_key)

                response_time = (datetime.now() - start_time).total_seconds()
                if is_valid:
                    self.logger.debug_log(
                        f"[API验证] {provider_name} API Key 验证成功",
                        level="info",
                        category="API_VALIDATION",
                        extra_info={"provider": provider, "elapsed": f"{response_time:.2f}s"}
                    )
                else:
                    reason = error_msg or "未知原因"
                    self.logger.debug_log(
                        f"[API验证] {provider_name} API Key 验证失败",
                        level="error",
                        category="API_VALIDATION",
                        extra_info={
                            "provider": provider,
                            "elapsed": f"{response_time:.2f}s",
                            "reason": reason
                        }
                    )
                    self.logger.ui_log(f"❌ {provider_name} API Key 验证失败")

            except Exception as e:
                is_valid = False
                error_msg = str(e)
                self.logger.debug_log(
                    f"[API验证] {provider_name} API Key 验证异常",
                    level="error",
                    category="API_VALIDATION",
                    extra_info={"provider": provider, "reason": error_msg}
                )
                self.logger.ui_log(f"❌ {provider_name} API Key 验证失败")

            # 更新UI状态（在主线程中执行）
            if is_valid:
                self.update_validation_status(provider, "已验证", "#28a745")
            else:
                reason = error_msg or "未知原因"
                self.update_validation_status(provider, f"验证失败: {reason}", "#dc3545")

            # 验证完成后发送信号通知主界面更新
            self.api_config_updated.emit()
                
        thread = threading.Thread(target=validate, daemon=True)
        thread.start()
        self.validation_threads[provider] = thread
        
    def _get_provider_display_name(self, provider: str) -> str:
        """获取提供商用于展示的名称"""
        mapping = {
            "openai": "OpenAI",
            "google": "Gemini",
            "anthropic": "Claude"
        }
        return mapping.get(provider, provider.capitalize())

    def accept(self):
        """确认保存"""
        saved_count = 0

        for provider in self.api_keys:
            api_key = self.api_inputs[provider].text().strip()
            if api_key:
                try:
                    secure_storage.set_password("anki_ai_plugin", provider, api_key)
                    saved_count += 1
                except Exception as e:
                    showInfo(f"保存{provider} API Key失败: {e}")
                    return

        if saved_count > 0:
            tooltip(f"已保存 {saved_count} 个API Key")
            # 刷新API服务的客户端
            self.api_service.refresh_clients()
            # 发送信号通知主界面更新状态
            self.api_config_updated.emit()

        super().accept()
            
    def update_validation_status(self, provider: str, status: str, color: str):
        """更新验证状态显示"""
        if provider in self.status_labels:
            label = self.status_labels[provider]
            label.setText(status)
            label.setStyleSheet(f"QLabel {{ color: {color}; padding: 5px; }}")
            
        self.validation_status[provider] = {
            'status': status,
            'color': color,
            'timestamp': datetime.now()
        }
        
    def load_api_keys(self):
        """加载已保存的API Keys并显示缓存的验证状态"""
        for provider in ["openai", "google", "anthropic"]:
            try:
                api_key = secure_storage.get_password("anki_ai_plugin", provider)
                if api_key:
                    self.api_inputs[provider].setText(api_key)
                    self.api_keys[provider] = api_key

                    # 显示缓存的验证状态
                    if self.api_service:
                        cached_status = self.api_service.get_cached_validation_status(provider)
                        if cached_status.get("timestamp"):
                            # 有缓存状态
                            if cached_status.get("valid", False):
                                status_text = f"已验证 (缓存)"
                                color = "#28a745"
                            else:
                                error = cached_status.get("error", "验证失败")
                                status_text = f"验证失败: {error} (缓存)"
                                color = "#dc3545"

                            # 添加时间信息
                            timestamp = cached_status.get("timestamp")
                            if timestamp:
                                time_str = timestamp.strftime("%H:%M:%S")
                                status_text += f" [{time_str}]"

                            self.update_validation_status(provider, status_text, color)
                        else:
                            # 没有缓存，显示待验证
                            self.update_validation_status(provider, "待验证", "#666")
                else:
                    # 没有API密钥
                    self.update_validation_status(provider, "未配置", "#999")

            except Exception as e:
                self.logger.error(f"加载{provider} API Key失败: {e}")
                self.update_validation_status(provider, f"加载失败: {str(e)}", "#dc3545")
