"""
Anki AI改写卡片插件 - 主界面对话框
采用现代化设计，与Anki 2.1.50+原生界面保持一致
"""

from aqt.qt import (
    QDialog, QVBoxLayout, QHBoxLayout, QGridLayout,
    QPushButton, QComboBox, QTextEdit, QLabel, QCheckBox,
    QSplitter, QGroupBox, QProgressBar, QStatusBar,
    Qt, QSize, QFont, QTextOption, QSizePolicy,
    QFileDialog
)
from aqt import mw
from aqt.utils import showInfo, tooltip, askUser, showWarning
from .api_config_dialog import APIConfigDialog
from ..utils.logger import get_logger
from ..utils import secure_storage
from ..core.api_service import get_api_service
from ..core.duplicate_detection import (
    ProcessingConfig,
    process_with_intelligent_deduplication,
    SimpleRelationshipManager
)
import json
import weakref
import threading


class _ProcessingState:
    """全局处理状态，支持窗口重开时恢复进度"""

    def __init__(self):
        self.running = False
        self.thread = None
        self.note_ids = []
        self.config = None
        self.current = 0
        self.total = 0
        self.message = ""
        self.listeners: set[weakref.ReferenceType] = set()
        self.cancel_event = None
        self.stopping = False

    def add_listener(self, dialog: 'MainDialog'):
        dead = []
        for ref in self.listeners:
            obj = ref()
            if obj is dialog:
                return
            if obj is None:
                dead.append(ref)
        for ref in dead:
            self.listeners.discard(ref)
        self.listeners.add(weakref.ref(dialog))

    def remove_listener(self, dialog: 'MainDialog'):
        dead = []
        for ref in self.listeners:
            if ref() is dialog:
                dead.append(ref)
            elif ref() is None:
                dead.append(ref)
        for ref in dead:
            self.listeners.discard(ref)

    def dispatch_progress(self, current: int, total: int, message: str):
        from aqt.qt import QTimer
        from functools import partial

        self.current = current
        self.total = total
        self.message = message

        if self.cancel_event and hasattr(self.cancel_event, "is_set") and self.cancel_event.is_set():
            return

        # 无论是否存在UI监听者，都在主界面显示实时提示
        def show_tooltip():
            from aqt.utils import tooltip
            text = (message or "处理中...").strip()
            progress_text = ""
            if total > 0 and '/' not in text:
                progress_text = f" {max(min(current, total), 0)}/{total}"
            tooltip(f"{text}{progress_text}".strip(), 2000)

        if hasattr(mw, "taskman") and mw.taskman:
            try:
                mw.taskman.run_on_main(show_tooltip)
            except Exception:
                QTimer.singleShot(0, show_tooltip)
        else:
            QTimer.singleShot(0, show_tooltip)

        dead = []
        for ref in self.listeners:
            dialog = ref()
            if dialog is None:
                dead.append(ref)
            else:
                QTimer.singleShot(0, partial(dialog._on_processing_state_progress, current, total, message))
        for ref in dead:
            self.listeners.discard(ref)

    def broadcast_completion(self):
        from aqt.qt import QTimer
        dead = []
        for ref in self.listeners:
            dialog = ref()
            if dialog is None:
                dead.append(ref)
            else:
                QTimer.singleShot(0, dialog._on_processing_state_complete)
        for ref in dead:
            self.listeners.discard(ref)
        self.cancel_event = None



class JobController:
    """
    全局单例任务控制器：集中管理唯一的worker线程与取消事件，并通过互斥锁避免并发启动。
    """
    def __init__(self):
        self._lock = threading.Lock()
        self.cancel_event: threading.Event | None = None
        self.worker: threading.Thread | None = None
        self.stopping: bool = False
        self._owned: bool = False
        try:
            self.logger = get_logger()
        except Exception:
            self.logger = None

    def try_start(self) -> threading.Event | None:
        """
        尝试获取全局锁并创建cancel_event。
        返回：Event（成功）/ None（已有任务进行中）
        """
        acquired = self._lock.acquire(blocking=False)
        if not acquired:
            return None
        self.cancel_event = threading.Event()
        self.worker = None
        self.stopping = False
        self._owned = True
        if self.logger:
            self.logger.info("🔒 JobController: 获取全局任务锁，开始新任务")
        return self.cancel_event

    def attach_worker(self, thread: threading.Thread):
        self.worker = thread

    def request_stop(self):
        self.stopping = True
        if self.cancel_event:
            try:
                self.cancel_event.set()
            except Exception:
                pass
        if self.logger:
            self.logger.info("⏹️ JobController: 收到停止请求，已设置取消事件")

    def finalize(self):
        """任务彻底结束后释放锁并清理状态（幂等）。"""
        if self._owned:
            try:
                self._lock.release()
                if self.logger:
                    self.logger.info("🔓 JobController: 释放全局任务锁")
            except Exception:
                pass
        self.cancel_event = None
        self.worker = None
        self.stopping = False
        self._owned = False


job_controller = JobController()

processing_state = _ProcessingState()


class MainDialog(QDialog):
    """主界面对话框"""

    def __init__(self, parent=None):
        super().__init__(parent)

        # 先初始化logger（不传递回调，避免循环引用）
        self.logger = get_logger()

        # 安全地获取配置，如果为None则使用默认配置
        config_result = mw.addonManager.getConfig(__name__.split('.')[0])

        # 确保配置是字典类型
        if isinstance(config_result, dict):
            self.config = config_result
        else:
            self.logger.error(f"配置加载失败，类型: {type(config_result)}, 值: {config_result}")
            self.config = {}

        # 确保必要的配置项存在
        self._ensure_default_config()

        # 初始化API服务
        try:
            self.api_service = get_api_service()
            # 添加验证完成回调
            if self.api_service:
                self.api_service.add_validation_callback(self.on_api_validation_complete)
        except Exception as e:
            self.logger.error(f"初始化API服务失败: {e}")
            self.api_service = None

        # 初始化重复检查器（临时实现）
        self.duplicate_checker = None

        # 线程控制标志
        self.processing_cancelled = False
        self.processing_thread = None

        self.setup_ui()
        self.load_settings()

        processing_state.add_listener(self)
        self._sync_processing_state()

    def _ensure_default_config(self):
        """确保默认配置项存在"""
        # UI设置默认值
        if 'ui_settings' not in self.config:
            self.config['ui_settings'] = {}

        ui_settings = self.config['ui_settings']
        ui_settings.setdefault('window_width', 800)
        ui_settings.setdefault('window_height', 600)
        ui_settings.setdefault('log_panel_height', 200)

        # 用户偏好设置默认值
        if 'user_preferences' not in self.config:
            self.config['user_preferences'] = {}

        user_prefs = self.config['user_preferences']
        user_prefs.setdefault('last_selected_model', '')
        user_prefs.setdefault('last_source_deck', '')
        user_prefs.setdefault('last_target_deck', '')
        user_prefs.setdefault('last_note_type', '')
        user_prefs.setdefault('enable_lazy_cleanup', True)


        # 其他默认配置
        self.config.setdefault('system_prompt', '这是一个UI测试框架的默认提示词。')
        self.config.setdefault('default_model', '测试模型')
        self.config.setdefault('auto_save_logs', True)

    def setup_ui(self):
        """设置用户界面"""
        # 在Anki中显示的窗口标题
        self.setWindowTitle("AI改写插件")
        self.setModal(True)

        # 设置窗口大小
        width = self.config.get('ui_settings', {}).get('window_width', 800)
        height = self.config.get('ui_settings', {}).get('window_height', 600)
        self.resize(width, height)

        # 主布局
        main_layout = QVBoxLayout(self)
        main_layout.setSpacing(10)
        main_layout.setContentsMargins(15, 15, 15, 15)

        # 创建顶部区域
        top_widget = self.create_top_section()
        main_layout.addWidget(top_widget)

        # 创建中部区域
        middle_widget = self.create_middle_section()
        main_layout.addWidget(middle_widget)

        # 创建分割器用于底部日志区域
        splitter = QSplitter(Qt.Orientation.Vertical)

        # 创建处理控制区域
        control_widget = self.create_control_section()
        splitter.addWidget(control_widget)

        # 创建底部日志区域
        bottom_widget = self.create_bottom_section()
        splitter.addWidget(bottom_widget)

        # 设置分割器比例
        splitter.setSizes([100, self.config.get('ui_settings', {}).get('log_panel_height', 200)])
        main_layout.addWidget(splitter)

        # 状态栏
        self.status_bar = QStatusBar()
        self.status_bar.showMessage("就绪")
        main_layout.addWidget(self.status_bar)

    def create_top_section(self):
        """创建顶部区域：API配置和模型选择"""
        group = QGroupBox("AI配置")
        layout = QHBoxLayout(group)

        # API Key配置按钮（左上角位置）
        self.api_config_btn = QPushButton("API Key配置")
        self.api_config_btn.setToolTip("配置OpenAI、Gemini、Claude的API密钥")
        self.api_config_btn.clicked.connect(self.show_api_config)
        self.api_config_btn.setMinimumWidth(120)
        layout.addWidget(self.api_config_btn)

        # API状态指示器
        self.api_status_label = QLabel("待验证")
        self.api_status_label.setStyleSheet("QLabel { color: #666; }")
        layout.addWidget(self.api_status_label)

        # 清除查重缓存按钮
        self.clear_cache_btn = QPushButton("清除查重缓存")
        self.clear_cache_btn.setToolTip("清除所有智能查重缓存数据，清除后所有笔记将被视为首次处理")
        self.clear_cache_btn.clicked.connect(self.clear_duplicate_cache)
        self.clear_cache_btn.setMinimumWidth(120)
        self.clear_cache_btn.setStyleSheet("""
            QPushButton {
                background-color: #ffc107;
                color: #212529;
                font-weight: bold;
                padding: 6px 12px;
                border: none;
                border-radius: 4px;
            }
            QPushButton:hover {
                background-color: #e0a800;
            }
            QPushButton:disabled {
                background-color: #6c757d;
                color: #fff;
            }
        """)
        layout.addWidget(self.clear_cache_btn)
        # 批量清理无效关系按钮（与清除缓存按钮样式一致）
        self.bulk_cleanup_btn = QPushButton("批量清理无效关系")
        self.bulk_cleanup_btn.setToolTip("扫描缓存并清理指向已删除笔记的无效关系（安全，不影响有效记录）")
        self.bulk_cleanup_btn.clicked.connect(self.run_bulk_cleanup)
        self.bulk_cleanup_btn.setMinimumWidth(120)
        self.bulk_cleanup_btn.setStyleSheet("""
            QPushButton {
                background-color: #ffc107;
                color: #212529;
                font-weight: bold;
                padding: 6px 12px;
                border: none;
                border-radius: 4px;
            }
            QPushButton:hover {
                background-color: #e0a800;
            }
            QPushButton:disabled {
                background-color: #6c757d;
                color: #fff;
            }
        """)
        layout.addWidget(self.bulk_cleanup_btn)


        layout.addStretch()

        # AI模型选择下拉菜单（API Key按钮右侧）
        model_label = QLabel("AI模型:")
        layout.addWidget(model_label)

        self.model_combo = QComboBox()
        self.model_combo.setMinimumWidth(200)
        self.model_combo.setToolTip("选择用于处理卡片的AI模型")
        layout.addWidget(self.model_combo)

        return group

    def create_middle_section(self):
        """创建中部区域：卡组选择和System Prompt"""
        group = QGroupBox("处理设置")
        layout = QVBoxLayout(group)

        # 卡组选择区域
        deck_layout = QGridLayout()

        # 源卡组选择
        deck_layout.addWidget(QLabel("源卡组:"), 0, 0)
        self.source_deck_combo = QComboBox()
        self.source_deck_combo.setToolTip("选择要处理的源卡组")
        self.source_deck_combo.currentTextChanged.connect(self.on_source_deck_changed)
        deck_layout.addWidget(self.source_deck_combo, 0, 1)

        # 目标卡组选择
        deck_layout.addWidget(QLabel("目标卡组:"), 0, 2)
        self.target_deck_combo = QComboBox()
        self.target_deck_combo.setToolTip("选择处理后卡片的目标卡组")
        self.target_deck_combo.currentTextChanged.connect(self.on_target_deck_changed)
        deck_layout.addWidget(self.target_deck_combo, 0, 3)

        # 目标笔记模板选择（新增）
        deck_layout.addWidget(QLabel("目标模板:"), 1, 0)
        self.target_note_type_combo = QComboBox()
        self.target_note_type_combo.setToolTip("选择目标笔记模板（Note Type）")
        self.target_note_type_combo.currentTextChanged.connect(self.on_note_type_changed)
        deck_layout.addWidget(self.target_note_type_combo, 1, 1, 1, 3)  # 跨3列显示

        layout.addLayout(deck_layout)

        # System Prompt区域
        prompt_label = QLabel("System Prompt:")
        layout.addWidget(prompt_label)

        self.system_prompt_edit = QTextEdit()
        self.system_prompt_edit.setMinimumHeight(150)
        self.system_prompt_edit.setToolTip("定义AI处理卡片时的行为和输出格式")

        # 设置字体和样式
        font = QFont("Consolas, Monaco, monospace")
        font.setPointSize(10)
        self.system_prompt_edit.setFont(font)

        # 设置文本换行
        self.system_prompt_edit.setWordWrapMode(QTextOption.WrapMode.WordWrap)

        layout.addWidget(self.system_prompt_edit)

        return group

    def create_control_section(self):
        """创建处理控制区域"""
        group = QGroupBox("处理控制")
        layout = QVBoxLayout(group)

        # 处理统计显示
        stats_layout = QHBoxLayout()
        stats_layout.addStretch()

        self.stats_label = QLabel("准备就绪")
        self.stats_label.setStyleSheet("QLabel { color: #666; }")
        stats_layout.addWidget(self.stats_label)

        layout.addLayout(stats_layout)

        # 按钮区域
        button_layout = QHBoxLayout()

        # （已移除）预览按钮

        # 开始处理按钮
        self.start_btn = QPushButton("开始处理")
        self.start_btn.setToolTip("开始AI处理选中的卡片")
        self.start_btn.clicked.connect(self.start_processing)
        self.start_btn.setStyleSheet("""
            QPushButton {
                background-color: #007bff;
                color: white;
                font-weight: bold;
                padding: 8px 16px;
                border: none;
                border-radius: 4px;
            }
            QPushButton:hover {
                background-color: #0056b3;
            }
            QPushButton:disabled {
                background-color: #6c757d;
            }
        """)
        button_layout.addWidget(self.start_btn)

        # 停止按钮
        self.stop_btn = QPushButton("停止处理")
        self.stop_btn.setToolTip("停止当前的处理任务")
        self.stop_btn.clicked.connect(self.stop_processing)
        self.stop_btn.setEnabled(False)
        self.stop_btn.setStyleSheet("""
            QPushButton {
                background-color: #dc3545;
                color: white;
                font-weight: bold;
                padding: 8px 16px;
                border: none;
                border-radius: 4px;
            }
            QPushButton:hover {
                background-color: #c82333;
            }
            QPushButton:disabled {
                background-color: #6c757d;
            }
        """)
        button_layout.addWidget(self.stop_btn)

        # 从备份覆盖缓存按钮（位于底部，样式与其他按钮一致）
        self.restore_cache_btn = QPushButton("从备份覆盖缓存")
        self.restore_cache_btn.setToolTip("选择一个备份文件，覆盖插件缓存（仅覆盖关系缓存，不含敏感数据）")
        self.restore_cache_btn.clicked.connect(self.restore_cache_from_backup)
        self.restore_cache_btn.setStyleSheet("""
            QPushButton {
                background-color: #6f42c1;
                color: white;
                font-weight: bold;
                padding: 8px 16px;
                border: none;
                border-radius: 4px;
            }
            QPushButton:hover {
                background-color: #59359a;
            }
            QPushButton:disabled {
                background-color: #6c757d;
            }
        """)
        button_layout.addWidget(self.restore_cache_btn)

        layout.addLayout(button_layout)

        return group

    def create_bottom_section(self):
        """创建底部区域：进度显示"""
        group = QGroupBox("处理进度")
        layout = QVBoxLayout(group)

        # 进度条
        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        layout.addWidget(self.progress_bar)

        # 懒清理开关（进度条正下方）
        self.lazy_cleanup_checkbox = QCheckBox("启用懒清理（自动清理已删除笔记的关系）")
        self.lazy_cleanup_checkbox.setToolTip("启用后，在检测查重时会自动清理指向已删除笔记的无效关系")
        self.lazy_cleanup_checkbox.setChecked(bool(self.config.get('user_preferences', {}).get('enable_lazy_cleanup', True)))
        self.lazy_cleanup_checkbox.toggled.connect(self.on_lazy_cleanup_toggled)
        layout.addWidget(self.lazy_cleanup_checkbox)


        return group

    def log_message(self, message, level="info"):
        """空操作 - UI不再显示日志，但保持方法存在避免错误"""
        pass



    def _get_cache_file_path(self):
        """获取关系缓存文件路径（不包含敏感数据）"""
        try:
            import os
            from pathlib import Path
            addon_dir = Path(os.path.dirname(os.path.dirname(__file__)))
            storage_dir = addon_dir / "user_files" / "duplicate_detection"
            storage_dir.mkdir(parents=True, exist_ok=True)
            return storage_dir / "processing_history.json"
        except Exception:
            return None

    def restore_cache_from_backup(self):
        """从用户选择的备份文件覆盖关系缓存（实时生效）"""
        # 禁止在处理过程中执行覆盖，避免竞争与不一致
        if getattr(processing_state, 'running', False) or getattr(processing_state, 'stopping', False):
            showInfo("请先停止当前处理，再执行覆盖缓存")
            return

        cache_file = self._get_cache_file_path()
        if not cache_file:
            showInfo("无法定位缓存文件路径")
            return

        # 选择备份文件（默认定位到用户主目录）
        from pathlib import Path
        home_dir = str(Path.home())
        selected_file, _ = QFileDialog.getOpenFileName(self, "选择备份文件以覆盖缓存", home_dir, "JSON 文件 (*.json);;所有文件 (*)")
        if not selected_file:
            return

        # 读取并校验基本结构
        try:
            import json
            with open(selected_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if not isinstance(data, dict):
                showInfo("备份文件格式不正确：需要为JSON对象")
                return
            # 进行轻量结构校验（键名/relationships基本存在性）
            def _looks_like_cache(obj: dict) -> bool:
                if not obj:
                    return True
                sample_key, sample_val = next(iter(obj.items()))
                if not isinstance(sample_key, str) or not isinstance(sample_val, dict):
                    return False
                rels = sample_val.get("relationships")
                return isinstance(rels, list) or rels is None

            if not _looks_like_cache(data):
                showInfo("备份文件结构与缓存不匹配")
                return

            # 原子写入覆盖缓存
            tmp_path = str(cache_file) + ".tmp"
            with open(tmp_path, 'w', encoding='utf-8') as tf:
                json.dump(data, tf, ensure_ascii=False, indent=2)
            import os
            if os.path.exists(cache_file):
                try:
                    os.remove(cache_file)
                except Exception:
                    pass
            os.replace(tmp_path, cache_file)

            # 同步更新用户主目录的单一备份文件，保证“从备份覆盖缓存”后备份也随之更新
            try:
                from pathlib import Path as _Path
                backup_path = _Path.home() / "anki_ai_optimizer_cache_backup.json"
                with open(backup_path, 'w', encoding='utf-8') as bf:
                    json.dump(data, bf, ensure_ascii=False, indent=2)
                try:
                    self.logger.debug_log(f"💾 已同步更新主目录备份: {backup_path}")
                except Exception:
                    pass
            except Exception as be:
                try:
                    self.logger.warning(f"⚠️ 同步更新主目录备份失败: {be}")
                except Exception:
                    pass

            # 提示成功并记录日志
            from aqt.utils import tooltip
            tooltip("缓存已从备份覆盖", 3000)
            try:
                self.logger.ui_log("💾 缓存已从备份文件覆盖（仅关系缓存，不含敏感数据）")
            except Exception:
                pass

        except Exception as e:
            showInfo(f"覆盖缓存失败: {e}")
            try:
                self.logger.error(f"覆盖缓存失败: {e}")
            except Exception:
                pass

    def load_settings(self):
        """加载设置（带初始化保护，避免启动阶段的误触发保存）"""
        # 启动阶段禁用自动保存，避免列表更新触发的事件误写配置
        self._preferences_save_enabled = False

        # 更新API状态
        self.update_api_status()

        # 加载AI模型列表
        self.update_model_list()

        # 加载卡组列表
        self.update_deck_lists()

        # 加载System Prompt
        system_prompt = self.config.get('system_prompt', '')
        self.system_prompt_edit.setPlainText(system_prompt)

        # 恢复用户偏好设置（内部会在结束时开启自动保存）
        self._restore_user_preferences()



    def _restore_user_preferences(self):
        """恢复用户偏好设置"""
        # 暂时禁用自动保存，避免在恢复设置时触发保存
        self._preferences_save_enabled = False

        user_prefs = self.config.get('user_preferences', {})

        # 恢复AI模型选择（暂时断开事件连接）
        try:
            self.model_combo.currentTextChanged.disconnect()
        except:
            pass

        # 优先使用用户上次选择的模型，如果不存在则使用默认模型
        last_model = user_prefs.get('last_selected_model', '')
        if not last_model:
            last_model = self.config.get('default_model', 'gpt-4')

        model_index = self.model_combo.findText(last_model)
        if model_index >= 0:
            self.model_combo.setCurrentIndex(model_index)
        else:
            # 如果上次选择的模型不存在，尝试使用默认模型
            default_model = self.config.get('default_model', 'gpt-4')
            default_index = self.model_combo.findText(default_model)
            if default_index >= 0:
                self.model_combo.setCurrentIndex(default_index)
            else:
                # 如果默认模型也不存在，选择第一个可用模型
                if self.model_combo.count() > 0:
                    self.model_combo.setCurrentIndex(0)

        # 重新连接事件
        self.model_combo.currentTextChanged.connect(self.on_model_changed)

        # 恢复源卡组选择
        last_source_deck = user_prefs.get('last_source_deck', '')
        if last_source_deck:
            source_index = self.source_deck_combo.findText(last_source_deck)
            if source_index >= 0:
                self.source_deck_combo.setCurrentIndex(source_index)

        # 恢复目标卡组选择
        last_target_deck = user_prefs.get('last_target_deck', '')
        if last_target_deck:
            target_index = self.target_deck_combo.findText(last_target_deck)
            if target_index >= 0:
                self.target_deck_combo.setCurrentIndex(target_index)

        # 恢复目标笔记类型选择
        last_note_type = user_prefs.get('last_note_type', '')
        if last_note_type:
            note_type_index = self.target_note_type_combo.findText(last_note_type)
            if note_type_index >= 0:
                self.target_note_type_combo.setCurrentIndex(note_type_index)


        # 恢复懒清理开关
        try:
            self.lazy_cleanup_checkbox.setChecked(bool(user_prefs.get('enable_lazy_cleanup', True)))
        except Exception:
            pass

        # 重新启用自动保存
        self._preferences_save_enabled = True

    def update_model_list(self):
        """根据已验证的API Key动态更新可用模型列表"""
        # 保存当前选择的模型（如果有的话）
        current_selection = self.model_combo.currentText() if self.model_combo.count() > 0 else ""

        # 暂时禁用自动保存，避免在更新过程中触发保存
        original_save_enabled = getattr(self, '_preferences_save_enabled', True)
        self._preferences_save_enabled = False

        try:
            # 使用API服务获取可用模型
            if self.api_service:
                available_models = self.api_service.get_available_models()
            else:
                available_models = []

            # 如果没有可用模型，显示提示
            if not available_models or available_models == ["gpt-4"]:
                # 检查是否真的有API Key配置
                has_api_key = any([
                    secure_storage.get_password("anki_ai_plugin", "openai"),
                    secure_storage.get_password("anki_ai_plugin", "google"),
                    secure_storage.get_password("anki_ai_plugin", "anthropic")
                ])

                if not has_api_key:
                    available_models = ["请先配置API Key"]

        except Exception as e:
            self.logger.error(f"获取可用模型时出错: {e}")
            available_models = ["请先配置API Key"]

        # 暂时断开事件连接，避免在更新时触发
        try:
            self.model_combo.currentTextChanged.disconnect()
        except:
            pass  # 如果没有连接，忽略错误

        # 更新模型列表
        self.model_combo.clear()
        self.model_combo.addItems(available_models)

        # 尝试恢复之前的选择
        if current_selection and current_selection not in ["请先配置API Key", ""]:
            # 查找之前选择的模型是否还存在
            index = self.model_combo.findText(current_selection)
            if index >= 0:
                self.model_combo.setCurrentIndex(index)
                self.log_message(f"🔄 已保持模型选择: {current_selection}", "debug")
            else:
                # 如果之前的选择不存在，尝试使用用户偏好设置中的模型
                user_prefs = self.config.get('user_preferences', {})
                last_model = user_prefs.get('last_selected_model', '')
                if last_model and last_model in available_models:
                    index = self.model_combo.findText(last_model)
                    if index >= 0:
                        self.model_combo.setCurrentIndex(index)
                        self.log_message(f"🔄 已恢复用户偏好模型: {last_model}", "debug")

        # 重新连接模型选择变化事件
        self.model_combo.currentTextChanged.connect(self.on_model_changed)

        # 恢复自动保存设置
        self._preferences_save_enabled = original_save_enabled

    def update_deck_lists(self):
        """更新卡组列表（更新期间抑制信号与自动保存）"""
        # 记录并禁用自动保存
        original_save_enabled = getattr(self, '_preferences_save_enabled', True)
        self._preferences_save_enabled = False

        # 暂时断开信号，避免更新时触发事件
        try:
            self.source_deck_combo.currentTextChanged.disconnect()
        except:
            pass
        try:
            self.target_deck_combo.currentTextChanged.disconnect()
        except:
            pass

        # 获取所有卡组
        deck_names = [deck['name'] for deck in mw.col.decks.all()]

        # 更新源卡组列表
        self.source_deck_combo.clear()
        self.source_deck_combo.addItems(deck_names)

        # 更新目标卡组列表
        self.target_deck_combo.clear()
        self.target_deck_combo.addItems(deck_names)

        # 重新连接信号
        self.source_deck_combo.currentTextChanged.connect(self.on_source_deck_changed)
        self.target_deck_combo.currentTextChanged.connect(self.on_target_deck_changed)

        # 更新笔记模板列表
        self.update_note_type_list()

        # 恢复自动保存设置
        self._preferences_save_enabled = original_save_enabled

    def update_note_type_list(self):
        """更新笔记模板列表（更新期间抑制信号与自动保存）"""
        # 记录并禁用自动保存
        original_save_enabled = getattr(self, '_preferences_save_enabled', True)
        self._preferences_save_enabled = False

        # 暂时断开信号
        try:
            self.target_note_type_combo.currentTextChanged.disconnect()
        except:
            pass

        try:
            # 获取所有笔记模板
            note_types = mw.col.models.all()
            note_type_names = [nt['name'] for nt in note_types]

            # 更新目标笔记模板列表
            self.target_note_type_combo.clear()
            self.target_note_type_combo.addItems(note_type_names)

            self.log_message(f"📋 已加载 {len(note_type_names)} 个笔记模板", "info")

        except Exception as e:
            self.log_message(f"❌ 更新笔记模板列表失败: {str(e)}", "error")
        finally:
            # 重新连接信号
            self.target_note_type_combo.currentTextChanged.connect(self.on_note_type_changed)
            # 恢复自动保存
            self._preferences_save_enabled = original_save_enabled

    def get_note_type_fields(self, note_type_name: str) -> list:
        """获取指定笔记模板的字段列表"""
        try:
            note_types = mw.col.models.all()
            for nt in note_types:
                if nt['name'] == note_type_name:
                    return [field['name'] for field in nt['flds']]
            return []
        except Exception as e:
            self.log_message(f"❌ 获取笔记模板字段失败: {str(e)}", "error")
            return []

    def generate_enhanced_system_prompt(self, original_prompt: str, target_note_type: str, target_fields: list) -> str:
        """生成包含目标模板信息的增强System Prompt"""
        fields_json_example = {}
        for field in target_fields:
            fields_json_example[field] = f"<{field}的内容>"

        enhanced_prompt = f"""{original_prompt}

**重要输出格式要求：**

你必须将处理结果输出为JSON格式，包含目标笔记模板的所有字段。

目标笔记模板：{target_note_type}
必需字段：{target_fields}

输出JSON格式示例：
{json.dumps(fields_json_example, ensure_ascii=False, indent=2)}

**输出要求：**
1. 必须输出有效的JSON格式
2. 必须包含所有字段：{', '.join(target_fields)}
3. 每个字段都应该有相应的内容，如果某个字段不适用，请填入空字符串""
4. JSON格式必须正确，可以被Python的json.loads()解析
5. 不要在JSON前后添加任何其他文字说明

请严格按照以上格式输出。"""

        return enhanced_prompt

    def show_api_config(self):
        """显示API配置对话框"""
        self.log_message("🔧 用户点击：打开API配置对话框", "info")
        dialog = APIConfigDialog(self)
        # 连接信号槽，当API配置更新时自动刷新状态
        dialog.api_config_updated.connect(self.on_api_config_updated)

        if dialog.exec():
            self.log_message("✅ API配置对话框：用户确认保存配置", "success")
        else:
            self.log_message("❌ API配置对话框：用户取消操作", "info")

    def on_api_config_updated(self):
        """API配置更新后的回调"""
        self.log_message("🔄 API配置已更新，刷新状态显示", "info")
        # 延迟一点时间让API验证完成
        from aqt.qt import QTimer
        QTimer.singleShot(1000, self.update_api_status)  # 1秒后更新状态
        self.update_model_list()
        tooltip("API配置已更新")

    def on_api_validation_complete(self, provider: str):
        """API验证完成后的回调"""
        self.log_message(f"🔄 {provider} API验证完成，更新状态显示和模型列表", "info")
        # 在主线程中更新UI状态和模型列表
        from aqt.qt import QTimer
        QTimer.singleShot(100, self.update_api_status)  # 100ms后更新状态
        QTimer.singleShot(200, self.update_model_list)  # 200ms后更新模型列表

    def update_api_status(self):
        """更新API状态显示（使用缓存的验证状态）"""
        if not self.api_service:
            self.api_status_label.setText("API服务未初始化")
            self.api_status_label.setStyleSheet("QLabel { color: #dc3545; }")
            return

        # 检查缓存的验证状态
        valid_providers = []
        invalid_providers = []
        unconfigured_providers = []

        provider_names = {
            "openai": "OpenAI",
            "google": "Gemini",
            "anthropic": "Claude"
        }

        for provider in ["openai", "google", "anthropic"]:
            try:
                cached_status = self.api_service.get_cached_validation_status(provider)
                if cached_status.get("timestamp"):
                    # 有验证记录
                    if cached_status.get("valid", False):
                        valid_providers.append(provider_names[provider])
                    else:
                        invalid_providers.append(provider_names[provider])
                else:
                    # 检查是否有API密钥但未验证
                    api_key = secure_storage.get_password("anki_ai_plugin", provider)
                    if api_key:
                        # 有API密钥但还没验证完成，显示为验证中状态
                        invalid_providers.append(f"{provider_names[provider]}(验证中)")
                    else:
                        unconfigured_providers.append(provider_names[provider])
            except Exception as e:
                self.logger.error(f"检查{provider}状态时出错: {e}")
                unconfigured_providers.append(provider_names[provider])

        # 构建指示灯样式的状态显示
        status_indicators = []

        # 为每个提供商创建指示灯
        for provider in ["openai", "google", "anthropic"]:
            provider_name = provider_names[provider]

            if provider_name in valid_providers:
                # 绿色指示灯 - 有效
                status_indicators.append(f'<span style="color: #28a745;">●</span> {provider_name}')
            elif any("验证中" in str(invalid) and provider_name in str(invalid) for invalid in invalid_providers):
                # 黄色指示灯 - 验证中
                status_indicators.append(f'<span style="color: #ffc107;">●</span> {provider_name}')
            elif any(provider_name in str(invalid) for invalid in invalid_providers):
                # 红色指示灯 - 无效或验证失败
                status_indicators.append(f'<span style="color: #dc3545;">●</span> {provider_name}')
            elif provider_name in unconfigured_providers:
                # 灰色指示灯 - 未配置
                status_indicators.append(f'<span style="color: #6c757d;">●</span> {provider_name}')
            else:
                # 默认灰色指示灯
                status_indicators.append(f'<span style="color: #6c757d;">●</span> {provider_name}')

        if status_indicators:
            status_text = "  ".join(status_indicators)
            # 根据整体状态设置背景色
            if valid_providers and not invalid_providers and not unconfigured_providers:
                # 全部有效
                bg_color = "#d4edda"
                border_color = "#28a745"
            elif valid_providers:
                # 部分有效
                bg_color = "#fff3cd"
                border_color = "#ffc107"
            else:
                # 无有效
                bg_color = "#f8f9fa"
                border_color = "#6c757d"
        else:
            status_text = '<span style="color: #6c757d;">●</span> 待配置'
            bg_color = "#f8f9fa"
            border_color = "#6c757d"

        # 设置富文本和样式
        self.api_status_label.setText(status_text)
        self.api_status_label.setStyleSheet(f"""
            QLabel {{
                background-color: {bg_color};
                border: 1px solid {border_color};
                border-radius: 4px;
                padding: 4px 8px;
                font-size: 12px;
            }}
        """)

    def on_model_changed(self):
        """模型选择变化时的处理"""
        # 记录模型变化（使用log_message避免循环）
        current_model = self.model_combo.currentText()
        self.log_message(f"切换到模型: {current_model}", "info")

        # 更新API状态显示
        self.update_api_status()

        # 自动保存用户偏好
        self._auto_save_preferences()

    def on_source_deck_changed(self):
        """源卡组选择变化时的处理"""
        current_deck = self.source_deck_combo.currentText()
        if current_deck:
            self.log_message(f"选择源卡组: {current_deck}", "info")
            # 自动保存用户偏好
            self._auto_save_preferences()

    def on_target_deck_changed(self):
        """目标卡组选择变化时的处理"""
        current_deck = self.target_deck_combo.currentText()
        if current_deck:
            self.log_message(f"选择目标卡组: {current_deck}", "info")
            # 自动保存用户偏好
            self._auto_save_preferences()

    def on_note_type_changed(self):
        """笔记类型选择变化时的处理"""
        current_note_type = self.target_note_type_combo.currentText()
        if current_note_type:
            self.log_message(f"选择笔记类型: {current_note_type}", "info")
            # 自动保存用户偏好
            self._auto_save_preferences()

    def on_lazy_cleanup_toggled(self, checked: bool):
        """懒清理开关切换时的处理"""
        # 更新内存配置
        try:
            if 'user_preferences' not in self.config:
                self.config['user_preferences'] = {}
            self.config['user_preferences']['enable_lazy_cleanup'] = bool(checked)
        except Exception:
            pass
        # 自动保存用户偏好
        self._auto_save_preferences()

    def _auto_save_preferences(self):
        """自动保存用户偏好设置（仅保存偏好，不保存其他配置）"""
        if not hasattr(self, '_preferences_save_enabled'):
            self._preferences_save_enabled = True

        if not self._preferences_save_enabled:
            self.log_message("🔒 自动保存已禁用，跳过保存", "debug")
            return

        try:
            # 保存用户偏好设置
            self._save_user_preferences()

            # 只写入配置文件（不包含其他设置）
            mw.addonManager.writeConfig(__name__.split('.')[0], self.config)

            self.log_message("✅ 用户偏好设置已自动保存", "debug")

        except Exception as e:
            self.log_message(f"⚠️ 自动保存用户偏好失败: {e}", "warning")





















    def closeEvent(self, event):
        """窗口关闭事件"""
        processing_state.remove_listener(self)
        if self.api_service:
            self.api_service.remove_validation_callback(self.on_api_validation_complete)
        # 保存当前设置
        self.save_settings()
        event.accept()

    def save_settings(self):
        """保存设置"""
        # 更新配置（不保存当前模型选择为默认模型，避免覆盖用户偏好）
        # self.config['default_model'] = self.model_combo.currentText()  # 注释掉这行
        self.config['system_prompt'] = self.system_prompt_edit.toPlainText()

        # 保存窗口大小
        if 'ui_settings' not in self.config:
            self.config['ui_settings'] = {}
        self.config['ui_settings']['window_width'] = self.width()
        self.config['ui_settings']['window_height'] = self.height()

        # 保存用户偏好设置
        self._save_user_preferences()

        # 写入配置文件
        mw.addonManager.writeConfig(__name__.split('.')[0], self.config)

        self.log_message("✅ 用户设置已保存", "info")

    def _save_user_preferences(self):
        """保存用户偏好设置"""
        if 'user_preferences' not in self.config:
            self.config['user_preferences'] = {}

        user_prefs = self.config['user_preferences']

        # 保存当前选择的AI模型
        current_model = self.model_combo.currentText()
        if current_model and current_model != "请先配置API Key":
            user_prefs['last_selected_model'] = current_model
            self.log_message(f"💾 已保存AI模型选择: {current_model}", "info")  # 改为info级别便于调试
        else:


            self.log_message(f"⚠️ 跳过保存AI模型选择: '{current_model}' (无效选择)", "debug")

        # 保存当前选择的源卡组
        current_source_deck = self.source_deck_combo.currentText()
        if current_source_deck and current_source_deck != "请选择源卡组":
            user_prefs['last_source_deck'] = current_source_deck
            self.log_message(f"💾 已保存源卡组选择: {current_source_deck}", "debug")


        # 保存懒清理开关（无论模型选择状态如何都保存）
        try:
            user_prefs['enable_lazy_cleanup'] = bool(self.lazy_cleanup_checkbox.isChecked())
            self.log_message(f"💾 已保存懒清理开关: {'启用' if user_prefs['enable_lazy_cleanup'] else '禁用'}", "debug")
        except Exception:
            pass

        # 保存当前选择的目标卡组
        current_target_deck = self.target_deck_combo.currentText()
        if current_target_deck and current_target_deck != "请选择目标卡组":
            user_prefs['last_target_deck'] = current_target_deck
            self.log_message(f"💾 已保存目标卡组选择: {current_target_deck}", "debug")

        # 保存当前选择的笔记类型
        current_note_type = self.target_note_type_combo.currentText()
        if current_note_type and current_note_type != "请选择笔记类型":
            user_prefs['last_note_type'] = current_note_type
            self.log_message(f"💾 已保存笔记类型选择: {current_note_type}", "debug")

        # 添加总结日志
        self.log_message(f"📋 用户偏好设置保存完成: 模型={user_prefs.get('last_selected_model', '未设置')}", "info")

    def preview_processing(self):
        """预览处理"""
        try:
            # 获取选中的源卡组
            source_deck = self.source_deck_combo.currentText()
            if not source_deck:
                showInfo("请选择源卡组")
                return

            # 获取卡组中的卡片 - 使用多种方法尝试
            card_ids = []

            # 尝试多种方法查找卡片
            try:
                # 方法1: 使用引号包围牌组名称
                card_ids = mw.col.find_cards(f'deck:"{source_deck}"')
            except:
                pass

            if not card_ids:
                try:
                    # 方法2: 直接使用牌组名称
                    card_ids = mw.col.find_cards(f"deck:{source_deck}")
                except:
                    pass

            if not card_ids:
                try:
                    # 方法3: 通过牌组ID查找
                    deck_id = mw.col.decks.id(source_deck)
                    if deck_id:
                        card_ids = mw.col.find_cards(f"did:{deck_id}")
                except:
                    pass

            if not card_ids:
                showInfo(f"选中的卡组 '{source_deck}' 中没有卡片\n\n可能原因：\n1. 牌组名称包含特殊字符\n2. 牌组中确实没有卡片\n\n请检查牌组或尝试其他牌组")
                return

            # 获取处理统计（临时实现）
            if self.duplicate_checker:
                stats = self.duplicate_checker.get_processing_stats(card_ids)
                # 更新统计显示
                self.stats_label.setText(
                    f"总计: {stats['total']}, 需处理: {stats['need_processing']}, "
                    f"已处理: {stats['already_processed']}"
                )
            else:
                # 临时统计显示
                self.stats_label.setText(f"总计: {len(card_ids)} 张卡片")

            # 记录预览结果
            self.logger.info(f"预览完成 - 卡组: {source_deck}")
            self.logger.info(f"统计: {stats}")

        except Exception as e:
            self.logger.error(f"预览失败: {str(e)}")
            showInfo(f"预览失败: {str(e)}")

    def start_processing(self):
        """开始处理"""
        self.logger.ui_log("🚀 用户点击：开始处理卡片")

        try:
            # 验证配置
            self.logger.ui_log("🔍 验证处理配置...")
            if not self.validate_processing_config():
                self.logger.ui_log("❌ 配置验证失败，停止处理")
                return

            # 检查当前模型的API状态
            current_model = self.model_combo.currentText()
            self.logger.ui_log(f"🔑 检查模型 {current_model} 的API状态...")

            if self.api_service:
                api_status = self.api_service.validate_model_api_status(current_model)
                if not api_status.get("valid", False):
                    error_msg = api_status.get("error", "API验证失败")
                    suggestion = api_status.get("suggestion", "请检查API配置")

                    self.logger.ui_log(f"❌ API状态检查失败: {error_msg}")
                    showInfo(f"无法开始处理：\n\n{error_msg}\n\n{suggestion}")
                    return
                else:
                    provider = api_status.get("provider", "未知")
                    self.logger.ui_log(f"✅ {provider} API状态正常，可以开始处理")
            else:
                self.log_message("⚠️ API服务未初始化，跳过API状态检查", "warning")

            # 获取处理参数
            source_deck = self.source_deck_combo.currentText()
            target_deck = self.target_deck_combo.currentText()
            target_note_type = self.target_note_type_combo.currentText()
            model = self.model_combo.currentText()
            system_prompt = self.system_prompt_edit.toPlainText()

            self.logger.ui_log(f"📋 处理参数 - 源卡组: {source_deck}, 目标卡组: {target_deck}, 目标模板: {target_note_type}, 模型: {model}")
            self.logger.ui_log(f"📝 System Prompt长度: {len(system_prompt)} 字符")

            # 验证目标模板选择
            if not target_note_type:
                self.log_message("❌ 未选择目标笔记模板", "error")
                showInfo("请选择目标笔记模板")
                return

            # 获取目标模板的字段信息
            target_fields = self.get_note_type_fields(target_note_type)
            if not target_fields:
                self.log_message(f"❌ 无法获取模板 '{target_note_type}' 的字段信息", "error")
                showInfo(f"无法获取模板 '{target_note_type}' 的字段信息")
                return

            self.logger.ui_log(f"📋 目标模板字段: {target_fields}")

            # 验证模型选择
            if model == "请先配置API Key":
                self.logger.ui_log("❌ 未配置有效的API Key")
                showInfo("请先配置API Key并选择有效的AI模型")
                return

            # 获取卡片列表
            self.logger.ui_log(f"🔍 查找卡组 '{source_deck}' 中的卡片...")

            # 尝试多种方法查找卡片
            card_ids = []

            # 方法1: 使用引号包围牌组名称
            try:
                card_ids = mw.col.find_cards(f'deck:"{source_deck}"')
                if card_ids:
                    self.logger.ui_log(f"✅ 方法1成功：使用引号查找到 {len(card_ids)} 张卡片")
            except Exception as e:
                self.log_message(f"⚠️ 方法1失败：{str(e)}", "warning")

            # 方法2: 如果方法1失败，尝试不使用引号
            if not card_ids:
                try:
                    card_ids = mw.col.find_cards(f"deck:{source_deck}")
                    if card_ids:
                        self.log_message(f"✅ 方法2成功：直接查找到 {len(card_ids)} 张卡片", "success")
                except Exception as e:
                    self.log_message(f"⚠️ 方法2失败：{str(e)}", "warning")

            # 方法3: 如果前两种方法都失败，通过牌组ID查找
            if not card_ids:
                try:
                    deck_id = mw.col.decks.id(source_deck)
                    if deck_id:
                        card_ids = mw.col.find_cards(f"did:{deck_id}")
                        if card_ids:
                            self.log_message(f"✅ 方法3成功：通过牌组ID查找到 {len(card_ids)} 张卡片", "success")
                except Exception as e:
                    self.log_message(f"⚠️ 方法3失败：{str(e)}", "warning")

            # 方法4: 最后尝试遍历所有卡片
            if not card_ids:
                try:
                    self.log_message("🔄 尝试方法4：遍历所有卡片查找匹配的牌组...", "info")
                    all_card_ids = mw.col.find_cards("")  # 获取所有卡片
                    matching_cards = []

                    for card_id in all_card_ids:
                        try:
                            card = mw.col.get_card(card_id)
                            deck_name = mw.col.decks.name(card.did)
                            if deck_name == source_deck:
                                matching_cards.append(card_id)
                        except:
                            continue

                    card_ids = matching_cards
                    if card_ids:
                        self.log_message(f"✅ 方法4成功：遍历查找到 {len(card_ids)} 张卡片", "success")
                except Exception as e:
                    self.log_message(f"⚠️ 方法4失败：{str(e)}", "warning")

            if not card_ids:
                self.log_message(f"❌ 所有方法都失败：卡组 '{source_deck}' 中没有找到卡片", "error")
                self.log_message("💡 建议检查：1) 牌组名称是否正确 2) 牌组中是否确实有卡片 3) 尝试选择其他牌组", "info")
                showInfo("没有找到卡片\n\n可能原因：\n1. 牌组名称包含特殊字符\n2. 牌组中确实没有卡片\n3. Anki数据库问题\n\n请检查牌组或尝试其他牌组")
                return

            self.logger.ui_log(f"✅ 找到 {len(card_ids)} 张卡片，准备开始处理")

            # 更新UI状态
            self.set_processing_state(True)
            # 注意：进度条最大值将在后台线程中根据实际笔记数量设置
            self.progress_bar.setValue(0)
            self.progress_bar.setVisible(True)

            # 记录开始处理（同时写入UI日志文件）
            self.logger.ui_log(f"🎯 开始处理 {len(card_ids)} 张卡片")
            self.logger.ui_log(f"📊 处理配置 - 源卡组: {source_deck}, 目标卡组: {target_deck}, 模型: {model}")

            # 生成包含模板信息的增强System Prompt
            enhanced_system_prompt = self.generate_enhanced_system_prompt(
                system_prompt, target_note_type, target_fields
            )

            # 开始异步处理
            self.process_cards_async(card_ids, model, enhanced_system_prompt, target_deck, target_note_type)

        except Exception as e:
            self.logger.error(f"开始处理失败: {str(e)}")
            showInfo(f"开始处理失败: {str(e)}")
            self.set_processing_state(False)

    def process_cards_async(self, card_ids: list, model: str, system_prompt: str, target_deck: str, target_note_type: str = None):
        """异步处理卡片"""
        import threading

        # 重置中断标志
        self.processing_cancelled = False
        # 修正：确保开启新任务前复位全局“正在停止”标志，避免误判为已在停止中
        try:
            processing_state.stopping = False
        except Exception:
            pass

        # 若已有任务在执行，直接恢复UI而不再启动新线程
        if processing_state.thread and processing_state.thread.is_alive():
            self.logger.ui_log("⚠️ 当前已有处理任务正在执行，已恢复当前进度显示。")
            self._sync_processing_state()
            return

        # 诊断：记录参数与线程
        try:
            from aqt.qt import QThread, QApplication
            is_main = (QThread.currentThread() == QApplication.instance().thread())
        except Exception:
            is_main = None
        self.logger.info(f"🧩 进入 process_cards_async (主线程={is_main}) model={model} target_deck='{target_deck}' target_note_type='{target_note_type}' 卡片数={len(card_ids)}")


        # 全局单例任务控制：尝试获取互斥锁并创建取消事件
        cancel_event = job_controller.try_start()
        if not cancel_event:
            try:
                from aqt.utils import tooltip
                tooltip("任务正在进行中", 3000)
            except Exception:
                pass
            self.logger.ui_log("⚠️ 当前已有处理任务正在执行，已拒绝新的开始请求。")
            self._sync_processing_state()
            return
        processing_state.cancel_event = cancel_event
        self._cancel_event = cancel_event

        def process_in_background():
            try:
                # 检查是否已被取消
                if cancel_event.is_set():
                    self.logger.info("🛑 处理在开始前被取消")
                    processing_state.running = False
                    processing_state.note_ids = []
                    # 任务提前终止：释放全局任务锁
                    try:
                        job_controller.finalize()
                    except Exception:
                        pass
                    processing_state.broadcast_completion()
                    return

                # 导入必要的模块
                from aqt import mw

                # 从卡片ID转换为笔记ID（去重）
                note_ids = []
                for card_id in card_ids:
                    if cancel_event.is_set():
                        self.logger.info("🛑 处理在卡片转换过程中被取消")
                        processing_state.running = False
                        processing_state.note_ids = []
                        # 任务提前终止：释放全局任务锁
                        try:
                            job_controller.finalize()
                        except Exception:
                            pass
                        processing_state.broadcast_completion()
                        return
                    card = mw.col.get_card(card_id)
                    note_id = card.note().id
                    if note_id not in note_ids:
                        note_ids.append(note_id)

                # 检查是否已被取消
                if cancel_event.is_set():
                    self.logger.info("🛑 处理在笔记提取后被取消")
                    processing_state.running = False
                    processing_state.note_ids = []
                    # 任务提前终止：释放全局任务锁
                    try:
                        job_controller.finalize()
                    except Exception:
                        pass
                    processing_state.broadcast_completion()
                    return

                # 创建处理配置
                config = ProcessingConfig(
                    system_prompt=system_prompt,
                    model=model,
                    target_deck=target_deck,
                    target_note_type=target_note_type or "基础",
                    enable_lazy_cleanup=bool(self.config.get('user_preferences', {}).get('enable_lazy_cleanup', True))
                )

                self.logger.info(f"🔧 处理配置：模型={config.model}, 目标卡组={config.target_deck}, "
                               f"目标模板={config.target_note_type}, 配置哈希={config.short_hash}")

                # 更新全局处理状态
                processing_state.running = True
                processing_state.note_ids = note_ids
                processing_state.config = config
                processing_state.dispatch_progress(0, len(note_ids), "检测中: 准备")

                # 使用智能查重机制处理
                # 进度回调函数
                def progress_callback(current, total, message):
                    processing_state.dispatch_progress(current, total, message)

                if not self.api_service:
                    raise Exception("API服务未初始化")

                # 使用智能查重机制处理
                results = process_with_intelligent_deduplication(
                    source_note_ids=note_ids,
                    config=config,
                    api_service=self.api_service,
                    progress_callback=progress_callback,
                    cancellation_flag=cancel_event
                )

                # 检查是否在处理过程中被取消
                if cancel_event.is_set():
                    self.logger.info("🛑 处理被用户取消")
                    from aqt.qt import QTimer
                    from aqt.utils import tooltip
                    QTimer.singleShot(0, lambda: tooltip("处理已取消", 3000))
                    processing_state.running = False
                    processing_state.note_ids = []
                    # 任务取消：释放全局任务锁
                    try:
                        job_controller.finalize()
                    except Exception:
                        pass
                    processing_state.broadcast_completion()
                    return

                # 处理完成后在主线程中更新UI
                self.logger.info("🧭 智能查重处理完成，更新UI")
                from aqt.qt import QTimer
                from functools import partial
                QTimer.singleShot(0, partial(self.on_intelligent_processing_complete, results, config))

            except Exception as e:
                if self.processing_cancelled:
                    self.logger.info("🛑 处理被取消，忽略异常")
                    return
                self.logger.error(f"后台处理异常: {e}")
                from aqt.qt import QTimer
                from functools import partial
                QTimer.singleShot(0, partial(self.on_processing_error, str(e)))

        # 启动后台线程
        self.processing_thread = threading.Thread(target=process_in_background, daemon=True)
        self.processing_thread.start()
        processing_state.thread = self.processing_thread
        # 绑定到全局控制器
        job_controller.attach_worker(self.processing_thread)

    def _sync_processing_state(self):
        if processing_state.running:
            self.set_processing_state(True)
            total = processing_state.total
            if not total:
                total = len(processing_state.note_ids) or 1
            current = min(processing_state.current, total)
            self.progress_bar.setVisible(True)
            self.progress_bar.setMaximum(max(total, 1))
            self.progress_bar.setValue(current)
            if total:
                self.progress_bar.setFormat(f"处理中... {current}/{total}")
            else:
                self.progress_bar.setFormat("处理中...")
        else:
            self.set_processing_state(False)
            self.progress_bar.setValue(0)
            self.progress_bar.setFormat("")

    def _on_processing_state_progress(self, current: int, total: int, message: str):
        if not processing_state.running:
            return
        # total可能为0（检测阶段），此时仅提示
        if total <= 0:
            tooltip_text = message or "检测中"
            tooltip(f"{tooltip_text}", 2000)
            return
        self.set_processing_state(True)
        self.progress_bar.setVisible(True)
        self.progress_bar.setMaximum(max(total, 1))
        clamped_current = min(max(current, 0), total)
        self.progress_bar.setValue(clamped_current)
        if message.startswith("检测中"):
            self.progress_bar.setFormat(f"检测中... {clamped_current}/{total}")
            tooltip(f"智能查重: {clamped_current}/{total} - {message}", 2000)
        else:
            self.progress_bar.setFormat(f"处理中... {clamped_current}/{total}")
            tooltip(f"处理中: {clamped_current}/{total} - {message}", 2000)

    def _on_processing_state_complete(self):
        if processing_state.running:
            return
        self.set_processing_state(False)
        self.processing_thread = None
        processing_state.thread = None
        # 确保在任务完成广播后复位“正在停止”标志，避免下一轮停止被忽略
        try:
            processing_state.stopping = False
        except Exception:
            pass

    def update_processing_progress(self, current: int, total: int, response):
        """更新处理进度"""
        from aqt.utils import tooltip

        self.progress_bar.setValue(current)

        if response.success:
            tooltip(f"处理进度: {current}/{total} - 成功", 2000)
        else:
            tooltip(f"处理进度: {current}/{total} - 失败", 2000)

    def update_intelligent_progress(self, current: int, total: int, message: str):
        """更新智能查重进度"""
        from aqt.utils import tooltip

        if message.startswith("检测中"):
            tooltip(f"智能查重: {current}/{max(total,1)} - {message}", 2000)
            return

        total = max(total, 1)
        clamped_current = min(max(current, 0), total)
        if self.progress_bar.maximum() != total:
            self.progress_bar.setMaximum(total)
        self.progress_bar.setValue(clamped_current)
        self.progress_bar.setFormat(f"处理中... {clamped_current}/{total}")
        tooltip(f"处理中: {clamped_current}/{total} - {message}", 2000)

    def on_intelligent_processing_complete(self, results: dict, config: ProcessingConfig):
        """智能查重处理完成回调"""
        from aqt.qt import QThread, QApplication
        is_main = (QThread.currentThread() == QApplication.instance().thread())

        try:
            self.logger.ui_log(f"🧩 智能查重处理完成 (主线程={is_main})")

            # 提取结果统计
            skipped_count = len(results.get("skipped", []))
            created_count = len(results.get("created", []))
            updated_count = len(results.get("updated", []))
            failed_count = len(results.get("failed", []))
            total_count = results.get("total", 0)

            # 记录详细结果
            self.logger.ui_log(f"📊 处理结果统计：")
            self.logger.ui_log(f"   总计: {total_count} 个笔记")
            self.logger.ui_log(f"   跳过: {skipped_count} 个 (内容和配置无变化)")
            self.logger.ui_log(f"   创建: {created_count} 个 (新笔记或新配置)")
            self.logger.ui_log(f"   更新: {updated_count} 个 (内容有变化)")
            self.logger.ui_log(f"   失败: {failed_count} 个")

            # 构建结果消息
            success_message = f"智能查重处理完成！\n\n"
            success_message += f"总计处理: {total_count} 个笔记\n"
            success_message += f"跳过: {skipped_count} 个 (无变化)\n"
            success_message += f"创建: {created_count} 个 (新笔记)\n"
            success_message += f"更新: {updated_count} 个 (内容变化)\n"

            if failed_count > 0:
                success_message += f"失败: {failed_count} 个\n"

            success_message += f"\n目标卡组: {config.target_deck}"
            success_message += f"\n目标模板: {config.target_note_type}"
            success_message += f"\n使用模型: {config.model}"

            # 显示结果
            showInfo(success_message)

        except Exception as e:
            self.logger.error(f"❌ 处理完成回调失败: {e}")
            showInfo(f"处理完成，但显示结果时出错: {str(e)}")

        # 完成处理
        self.set_processing_state(False)
        processing_state.running = False
        processing_state.thread = None
        processing_state.note_ids = []
        processing_state.broadcast_completion()
        self.processing_thread = None
        # 1ab JobController def	0	1	2	3
        try:
            job_controller.finalize()
        except Exception:
            pass

    def on_processing_complete(self, results: list, target_deck: str, target_note_type: str = None):
        """处理完成回调"""
        from aqt.qt import QThread, QApplication
        is_main = (QThread.currentThread() == QApplication.instance().thread())
        # 入口诊断日志
        try:
            self.logger.ui_log(f"🧩 on_processing_complete 进入 (主线程={is_main}) results={len(results)} target_deck='{target_deck}' target_note_type='{target_note_type}'")
        except Exception:
            # 避免日志本身异常导致中断
            pass

        success_count = sum(1 for r in results if r.success)
        total_count = len(results)
        failed_count = total_count - success_count

        self.logger.ui_log(f"处理完成: {success_count}/{total_count} 张笔记成功")

        # 显示最终结果的 tooltip
        from aqt.utils import tooltip
        if failed_count == 0:
            tooltip(f"处理完成：成功 {success_count}/{total_count}", 3000)
        else:
            tooltip(f"处理完成：成功 {success_count}/{total_count}，失败 {failed_count}/{total_count}", 3000)

        # 如果指定了目标模板，则创建新笔记
        if target_note_type:
            # 诊断：入口与目标确认
            try:
                from aqt.qt import QThread, QApplication
                is_main = (QThread.currentThread() == QApplication.instance().thread())
            except Exception:
                is_main = None
            self.logger.ui_log(f"🧩 进入 create_new_notes_from_results (主线程={is_main}) 目标卡组='{target_deck}' 目标模板='{target_note_type}' 结果数={len(results)}")

            try:
                self.logger.ui_log("🧪 即将进入 create_new_notes_from_results()")
                self.create_new_notes_from_results(results, target_deck, target_note_type)
            except Exception as e:
                self.logger.ui_log(f"❌ 调用 create_new_notes_from_results 异常: {str(e)}")
        else:
            self.log_message("⚠️ 未指定目标模板，跳过新笔记创建", "warning")

    def create_new_notes_from_results(self, results: list, target_deck: str, target_note_type: str):
        """从AI处理结果创建新笔记"""
        try:
            # 获取目标卡组ID
            target_deck_id = mw.col.decks.id(target_deck)

            # 获取目标笔记模板
            note_types = mw.col.models.all()
            target_model = None
            for nt in note_types:
                if nt['name'] == target_note_type:
                    target_model = nt
                    break

            if not target_model:
                self.log_message(f"❌ 未找到目标笔记模板: {target_note_type}", "error")
                return
            target_fields = [field['name'] for field in target_model['flds']]
            self.logger.ui_log(f"📋 目标模板字段: {target_fields}")

            created_count = 0
            failed_count = 0

            for result in results:
                if not result.success:
                    failed_count += 1
                    continue

                try:
                    # 解析AI返回的JSON
                    ai_response = result.content.strip()
                    # 诊断：当前AI结果类型
                    try:
                        self.logger.ui_log(f"🔎 结果项：success={result.success} content_type={type(result.content).__name__}")
                    except Exception:
                        pass


                    # 尝试提取JSON（可能包含在代码块中）
                    if "```json" in ai_response:
                        json_start = ai_response.find("```json") + 7
                        json_end = ai_response.find("```", json_start)

                        if json_end != -1:
                            ai_response = ai_response[json_start:json_end].strip()
                    elif "```" in ai_response:
                        json_start = ai_response.find("```") + 3
                        json_end = ai_response.find("```", json_start)
                        if json_end != -1:
                            ai_response = ai_response[json_start:json_end].strip()

                    # 解析JSON（兼容直接返回dict的情况）
                    if isinstance(result.content, dict):
                        parsed_data = result.content
                    else:
                        parsed_data = json.loads(ai_response)

                    # 验证字段完整性（现在字段缺失应该在API层面已经处理过了）
                    missing_fields = []
                    for field in target_fields:
                        if field not in parsed_data:
                            missing_fields.append(field)

                    if missing_fields:
                        # 如果到这里还有缺失字段，说明重试也失败了，记录错误并跳过
                        self.log_message(f"❌ AI响应缺少字段: {missing_fields}，跳过该笔记", "error")
                        failed_count += 1
                        continue

                    # 创建新笔记
                    note = mw.col.new_note(target_model)

                    # 填充字段
                    for field_name in target_fields:
                        if field_name in parsed_data:
                            note[field_name] = str(parsed_data[field_name])

                    # 添加到目标卡组
                    mw.col.add_note(note, target_deck_id)
                    created_count += 1

                    self.logger.ui_log(f"✅ 成功创建笔记 (ID: {note.id})")

                except json.JSONDecodeError as e:
                    self.log_message(f"❌ JSON解析失败: {str(e)}", "error")
                    self.log_message(f"原始响应: {result.content[:200]}...", "error")
                    failed_count += 1
                except Exception as e:
                    self.log_message(f"❌ 创建笔记失败: {str(e)}", "error")
                    failed_count += 1

            # 保存更改
            mw.col.save()

            # 显示结果统计
            self.logger.ui_log(f"🎉 笔记创建完成: 成功 {created_count} 个，失败 {failed_count} 个")
            showInfo(f"笔记创建完成！\n\n成功创建: {created_count} 个笔记\n失败: {failed_count} 个笔记\n\n请检查目标卡组: {target_deck}")

        except Exception as e:
            self.log_message(f"❌ 创建新笔记过程失败: {str(e)}", "error")
            showInfo(f"创建新笔记失败: {str(e)}")

        # 完成处理
        self.set_processing_state(False)

    def on_processing_error(self, error_message: str):
        """处理错误回调"""
        self.log_message(f"处理失败: {error_message}", "error")
        self.set_processing_state(False)
        # 任务失败后释放全局任务锁
        try:
            job_controller.finalize()
        except Exception:
            pass

        processing_state.running = False
        processing_state.thread = None
        processing_state.note_ids = []
        processing_state.broadcast_completion()
        self.processing_thread = None
        showInfo(f"处理失败: {error_message}")

    def stop_processing(self):
        """停止处理（进入“正在停止...”状态，直至线程完全结束后再恢复UI）"""


        self.logger.info("🛑 用户点击：停止处理")

        # 已处于停止中则忽略重复点击
        if processing_state.stopping or (hasattr(job_controller, 'stopping') and job_controller.stopping):
            self.logger.info("ℹ️ 已处于正在停止状态，忽略重复的停止请求")
            return

        # 1. 立即更新UI状态，给用户即时反馈
        processing_state.stopping = True
        self.set_stopping_ui()

        # 2. 设置取消标志
        self.processing_cancelled = True
        # 通过 JobController 触发全局取消
        try:
            job_controller.request_stop()
        except Exception:
            pass

        # 兼容旧的 cancel_event 引用
        cancel_event = job_controller.cancel_event or processing_state.cancel_event or getattr(self, '_cancel_event', None)
        if cancel_event and hasattr(cancel_event, 'set'):
            try:
                cancel_event.set()
            except Exception:
                pass

        # 标记“正在停止”并更新UI（禁用“开始”按钮，显示“正在停止...”）


        # 3. 启动异步线程监控，而不是阻塞等待
        self.start_thread_monitoring()

    def start_thread_monitoring(self):
        """启动异步线程状态监控"""
        if not hasattr(self, 'thread_monitor_timer'):
            from aqt.qt import QTimer
            self.thread_monitor_timer = QTimer()
            self.thread_monitor_timer.timeout.connect(self.check_thread_status)

        self.thread_check_count = 0  # 检查次数计数
        self.thread_monitor_timer.start(200)  # 每200ms检查一次
        self.logger.info("⏹️ 开始异步监控后台线程状态...")

    def check_thread_status(self):
        """定期检查线程状态"""
        worker = self.processing_thread or processing_state.thread or getattr(job_controller, 'worker', None)
        self.thread_check_count += 1

        if not worker or not worker.is_alive():
            # 线程已结束
            self.thread_monitor_timer.stop()
            self.logger.info("✅ 后台线程已结束，开始清理资源")
            self.finalize_stop_processing()
        elif self.thread_check_count >= 50:  # 10秒后强制结束监控 (50 * 200ms)
            self.thread_monitor_timer.stop()
            self.logger.warning("⚠️ 线程监控超时，强制结束")
            self.finalize_stop_processing()

    def finalize_stop_processing(self):
        """最终清理和UI恢复"""
        # 清理资源
        self.processing_thread = None
        processing_state.thread = None
        processing_state.note_ids = []
        processing_state.running = False
        processing_state.stopping = False

        # 直接恢复UI状态
        self.set_processing_state(False)

        # 释放全局任务锁
        try:
            job_controller.finalize()
        except Exception:
            pass

        # 显示完成提示
        try:
            from aqt.utils import tooltip
            tooltip("处理已停止", 2000)
        except Exception:
            pass

        self.logger.info("✅ 处理已成功停止")

    def validate_processing_config(self) -> bool:
        """验证处理配置"""
        # 检查源卡组
        if not self.source_deck_combo.currentText():
            showInfo("请选择源卡组")
            return False

        # 检查目标卡组
        if not self.target_deck_combo.currentText():
            showInfo("请选择目标卡组")
            return False

        # 检查AI模型配置（框架保留）
        current_model = self.model_combo.currentText()
        if not current_model:
            showInfo("请选择AI模型")
            return False

        # 检查System Prompt
        if not self.system_prompt_edit.toPlainText().strip():
            showInfo("请输入System Prompt")
            return False

        return True

    def update_progress(self, current: int, total: int):
        """更新进度条"""
        self.progress_bar.setValue(current)
        self.progress_bar.setFormat(f"处理中... {current}/{total}")

    def on_processing_success(self, results: dict):
        """处理成功回调"""
        self.set_processing_state(False)

        summary = results.get('summary', {})
        message = (
            f"处理完成！\n"
            f"总计: {summary.get('total', 0)}\n"
            f"成功: {summary.get('processed', 0)}\n"
            f"跳过: {summary.get('skipped', 0)}\n"
            f"错误: {summary.get('errors', 0)}\n"
            f"成功率: {summary.get('success_rate', 0):.1%}"
        )

        showInfo(message)
        self.logger.info(f"批量处理完成: {summary}")

    def set_processing_state(self, processing: bool):
        """设置处理状态"""
        # 更新按钮状态
        self.start_btn.setEnabled(not processing)
        self.stop_btn.setEnabled(processing)
        try:
            self.restore_cache_btn.setEnabled(not processing)
        except Exception:
            pass

        # 更新其他控件状态
        self.source_deck_combo.setEnabled(not processing)
        self.target_deck_combo.setEnabled(not processing)
        self.model_combo.setEnabled(not processing)

        # 更新状态栏
        if processing:
            self.status_bar.showMessage("处理中...")
        else:
            self.status_bar.showMessage("就绪")
            self.progress_bar.setVisible(False)

    def simulate_processing(self, card_ids: list):
        """模拟处理过程（临时实现）"""
        from aqt.qt import QTimer

        self.current_processing_index = 0
        self.processing_card_ids = card_ids

        # 使用定时器模拟异步处理
        self.processing_timer = QTimer()
        self.processing_timer.timeout.connect(self.process_next_card)
        self.processing_timer.start(1000)  # 每秒处理一张卡片

    def set_stopping_ui(self):
        """
          UI
        -  "..."
        -  ""
        - 
        """
        try:
            self.start_btn.setEnabled(False)
            self.stop_btn.setEnabled(False)
            try:
                self.restore_cache_btn.setEnabled(False)
            except Exception:
                pass
            self.source_deck_combo.setEnabled(False)
            self.target_deck_combo.setEnabled(False)
            self.model_combo.setEnabled(False)
            self.status_bar.showMessage("正在停止...")
            self.progress_bar.setVisible(True)
        except Exception:
            pass


    def process_next_card(self):
        """处理下一张卡片（模拟）"""
        if self.current_processing_index >= len(self.processing_card_ids):
            # 处理完成
            self.processing_timer.stop()
            self.set_processing_state(False)
            self.logger.processing_complete(
                len(self.processing_card_ids), 0, 0
            )
            showInfo("处理完成！")
            return

        # 模拟处理当前卡片
        card_id = self.processing_card_ids[self.current_processing_index]

        try:
            # 标记为已处理（如果duplicate_checker存在）
            if self.duplicate_checker:
                self.duplicate_checker.mark_processed(card_id)

            # 更新进度
            self.current_processing_index += 1
            self.progress_bar.setValue(self.current_processing_index)

            # 记录日志
            self.logger.card_processed(card_id, self.model_combo.currentText())

        except Exception as e:
            self.logger.card_error(card_id, str(e))

    def clear_duplicate_cache(self):
        """清除智能查重缓存"""
        from aqt.utils import askUser, showInfo, showWarning
        from pathlib import Path
        import os

        try:
            # 显示警告确认对话框
            warning_message = (
                "⚠️ 清除查重缓存警告\n\n"
                "此操作将：\n"
                "• 清除所有智能查重缓存数据\n"
                "• 删除笔记关联关系记录\n"
                "• 清除后所有笔记将被视为首次处理\n\n"
                "这意味着下次处理时，系统将无法识别已处理过的笔记，\n"
                "可能会重新创建已存在的目标笔记。\n\n"
                "确定要继续吗？"
            )

            # 使用Anki标准确认对话框
            if not askUser(warning_message, parent=self, title="清除查重缓存确认"):
                return

            # 获取缓存文件路径
            addon_dir = Path(os.path.dirname(os.path.dirname(__file__)))
            storage_dir = addon_dir / "user_files" / "duplicate_detection"
            cache_file = storage_dir / "processing_history.json"

            # 统计清除前的数据
            cleared_sources = 0
            cleared_relationships = 0

            if cache_file.exists():
                try:
                    import json
                    with open(cache_file, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                        cleared_sources = len(data)
                        cleared_relationships = sum(
                            len(source_data.get("relationships", []))
                            for source_data in data.values()
                        )
                except Exception as e:
                    self.logger.warning(f"读取缓存统计信息失败: {e}")

            # 执行清除操作
            success = False
            error_message = ""

            try:
                # 删除缓存文件
                if cache_file.exists():
                    cache_file.unlink()
                    self.logger.info(f"✅ 已删除缓存文件: {cache_file}")

                # 如果有活跃的关系管理器实例，也清除其内存数据
                # 这里我们创建一个新的实例来确保清除
                relationship_manager = SimpleRelationshipManager(storage_dir)
                relationship_manager.processing_history = {}
                relationship_manager._save_history()

                success = True
                self.logger.info("✅ 智能查重缓存清除完成")

            except Exception as e:
                error_message = str(e)
                self.logger.error(f"❌ 清除缓存失败: {e}")

            # 显示结果
            if success:
                if cleared_sources > 0 or cleared_relationships > 0:
                    success_message = (
                        f"🎉 查重缓存清除成功！\n\n"
                        f"清除统计：\n"
                        f"• 源笔记记录: {cleared_sources} 个\n"
                        f"• 关联关系: {cleared_relationships} 个\n\n"
                        f"下次处理时，所有笔记将被视为首次处理。"
                    )
                else:
                    success_message = "✅ 查重缓存清除成功！\n\n缓存文件为空或不存在，无需清除。"

                showInfo(success_message)
            else:
                showWarning(f"❌ 清除缓存失败：\n\n{error_message}")

        except Exception as e:
            self.logger.error(f"❌ 清除缓存操作异常: {e}")
            showWarning(f"清除缓存时发生错误：\n\n{str(e)}")

    def run_bulk_cleanup(self):
        """批量清理无效关系（源/目标笔记已删除）"""
        from aqt.utils import askUser, showInfo, showWarning
        from pathlib import Path
        import os
        import json

        try:
            confirm_message = (
                "⚠️ 批量清理无效关系确认\n\n"
                "此操作将：\n"
                "• 扫描所有智能查重缓存中的关系记录\n"
                "• 清理指向已删除笔记的无效关系（源笔记或目标笔记已不存在）\n"
                "• 不会删除有效的关系记录\n\n"
                "这是一个安全的清理操作，不会影响现有的有效笔记关联。\n\n"
                "确定要继续吗？"
            )

            if not askUser(confirm_message, parent=self, title="批量清理无效关系确认"):
                return

            addon_dir = Path(os.path.dirname(os.path.dirname(__file__)))
            storage_dir = addon_dir / "user_files" / "duplicate_detection"
            storage_dir.mkdir(parents=True, exist_ok=True)
            cache_file = storage_dir / "processing_history.json"

            scanned_sources = 0
            keys_before = set()
            if cache_file.exists():
                try:
                    with open(cache_file, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                        if isinstance(data, dict):
                            scanned_sources = len(data)
                            keys_before = set(data.keys())
                except Exception as e:
                    self.logger.warning(f"读取缓存进行预统计失败: {e}")

            # 执行清理
            relationship_manager = SimpleRelationshipManager(storage_dir)
            cleaned_relationships = relationship_manager.cleanup_invalid_relationships()
            keys_after = set(relationship_manager.processing_history.keys()) if hasattr(relationship_manager, 'processing_history') else set()
            deleted_empty_records = len([k for k in keys_before if k not in keys_after]) if keys_before else 0

            # 结果提示
            if cleaned_relationships == 0 and deleted_empty_records == 0:
                showInfo("✅ 批量清理完成！未发现无效关系，缓存状态良好。")
                self.logger.info("✅ 批量清理完成：未发现无效关系")
            else:
                result_msg = (
                    "✅ 批量清理完成！\n\n"
                    f"清理统计：\n"
                    f"• 扫描的源笔记记录: {scanned_sources} 个\n"
                    f"• 清理的无效关系: {cleaned_relationships} 个\n"
                    f"• 删除的空记录: {deleted_empty_records} 个\n\n"
                    "缓存已优化。"
                )
                showInfo(result_msg)
                self.logger.info(
                    f"✅ 批量清理完成：源记录={scanned_sources}, 清理关系={cleaned_relationships}, 删除空记录={deleted_empty_records}"
                )

        except Exception as e:
            self.logger.error(f"❌ 批量清理失败: {e}")
            showWarning(f"批量清理失败：\n\n{str(e)}")


    def get_cache_statistics(self):
        """获取缓存统计信息（可选的辅助方法）"""
        from pathlib import Path
        import os
        import json

        try:
            addon_dir = Path(os.path.dirname(os.path.dirname(__file__)))
            storage_dir = addon_dir / "user_files" / "duplicate_detection"
            cache_file = storage_dir / "processing_history.json"

            if not cache_file.exists():
                return {"sources": 0, "relationships": 0, "file_size": 0}

            with open(cache_file, 'r', encoding='utf-8') as f:
                data = json.load(f)

            sources = len(data)
            relationships = sum(
                len(source_data.get("relationships", []))
                for source_data in data.values()
            )
            file_size = cache_file.stat().st_size

            return {
                "sources": sources,
                "relationships": relationships,
                "file_size": file_size
            }

        except Exception as e:
            self.logger.error(f"获取缓存统计失败: {e}")
            return {"sources": 0, "relationships": 0, "file_size": 0}
