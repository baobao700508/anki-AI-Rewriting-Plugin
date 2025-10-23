#!/bin/bash
# Anki AI改写卡片插件 - macOS/Linux开发环境安装脚本
# 版本: 1.0.0
# 作者: 项目开发团队

set -e  # 遇到错误立即退出

# 设置变量
PLUGIN_NAME="ai_english_reading_optimizer"
PLUGIN_DISPLAY_NAME="AI改写卡片插件"
VERSION="1.0.0-dev"
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# 检测操作系统并设置Anki插件目录
if [[ "$OSTYPE" == "darwin"* ]]; then
    # macOS
    ANKI_ADDONS_DIR="$HOME/Library/Application Support/Anki2/addons21"
else
    # Linux
    ANKI_ADDONS_DIR="$HOME/.local/share/Anki2/addons21"
fi

PLUGIN_DIR="$ANKI_ADDONS_DIR/$PLUGIN_NAME"
LOG_DIR="$PROJECT_ROOT/user_files/logs"

# 创建日志目录
mkdir -p "$LOG_DIR"

# 设置日志文件
TODAY=$(date +%Y-%m-%d)
LOG_FILE="$LOG_DIR/install_$TODAY.log"

# 日志函数
log_info() {
    local message="$1"
    local timestamp=$(date +%H:%M:%S)
    echo "✓ $message"
    echo "[$timestamp] INFO: $message" >> "$LOG_FILE"
}

log_warning() {
    local message="$1"
    local timestamp=$(date +%H:%M:%S)
    echo "⚠ $message"
    echo "[$timestamp] WARNING: $message" >> "$LOG_FILE"
}

log_error() {
    local message="$1"
    local timestamp=$(date +%H:%M:%S)
    echo "✗ $message"
    echo "[$timestamp] ERROR: $message" >> "$LOG_FILE"
}

# 显示帮助信息
show_help() {
    cat << EOF

$PLUGIN_DISPLAY_NAME - macOS/Linux开发环境安装脚本

使用方法:
  ./install_dev.sh install    - 安装开发版插件
  ./install_dev.sh uninstall  - 卸载插件
  ./install_dev.sh reload     - 热重载插件
  ./install_dev.sh status     - 查看安装状态
  ./install_dev.sh clean      - 清理日志文件
  ./install_dev.sh help       - 显示此帮助信息

EOF
}

# 检查Anki是否运行
check_anki_running() {
    if pgrep -f "anki" > /dev/null 2>&1; then
        return 0  # 运行中
    else
        return 1  # 未运行
    fi
}

# 安装插件
install_plugin() {
    log_info "开始安装$PLUGIN_DISPLAY_NAME（开发版）"
    
    # 检查Anki插件目录
    if [[ ! -d "$ANKI_ADDONS_DIR" ]]; then
        log_error "Anki插件目录不存在: $ANKI_ADDONS_DIR"
        echo "请确保Anki已正确安装并至少运行过一次"
        exit 1
    fi
    
    # 检查Anki是否运行
    if check_anki_running; then
        log_warning "检测到Anki正在运行，建议关闭Anki后重新安装"
        read -p "是否继续安装？(y/N): " -n 1 -r
        echo
        if [[ ! $REPLY =~ ^[Yy]$ ]]; then
            log_info "安装已取消"
            exit 0
        fi
    fi

    # 删除现有插件
    if [[ -d "$PLUGIN_DIR" ]]; then
        log_info "删除现有插件"
        rm -rf "$PLUGIN_DIR"
    fi

    # 创建插件目录
    mkdir -p "$PLUGIN_DIR"
    
    # 复制文件
    log_info "复制插件文件..."
    
    # 复制主要文件
    for file in "__init__.py" "config.json" "config.md" "README.md"; do
        if [[ -f "$PROJECT_ROOT/$file" ]]; then
            cp "$PROJECT_ROOT/$file" "$PLUGIN_DIR/"
            log_info "已复制文件: $file"
        else
            log_warning "源文件不存在: $file"
        fi
    done
    
    # 复制目录
    for dir in "ui" "core" "utils" "user_files"; do
        if [[ -d "$PROJECT_ROOT/$dir" ]]; then
            cp -r "$PROJECT_ROOT/$dir" "$PLUGIN_DIR/"
            log_info "已复制目录: $dir"
        else
            log_warning "源目录不存在: $dir"
        fi
    done
    
    # 创建开发版标记文件
    cat > "$PLUGIN_DIR/.dev_version" << EOF
开发版本
版本: $VERSION
安装时间: $(date)
EOF
    
    log_info "插件安装完成: $PLUGIN_DIR"
    log_info "请重启Anki以加载插件"
}

# 卸载插件
uninstall_plugin() {
    log_info "开始卸载$PLUGIN_DISPLAY_NAME"
    
    if [[ ! -d "$PLUGIN_DIR" ]]; then
        log_warning "插件未安装"
        return 0
    fi
    
    # 检查是否为开发版
    if [[ ! -f "$PLUGIN_DIR/.dev_version" ]]; then
        log_warning "检测到非开发版插件，请手动卸载"
        return 1
    fi
    
    rm -rf "$PLUGIN_DIR"
    log_info "插件卸载完成"
    log_info "请重启Anki以完全移除插件"
}

# 热重载插件
reload_plugin() {
    log_info "执行插件热重载"
    
    if [[ ! -d "$PLUGIN_DIR" ]]; then
        log_error "插件未安装，无法重载"
        return 1
    fi
    
    # 重新安装
    install_plugin
}

# 显示状态
show_status() {
    cat << EOF

=== $PLUGIN_DISPLAY_NAME 开发环境状态 ===
项目根目录: $PROJECT_ROOT
Anki插件目录: $ANKI_ADDONS_DIR
插件安装路径: $PLUGIN_DIR

EOF
    
    if [[ -d "$PLUGIN_DIR" ]]; then
        if [[ -f "$PLUGIN_DIR/.dev_version" ]]; then
            echo "✓ 开发版插件已安装"
            cat "$PLUGIN_DIR/.dev_version" | sed 's/^/  /'
        else
            echo "⚠ 检测到插件，但非开发版"
        fi
    else
        echo "✗ 插件未安装"
    fi
    
    if check_anki_running; then
        echo "Anki运行状态: 运行中"
    else
        echo "Anki运行状态: 未运行"
    fi
    
    echo "日志目录: $LOG_DIR"
    echo
}

# 清理日志文件
clean_logs() {
    log_info "开始清理日志文件"
    
    if [[ ! -d "$LOG_DIR" ]]; then
        echo "日志目录不存在"
        return 0
    fi
    
    local cleaned=0
    local today=$(date +%Y-%m-%d)
    
    for log_file in "$LOG_DIR"/*.log; do
        if [[ -f "$log_file" ]]; then
            local filename=$(basename "$log_file")
            # 保留今天的日志
            if [[ "$filename" != *"$today"* ]]; then
                rm "$log_file"
                log_info "已删除日志文件: $filename"
                ((cleaned++))
            fi
        fi
    done
    
    if [[ $cleaned -eq 0 ]]; then
        echo "没有找到需要清理的日志文件"
    else
        echo "✓ 清理完成，共删除 $cleaned 个日志文件"
    fi
}

# 主函数
main() {
    case "${1:-}" in
        "install")
            install_plugin
            ;;
        "uninstall")
            uninstall_plugin
            ;;
        "reload")
            reload_plugin
            ;;
        "status")
            show_status
            ;;
        "clean")
            clean_logs
            ;;
        "help"|"-h"|"--help"|"")
            show_help
            ;;
        *)
            echo "错误: 未知的操作 '$1'"
            show_help
            exit 1
            ;;
    esac
}

# 错误处理
trap 'log_error "脚本执行被中断"; exit 1' INT TERM

# 执行主函数
main "$@"
