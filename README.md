# Gym Boy

本地健身训练记录与分析工具（Python + Tkinter）。数据存在本机 SQLite，不依赖网络。

功能概览：训练记录、训练计划、历史查询、身体数据、图表分析；支持导出与本地备份。

## 环境要求

- **Python** 3.10+（建议 3.11 / 3.12）
- **操作系统**：Windows / macOS / Linux（带 Tk 的图形桌面）
- **依赖**（见 `requirements.txt`）：
  - `matplotlib`
  - `openpyxl`

Tkinter 一般随 Python 安装；若启动报缺少 `_tkinter`，请安装带 Tcl/Tk 的 Python，或在 macOS 上通过 Homebrew 安装对应 `python-tk`。

Windows 一键打包脚本需要系统 `python` 能创建 venv；打包产物为 `dist/GymBoy.exe`（仅 Windows）。

## 安装与运行

```bash
git clone git@github.com:TomatoQt/gym-boy.git
cd gym-boy

python -m venv .venv

# Windows
.venv\Scripts\activate
# macOS / Linux
# source .venv/bin/activate

pip install -r requirements.txt
python main.py
```

常用启动方式：

| 方式 | 说明 |
|------|------|
| `python main.py` | 正常启动；首次可选择数据目录 |
| `python main.py --demo` | 使用独立演示数据库，不影响正式数据 |
| 双击 `启动.bat` | Windows 下用 `pythonw` 无控制台窗口启动 |

训练数据默认不在仓库中（`data/`、`*.db`、`config.json` 已忽略）。请自行选择本机数据目录存放数据库。

## 测试

单元测试（无需图形界面）：

```bash
python -m unittest tests.test_core -v
# 或
python tests/test_core.py -v
```

界面冒烟测试（会弹出窗口并截图到 `tests/screenshots/`）：

```bash
pip install pillow
python tests/gui_smoke.py
```

截图目录已加入 `.gitignore`，不会提交到仓库。

## 打包（Windows）

推荐直接运行仓库里的脚本（会创建精简的 `.venv-build`，避免把 Anaconda 等大型环境打进 exe）：

```bat
打包.bat
```

成功后输出：`dist\GymBoy.exe`。

手动等价步骤：

```bat
python -m venv .venv-build
.venv-build\Scripts\pip install -U pip
.venv-build\Scripts\pip install matplotlib openpyxl pyinstaller
.venv-build\Scripts\pyinstaller --noconfirm GymBoy.spec
```

`dist/`、`build/`、`.venv-build/` 均已忽略，请勿把二进制产物提交进仓库。

## 项目结构（简要）

```
main.py              # 入口
gym_boy/             # 核心逻辑与 UI
tests/               # 单元测试与 GUI 冒烟测试
requirements.txt     # 运行依赖
GymBoy.spec          # PyInstaller 配置
启动.bat / 打包.bat  # Windows 便捷脚本
```

## 许可证

个人项目，未指定开源许可证前请勿默认视为可任意再分发。
