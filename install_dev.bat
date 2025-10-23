@echo off
REM Anki AI改写卡片插件 - Windows开发环境安装脚本
REM 版本: 1.0.0
REM 作者: 项目开发团队

setlocal enabledelayedexpansion

REM 设置变量
set PLUGIN_NAME=ai_english_reading_optimizer
set PLUGIN_DISPLAY_NAME=AI改写卡片插件
set VERSION=1.0.0-dev
set PROJECT_ROOT=%~dp0
set ANKI_ADDONS_DIR=%APPDATA%\Anki2\addons21
set PLUGIN_DIR=%ANKI_ADDONS_DIR%\%PLUGIN_NAME%
set LOG_DIR=%PROJECT_ROOT%user_files\logs

REM 创建日志目录
if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"

REM 设置日志文件
for /f "tokens=2 delims==" %%a in ('wmic OS Get localdatetime /value') do set "dt=%%a"
set "YY=%dt:~2,2%" & set "YYYY=%dt:~0,4%" & set "MM=%dt:~4,2%" & set "DD=%dt:~6,2%"
set "HH=%dt:~8,2%" & set "Min=%dt:~10,2%" & set "Sec=%dt:~12,2%"
set "LOG_FILE=%LOG_DIR%\install_%YYYY%-%MM%-%DD%.log"

REM 显示帮助信息
if "%1"=="" goto :show_help
if "%1"=="help" goto :show_help
if "%1"=="-h" goto :show_help
if "%1"=="--help" goto :show_help

REM 执行对应操作
if "%1"=="install" goto :install
if "%1"=="uninstall" goto :uninstall
if "%1"=="reload" goto :reload
if "%1"=="status" goto :status
if "%1"=="clean" goto :clean

echo 错误: 未知的操作 "%1"
goto :show_help

:show_help
echo.
echo %PLUGIN_DISPLAY_NAME% - Windows开发环境安装脚本
echo.
echo 使用方法:
echo   install_dev.bat install    - 安装开发版插件
echo   install_dev.bat uninstall  - 卸载插件
echo   install_dev.bat reload     - 热重载插件
echo   install_dev.bat status     - 查看安装状态
echo   install_dev.bat clean      - 清理日志文件
echo   install_dev.bat help       - 显示此帮助信息
echo.
goto :end

:install
echo 开始安装%PLUGIN_DISPLAY_NAME%（开发版）...
call :log_info "开始安装%PLUGIN_DISPLAY_NAME%（开发版）"

REM 检查Anki插件目录
if not exist "%ANKI_ADDONS_DIR%" (
    call :log_error "Anki插件目录不存在: %ANKI_ADDONS_DIR%"
    echo 错误: Anki插件目录不存在，请确保Anki已正确安装
    goto :end
)

REM 检查Anki是否运行
tasklist /FI "IMAGENAME eq anki.exe" 2>NUL | find /I /N "anki.exe">NUL
if "%ERRORLEVEL%"=="0" (
    call :log_warning "检测到Anki正在运行"
    echo 警告: 检测到Anki正在运行，建议关闭Anki后重新安装
    set /p "continue=是否继续安装？(y/N): "
    if /i not "!continue!"=="y" (
        call :log_info "安装已取消"
        echo 安装已取消
        goto :end
    )
)

REM 删除现有插件
if exist "%PLUGIN_DIR%" (
    call :log_info "删除现有插件"
    rmdir /s /q "%PLUGIN_DIR%" 2>nul
)

REM 创建插件目录
mkdir "%PLUGIN_DIR%" 2>nul

REM 复制文件
echo 复制插件文件...
copy "%PROJECT_ROOT%__init__.py" "%PLUGIN_DIR%\" >nul 2>&1
if exist "%PROJECT_ROOT%config.json" copy "%PROJECT_ROOT%config.json" "%PLUGIN_DIR%\" >nul 2>&1
if exist "%PROJECT_ROOT%config.md" copy "%PROJECT_ROOT%config.md" "%PLUGIN_DIR%\" >nul 2>&1
if exist "%PROJECT_ROOT%README.md" copy "%PROJECT_ROOT%README.md" "%PLUGIN_DIR%\" >nul 2>&1

REM 复制目录
if exist "%PROJECT_ROOT%ui" xcopy "%PROJECT_ROOT%ui" "%PLUGIN_DIR%\ui\" /E /I /Q >nul
if exist "%PROJECT_ROOT%core" xcopy "%PROJECT_ROOT%core" "%PLUGIN_DIR%\core\" /E /I /Q >nul
if exist "%PROJECT_ROOT%utils" xcopy "%PROJECT_ROOT%utils" "%PLUGIN_DIR%\utils\" /E /I /Q >nul
if exist "%PROJECT_ROOT%user_files" xcopy "%PROJECT_ROOT%user_files" "%PLUGIN_DIR%\user_files\" /E /I /Q >nul

REM 创建开发版标记
echo 开发版本 > "%PLUGIN_DIR%\.dev_version"
echo 版本: %VERSION% >> "%PLUGIN_DIR%\.dev_version"
echo 安装时间: %YYYY%-%MM%-%DD% %HH%:%Min%:%Sec% >> "%PLUGIN_DIR%\.dev_version"

call :log_info "插件安装完成: %PLUGIN_DIR%"
echo ✓ 插件安装完成
echo ✓ 请重启Anki以加载插件
goto :end

:uninstall
echo 开始卸载%PLUGIN_DISPLAY_NAME%...
call :log_info "开始卸载%PLUGIN_DISPLAY_NAME%"

if not exist "%PLUGIN_DIR%" (
    call :log_warning "插件未安装"
    echo 警告: 插件未安装
    goto :end
)

REM 检查是否为开发版
if not exist "%PLUGIN_DIR%\.dev_version" (
    call :log_warning "检测到非开发版插件，请手动卸载"
    echo 警告: 检测到非开发版插件，请手动卸载
    goto :end
)

rmdir /s /q "%PLUGIN_DIR%" 2>nul
call :log_info "插件卸载完成"
echo ✓ 插件卸载完成
echo ✓ 请重启Anki以完全移除插件
goto :end

:reload
echo 执行插件热重载...
call :log_info "执行插件热重载"

if not exist "%PLUGIN_DIR%" (
    call :log_error "插件未安装，无法重载"
    echo 错误: 插件未安装，无法重载
    goto :end
)

REM 重新安装
goto :install

:status
echo.
echo === %PLUGIN_DISPLAY_NAME% 开发环境状态 ===
echo 项目根目录: %PROJECT_ROOT%
echo Anki插件目录: %ANKI_ADDONS_DIR%
echo 插件安装路径: %PLUGIN_DIR%

if exist "%PLUGIN_DIR%" (
    if exist "%PLUGIN_DIR%\.dev_version" (
        echo ✓ 开发版插件已安装
        type "%PLUGIN_DIR%\.dev_version" 2>nul | findstr /v "^$"
    ) else (
        echo ⚠ 检测到插件，但非开发版
    )
) else (
    echo ✗ 插件未安装
)

tasklist /FI "IMAGENAME eq anki.exe" 2>NUL | find /I /N "anki.exe">NUL
if "%ERRORLEVEL%"=="0" (
    echo Anki运行状态: 运行中
) else (
    echo Anki运行状态: 未运行
)

echo 日志目录: %LOG_DIR%
echo.
goto :end

:clean
echo 开始清理日志文件...
call :log_info "开始清理日志文件"

if not exist "%LOG_DIR%" (
    echo 日志目录不存在
    goto :end
)

set "TODAY=%YYYY%-%MM%-%DD%"
set "CLEANED=0"

for %%f in ("%LOG_DIR%\*.log") do (
    set "FILENAME=%%~nf"
    echo !FILENAME! | findstr /C:"%TODAY%" >nul
    if errorlevel 1 (
        del "%%f" 2>nul
        if not errorlevel 1 (
            call :log_info "已删除日志文件: %%~nxf"
            echo ✓ 已删除: %%~nxf
            set /a CLEANED+=1
        )
    )
)

if %CLEANED%==0 (
    echo 没有找到需要清理的日志文件
) else (
    echo ✓ 清理完成，共删除 %CLEANED% 个日志文件
)
goto :end

:log_info
echo [%time%] INFO: %~1 >> "%LOG_FILE%"
goto :eof

:log_warning
echo [%time%] WARNING: %~1 >> "%LOG_FILE%"
goto :eof

:log_error
echo [%time%] ERROR: %~1 >> "%LOG_FILE%"
goto :eof

:end
pause
