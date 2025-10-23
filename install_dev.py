#!/usr/bin/env python3
"""
Anki AI改写卡片插件 - 开发环境安装脚本
支持快速安装、热重载、版本管理和环境隔离

使用方法：
    python install_dev.py install           # 安装开发版插件
    python install_dev.py install --silent  # 静默安装（无交互）
    python install_dev.py uninstall         # 卸载插件
    python install_dev.py reload            # 热重载插件
    python install_dev.py reload --silent   # 静默重载（无交互）
    python install_dev.py status            # 查看安装状态
    python install_dev.py clean             # 清理日志文件

作者：项目开发团队
版本：1.0.0
"""

import os
import sys
import shutil
import json
import platform
import subprocess
import argparse
from datetime import datetime
from pathlib import Path


class AnkiPluginInstaller:
    """Anki插件开发环境安装器"""
    
    def __init__(self):
        self.plugin_name = "ai_english_reading_optimizer"
        self.plugin_display_name = "AI改写卡片插件"
        self.version = "1.0.0-dev"
        
        # 项目路径
        self.project_root = Path(__file__).parent.absolute()
        self.source_files = self.get_source_files()
        
        # Anki路径
        self.anki_addons_dir = self.get_anki_addons_dir()
        self.plugin_dir = self.anki_addons_dir / self.plugin_name
        
        # 日志设置
        self.setup_logging()
        
    def get_source_files(self):
        """获取需要复制的源文件列表"""
        files = [
            "__init__.py",
            "config.json", 
            "config.md",
            "README.md"
        ]
        
        # 添加目录
        dirs = ["ui", "core", "utils", "user_files"]
        
        return {"files": files, "dirs": dirs}
        
    def get_anki_addons_dir(self):
        """获取Anki插件目录路径"""
        system = platform.system()
        
        if system == "Windows":
            # Windows: %APPDATA%/Anki2/addons21
            base_dir = Path(os.environ.get("APPDATA", "")) / "Anki2"
        elif system == "Darwin":  # macOS
            # macOS: ~/Library/Application Support/Anki2
            base_dir = Path.home() / "Library" / "Application Support" / "Anki2"
        else:  # Linux
            # Linux: ~/.local/share/Anki2
            base_dir = Path.home() / ".local" / "share" / "Anki2"
            
        addons_dir = base_dir / "addons21"
        
        if not addons_dir.exists():
            self.log_error(f"Anki插件目录不存在: {addons_dir}")
            self.log_info("请确保Anki已正确安装并至少运行过一次")
            sys.exit(1)
            
        return addons_dir
        
    def setup_logging(self):
        """设置日志系统"""
        # 不使用详细的日志系统，只保留简单的控制台输出
        self.logger = None
        self.log_dir = self.project_root / "logs"
        self.log_dir.mkdir(parents=True, exist_ok=True)

    def log_info(self, message):
        """记录信息日志"""
        print(f"✓ {message}")

    def log_warning(self, message):
        """记录警告日志"""
        print(f"⚠ {message}")

    def log_error(self, message):
        """记录错误日志"""
        print(f"✗ {message}")


            
    def check_anki_running(self):
        """检查Anki是否正在运行"""
        try:
            if platform.system() == "Windows":
                result = subprocess.run(
                    ["tasklist", "/FI", "IMAGENAME eq anki.exe"],
                    capture_output=True, text=True
                )
                return "anki.exe" in result.stdout
            else:
                result = subprocess.run(
                    ["pgrep", "-f", "anki"],
                    capture_output=True
                )
                return result.returncode == 0
        except:
            return False

    def install_plugin(self, silent=False):
        """安装插件"""
        self.log_info("开始安装AI改写卡片插件（开发版）")

        # 检查Anki是否运行
        if self.check_anki_running():
            self.log_warning("检测到Anki正在运行，建议关闭Anki后重新安装")
            if not silent:
                response = input("是否继续安装？(y/N): ")
                if response.lower() != 'y':
                    self.log_info("安装已取消")
                    return False
            else:
                self.log_info("静默模式：自动继续安装")

        try:
            # 创建插件目录
            if self.plugin_dir.exists():
                shutil.rmtree(self.plugin_dir)
            self.plugin_dir.mkdir(parents=True)
            
            # 复制文件
            for file_name in self.source_files["files"]:
                src_file = self.project_root / file_name
                if src_file.exists():
                    dst_file = self.plugin_dir / file_name
                    shutil.copy2(src_file, dst_file)
                    self.log_info(f"已复制文件: {file_name}")
                else:
                    self.log_warning(f"源文件不存在: {file_name}")
                    
            # 复制目录
            for dir_name in self.source_files["dirs"]:
                src_dir = self.project_root / dir_name
                if src_dir.exists():
                    dst_dir = self.plugin_dir / dir_name
                    shutil.copytree(src_dir, dst_dir)
                    self.log_info(f"已复制目录: {dir_name}")
                else:
                    self.log_warning(f"源目录不存在: {dir_name}")
                    
            # 创建开发版标记文件（包含开发项目路径）
            dev_marker = self.plugin_dir / ".dev_version"
            with open(dev_marker, "w", encoding="utf-8") as f:
                f.write(str(self.project_root))
                
            self.log_info(f"插件安装完成: {self.plugin_dir}")
            self.log_info("请重启Anki以加载插件")

            return True

        except Exception as e:
            self.log_error(f"安装失败: {e}")
            return False
            
    def uninstall_plugin(self):
        """卸载插件"""
        self.log_info("开始卸载AI改写卡片插件")
        
        if not self.plugin_dir.exists():
            self.log_warning("插件未安装")
            return True
            
        # 检查是否为开发版
        dev_marker = self.plugin_dir / ".dev_version"
        if not dev_marker.exists():
            self.log_warning("检测到非开发版插件，请手动卸载")
            return False
            
        try:
            shutil.rmtree(self.plugin_dir)
            self.log_info("插件卸载完成")
            self.log_info("请重启Anki以完全移除插件")
            return True
            
        except Exception as e:
            self.log_error(f"卸载失败: {e}")
            return False
            
    def reload_plugin(self, silent=False):
        """热重载插件"""
        self.log_info("执行插件热重载")

        if not self.plugin_dir.exists():
            self.log_error("插件未安装，无法重载")
            return False

        # 重新安装
        return self.install_plugin(silent=silent)
        
    def show_status(self):
        """显示安装状态"""
        print(f"\n=== {self.plugin_display_name} 开发环境状态 ===")
        print(f"项目根目录: {self.project_root}")
        print(f"Anki插件目录: {self.anki_addons_dir}")
        print(f"插件安装路径: {self.plugin_dir}")

        if self.plugin_dir.exists():
            dev_marker = self.plugin_dir / ".dev_version"
            if dev_marker.exists():
                print("✓ 开发版插件已安装")
                try:
                    with open(dev_marker, "r", encoding="utf-8") as f:
                        print(f"  {f.read().strip()}")
                except:
                    pass
            else:
                print("⚠ 检测到插件，但非开发版")
        else:
            print("✗ 插件未安装")

        # 检查LiteLLM状态
        self.check_litellm_status()

        print(f"Anki运行状态: {'运行中' if self.check_anki_running() else '未运行'}")
        print(f"日志目录: {self.log_dir}")

    def check_litellm_status(self):
        """检查LiteLLM状态"""
        try:
            import litellm
            version = getattr(litellm, '__version__', 'unknown')
            print(f"✓ LiteLLM: 已安装 (版本: {version})")
        except ImportError:
            print("✗ LiteLLM: 未安装")
            print("  💡 运行 'python setup_litellm.py install' 安装LiteLLM")
        
    def clean_logs(self):
        """清理日志文件"""
        self.log_info("开始清理日志文件")
        
        if not self.log_dir.exists():
            self.log_info("日志目录不存在")
            return
            
        try:
            log_files = list(self.log_dir.glob("*.log"))
            if not log_files:
                self.log_info("没有找到日志文件")
                return
                
            for log_file in log_files:
                # 保留今天的日志
                if datetime.now().strftime("%Y-%m-%d") not in log_file.name:
                    log_file.unlink()
                    self.log_info(f"已删除日志文件: {log_file.name}")
                    
            self.log_info("日志清理完成")
            
        except Exception as e:
            self.log_error(f"清理日志失败: {e}")


def main():
    """主函数"""
    parser = argparse.ArgumentParser(
        description="Anki AI改写卡片插件开发环境安装器",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
使用示例:
  python install_dev.py install           # 安装开发版插件
  python install_dev.py install --silent  # 静默安装（无交互）
  python install_dev.py uninstall         # 卸载插件
  python install_dev.py reload            # 热重载插件
  python install_dev.py reload --silent   # 静默重载（无交互）
  python install_dev.py status            # 查看安装状态
  python install_dev.py clean             # 清理日志文件
        """
    )
    
    parser.add_argument(
        "action",
        choices=["install", "uninstall", "reload", "status", "clean"],
        help="要执行的操作"
    )

    parser.add_argument(
        "-s", "--silent",
        action="store_true",
        help="静默模式，不显示交互式确认"
    )
    
    args = parser.parse_args()
    
    installer = AnkiPluginInstaller()
    
    try:
        if args.action == "install":
            success = installer.install_plugin(silent=args.silent)
            sys.exit(0 if success else 1)
        elif args.action == "uninstall":
            success = installer.uninstall_plugin()
            sys.exit(0 if success else 1)
        elif args.action == "reload":
            success = installer.reload_plugin(silent=args.silent)
            sys.exit(0 if success else 1)
        elif args.action == "status":
            installer.show_status()
        elif args.action == "clean":
            installer.clean_logs()
            
    except KeyboardInterrupt:
        installer.log_info("操作被用户中断")
        sys.exit(1)
    except Exception as e:
        installer.log_error(f"执行失败: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
