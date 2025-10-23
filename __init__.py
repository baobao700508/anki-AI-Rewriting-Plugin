# Anki英语阅读项目AI优化插件
# 版本: 1.0.0
# 作者: 项目开发团队

from aqt import mw
from aqt.utils import showInfo
from aqt.qt import QAction
from .ui.main_dialog import MainDialog

def show_main_dialog():
    """显示主界面对话框"""
    try:
        dialog = MainDialog(mw)
        dialog.exec()
    except Exception as e:
        import traceback
        error_details = traceback.format_exc()
        showInfo(f"启动插件时发生错误: {str(e)}\n\n详细信息:\n{error_details}")

def init_plugin():
    """初始化插件"""
    try:
        # 初始化日志系统
        from .utils.logger import get_logger
        logger = get_logger()
        logger.info("AI改写卡片插件已加载", "plugin_runtime")

        # 创建菜单项
        action = QAction("AI改写插件", mw)
        action.triggered.connect(show_main_dialog)

        # 添加到工具菜单
        mw.form.menuTools.addAction(action)

        logger.info("插件菜单项已添加到工具菜单", "plugin_runtime")

    except Exception as e:
        import traceback
        error_details = traceback.format_exc()
        showInfo(f"插件初始化失败: {str(e)}\n\n详细信息:\n{error_details}")

# 插件初始化
init_plugin()
