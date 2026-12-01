@echo off
cd /d "%~dp0"

REM 用精简 venv 打包，避免 Anaconda/MKL 把体积撑到几百 MB
if not exist ".venv-build\Scripts\pyinstaller.exe" (
  echo 正在创建精简打包环境...
  python -m venv .venv-build
  if errorlevel 1 goto :fail
  ".venv-build\Scripts\python.exe" -m pip install -U pip
  if errorlevel 1 goto :fail
  ".venv-build\Scripts\pip.exe" install matplotlib openpyxl pyinstaller
  if errorlevel 1 goto :fail
)

echo 开始打包...
".venv-build\Scripts\pyinstaller.exe" --noconfirm GymBoy.spec
if errorlevel 1 goto :fail

echo.
echo 完成：dist\GymBoy.exe
for %%I in ("dist\GymBoy.exe") do echo 大小：%%~zI 字节
pause
exit /b 0

:fail
echo 打包失败
pause
exit /b 1
