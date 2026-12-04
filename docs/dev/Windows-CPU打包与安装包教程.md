# Windows 11 CPU / GPU 打包与安装包教程

本文说明如何把 X-AnyLabeling 构建成 Windows 11 x64 可用的发布产物：

- **安装包 `Setup.exe`（推荐）**：运行后解包为文件夹，创建开始菜单/桌面快捷方式和卸载项，并支持项目内置的自动更新流程；
- **便携文件夹（onedir）**：不安装，复制文件夹即可运行，启动快；
- **单文件 exe（onefile）**：一个文件，但每次启动都要解压，冷启动明显更慢。

本文只描述构建流程和环境自检方法，不是某一台机器的检查报告。实际版本、包版本和构建结果以你执行时的输出为准。

---

## 1. 适用范围与前置条件

### 1.1 目标平台

| 项目 | 要求 |
|---|---|
| 操作系统 | Windows 10/11 x64（发布目标建议 Windows 11 x64） |
| 构建机架构 | x64；ARM64 未验证 |
| 安装包安装位置 | 默认 `%LOCALAPPDATA%\Programs\X-AnyLabeling`（按用户安装，不要求管理员） |
| 运行目标机 | 不需要 Python/conda；CPU 版不需要 CUDA |

### 1.2 构建机工具

| 工具 | 用途 | 备注 |
|---|---|---|
| Miniconda/Anaconda | 隔离 Python 环境 | 推荐 Python 3.12 |
| Git for Windows | 克隆仓库、提供 Git Bash | 安装包脚本需要 Bash |
| PyInstaller | 生成 onedir/onefile 和更新助手 | 建议固定在项目验证过的版本 |
| PySide6 | 提供 `pyside6-lrelease` | 只在编译翻译时需要 |
| Inno Setup 6.7.3+ | 生成 `Setup.exe` | 只打单文件/便携版时不需要 |
| 网络 | 下载 Python 包、模型等 | 构建依赖需联网 |

GPU 构建还需要：

- NVIDIA 驱动；
- 对应版本的 CUDA Runtime；
- 对应版本的 cuDNN；
- `onnxruntime-gpu`（不能和 CPU 版 `onnxruntime` 混装）。

---

## 2. 准备构建环境

### 2.1 创建或选择环境

CPU：

```powershell
conda env create -f environment-cpu.yml
conda activate xanylabeling-cpu
```

GPU（默认 CUDA 12.x）：

```powershell
conda env create -f environment-gpu.yml
conda activate xanylabeling-gpu
```

说明：

- `environment-cpu.yml` / `environment-gpu.yml` 必须和 `pyproject.toml` 放在仓库根目录；Conda 执行 pip 阶段时会把 YAML 所在目录当作工作目录。
- 如果使用已有环境，也可以直接激活它；后续命令中的 `python` 必须指向该环境。
- 仓库文档里的环境名是 `xanylabeling-cpu` / `xanylabeling-gpu`（无中间连字符）；如果你自建的环境名不同，按实际名称激活即可。
- CUDA 11/13 需要把 YAML 中的 `-e .[gpu,dev]` 改成 `.[gpu-cu11,dev]` / `.[gpu-cu13,dev]`，并重建环境。

### 2.2 安装项目与打包工具

在仓库根目录执行：

```powershell
# CPU
python -m pip install -e ".[cpu,dev]"

# GPU（CUDA 12）
python -m pip install -e ".[gpu,dev]"
```

`[cpu,dev]` / `[gpu,dev]` 会安装 PyInstaller、PySide6、pytest 等构建/测试工具。为了可复现，建议再固定一次 PyInstaller：

```powershell
python -m pip install "pyinstaller==6.22.3"
```

不要在同一环境同时安装：

```text
onnxruntime
onnxruntime-gpu
```

CPU 版只需要 `onnxruntime`；GPU 版只需要 `onnxruntime-gpu`。

---

## 3. 环境自检

打包前先确认“环境里的 Python、推理后端、打包工具、Inno Setup”都指向正确位置。

### 3.1 通用检查

```powershell
python -c "import sys; print(sys.executable); print(sys.version)"
python -m PyInstaller --version
python -c "import PyQt6, PySide6; print('PyQt6/PySide6 ok')"
python -c "from PyQt6 import QtWebEngineWidgets; print('QtWebEngine ok')"
python -c "import cv2, numpy, scipy, shapely, lap, PIL, qimage2ndarray; print('runtime deps ok')"
pyside6-lrelease -version
```

期望：

- `sys.executable` 指向当前 conda 环境的 `python.exe`，不是 base 或其他环境；
- `PyInstaller` 有版本输出；
- `pyside6-lrelease` 可执行（用于编译 `.qm`）；
- `QtWebEngineWidgets`、OpenCV、NumPy、SciPy、Shapely、`lap` 等运行时可导入。

### 3.2 CPU 版检查

```powershell
python -c "import onnxruntime as ort; p = ort.get_available_providers(); print(p); assert 'CPUExecutionProvider' in p; assert 'CUDAExecutionProvider' not in p"
python -c "import onnx, numpy; print('onnx', onnx.__version__); print('numpy', numpy.__version__)"
```

要求：

- 必须包含 `CPUExecutionProvider`；
- 不应包含 `CUDAExecutionProvider`（出现了说明环境里混入了 GPU 版 ONNX Runtime）；
- `AzureExecutionProvider` 不是 GPU，不影响本地 CPU 推理；
- `lapx` 的发行包名是 `lapx`，Python 导入名是 `lap`，用 `import lap` 检查。

如果发现 CUDA provider：

```powershell
python -m pip uninstall -y onnxruntime onnxruntime-gpu
python -m pip install -e ".[cpu,dev]"
```

### 3.3 GPU 版检查

```powershell
python -c "import onnxruntime as ort; p = ort.get_available_providers(); print(p); assert 'CUDAExecutionProvider' in p"
python -m pip show onnxruntime-gpu
python -m pip show onnxruntime
```

要求：

- providers 中包含 `CUDAExecutionProvider`；
- 存在 `onnxruntime-gpu`，且不应存在 `onnxruntime`；
- `nvidia-smi` 可用；
- CUDA 12 还要能找到 `cudart64_12.dll` / `cudnn64_9.dll`（CUDA 11/13 对应文件名不同）。

检查：

```powershell
where.exe nvidia-smi
where.exe cudart64_12.dll
where.exe cudnn64_9.dll
```

如果只有 CPU provider，先检查 CUDA/cuDNN 的 `bin` 是否在 `PATH`，再检查是否混装了 CPU/GPU 两个 `onnxruntime`。

### 3.4 安装包构建工具检查

```powershell
where.exe ISCC.exe
& "D:\soft\Git\bin\bash.exe" --version
```

说明：

- `ISCC.exe` 是 Inno Setup 的命令行编译器；`package_windows.ps1` 会优先从 `PATH` 查找，找不到时再查 `%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe`。
- 安装包构建脚本是 Bash 脚本；Windows 上使用 Git Bash 的 `bash.exe`。如果 `bash` 不在 `PATH`，可以用完整路径调用。
- 只打单文件/便携版时不需要 Inno Setup。

---

## 4. 构建安装包 `Setup.exe`（推荐）

安装包使用 **PyInstaller onedir + Inno Setup**：

1. PyInstaller 先构建 `dist\X-AnyLabeling\` 文件夹（含 `X-AnyLabeling.exe`、依赖、版本目录和更新助手）；
2. Inno Setup 把该文件夹压成 `Setup.exe`；
3. 用户运行 `Setup.exe` 后，文件被解包到 `%LOCALAPPDATA%\Programs\X-AnyLabeling`，并创建快捷方式/卸载项。

### 4.1 CPU 安装包

在仓库根目录，用 Git Bash 执行：

```bash
bash scripts/build_executable.sh win-cpu-installer
```

如果 `bash` 不在 `PATH`：

```powershell
& "D:\soft\Git\bin\bash.exe" scripts/build_executable.sh win-cpu-installer
```

### 4.2 GPU 安装包

```bash
# CUDA 12（默认）
X_ANYLABELING_VARIANT=CUDA12 bash scripts/build_executable.sh win-gpu-installer

# CUDA 11 / CUDA 13
X_ANYLABELING_VARIANT=CUDA11 bash scripts/build_executable.sh win-gpu-installer
X_ANYLABELING_VARIANT=CUDA13 bash scripts/build_executable.sh win-gpu-installer
```

### 4.3 产物

在 `dist\` 下会生成类似：

```text
X-AnyLabeling-v<version>-Windows-CPU-Setup.exe
X-AnyLabeling-v<version>-Windows-CPU-Setup.exe.sha256
update-artifact-Windows-x86_64-CPU.json
X-AnyLabeling\                    # 未压缩的 onedir 文件夹
```

GPU 版的变体名是 `CUDA11` / `CUDA12` / `CUDA13`。安装包文件名中的 `<version>` 来自 `anylabeling/app_info.py`。

### 4.4 安装包做了什么

- 按用户安装到 `%LOCALAPPDATA%\Programs\X-AnyLabeling`，不需要管理员权限；
- 创建开始菜单项、可选桌面快捷方式、卸载项；
- 应用文件按版本目录组织，`build-info.json` 记录版本/平台/架构/变体/更新公钥；
- 包含 `xanylabeling-updater.exe`，供自动更新使用；
- 升级时备份当前版本目录，安装失败可回滚；成功后清理旧版本目录。

> 安装包不是“单文件运行”：`Setup.exe` 本身是压缩的安装器，安装完成后程序以文件夹形式运行。这正是启动速度和自动更新所需要的形态。

---

## 5. 自动更新：复用已发布的 `Setup.exe`

项目内置的更新流程不是重新生成一个“更新包”，而是**复用发布页上的 `Setup.exe`**。

### 5.1 更新流程

1. 应用启动后读取 `build-info.json`，检查签名后的 `update-manifest.json`；
2. 如果发现更新版本，下载对应平台的 `Setup.exe`；
3. 用 `/UPDATESTAGE=1` 把安装器静默展开到临时 staging 目录；
4. 校验 staging 中的 `build-info.json`、版本号、可执行文件；
5. 替换当前版本目录并重启应用；
6. 安装器升级失败时从 `.setup-backup` 回滚。

### 5.2 构建时需要的更新配置

只有配置了更新公钥，构建出的 `build-info.json` 才会启用自动更新：

```powershell
$env:X_ANYLABELING_UPDATE_PUBLIC_KEY = "<base64 Ed25519 public key>"
$env:X_ANYLABELING_UPDATE_FEED_URL = "https://example.com/updates/"
```

生成/签名发布清单时还需要私钥：

```powershell
$env:X_ANYLABELING_UPDATE_SIGNING_KEY = "<base64 Ed25519 private key>"
```

GitHub Actions 对应配置：

| 名称 | 类型 | 用途 |
|---|---|---|
| `UPDATE_SIGNING_KEY` | Secret | 签名发布清单的私钥 |
| `UPDATE_PUBLIC_KEY` | Variable | 构建时嵌入 `build-info.json` 的公钥 |
| `UPDATE_FEED_URL` | Variable | 更新清单的 HTTPS 地址，可选 |
| `AUTO_UPDATE_ENABLED` | Variable | 在安装/更新流程验证通过后设为 `true` |

说明：

- 没有配置公钥时，安装包仍可正常安装和运行，但不会自动更新；
- 更新 URL 必须是 HTTPS；
- 发布清单使用 Ed25519 签名，更新器会校验签名；
- 变体标识（`Windows-x86_64-CPU`、`Windows-x86_64-CUDA12` 等）必须与发布产物一致，不能混用；
- 更新签名不替代 Windows 代码签名；正式发布建议对 `Setup.exe` 做代码签名，减少 SmartScreen 拦截。

如果发布在 fork 仓库，而不是上游 `CVHub520/X-AnyLabeling`，还要让
`package_updates.py` 生成正确的 artifact 下载地址：

```powershell
# 方式一：告诉脚本当前仓库
$env:GITHUB_REPOSITORY = "shmily-linjun/FrameLabel"

# 方式二：直接指定 release 下载前缀（优先级更高）
$env:X_ANYLABELING_RELEASE_BASE_URL = "https://github.com/shmily-linjun/FrameLabel/releases/download/v<version>/"
```

否则 `update-artifact-*.json` 里的 URL 会指向上游仓库，自动更新会下载不到你的
fork 发布包。`X_ANYLABELING_UPDATE_FEED_URL` 同理，指向你自己的
`update-manifest.json`。

### 5.3 发布时需要上传什么

至少包括：

```text
X-AnyLabeling-v<version>-Windows-CPU-Setup.exe
update-artifact-Windows-x86_64-CPU.json
update-manifest.json
```

以及对应 GPU 变体的安装包和 artifact 描述。更新器只下载 `Setup.exe`，不需要额外的 `Update.zip`。

发布清单用 `scripts/package_updates.py manifest` 生成并签名（GitHub Actions 发布流程会调用同一脚本）：

```powershell
python scripts/package_updates.py manifest `
  --directory dist `
  --version "<version>" `
  --notes CHANGELOG-fork.md `
  --expected "Windows-x86_64-CPU"
```

执行前设置 `X_ANYLABELING_UPDATE_SIGNING_KEY`，并确保 `dist` 中有对应的
`update-artifact-*.json` 和 `Setup.exe`。

---

## 6. 可选：便携文件夹 / 单文件 exe

### 6.1 便携文件夹（onedir）

```powershell
$env:X_ANYLABELING_ROOT = (Get-Location).Path
$env:X_ANYLABELING_DEVICE = "CPU"
$env:X_ANYLABELING_PACKAGE_MODE = "onedir"

python -m PyInstaller --noconfirm --clean `
  packaging\pyinstaller\specs\x-anylabeling-win-cpu.spec
```

产物：

```text
dist\X-AnyLabeling\X-AnyLabeling.exe
```

把整个 `dist\X-AnyLabeling` 文件夹复制到目标机即可运行。启动不需要解压，通常比单文件快。

### 6.2 单文件 exe（onefile）

```powershell
$env:X_ANYLABELING_ROOT = (Get-Location).Path
$env:X_ANYLABELING_DEVICE = "CPU"
$env:X_ANYLABELING_PACKAGE_MODE = $null

python -m PyInstaller --noconfirm --clean `
  packaging\pyinstaller\specs\x-anylabeling-win-cpu.spec
```

产物：

```text
dist\X-AnyLabeling-v<version>-CPU.exe
```

单文件版的代价：

- 每次启动都要把约 900 MB 级的内容解压到 `%TEMP%`，冷启动明显慢；
- `%TEMP%` 必须可写，且需要足够磁盘空间；
- 杀毒软件实时扫描会进一步拖慢；
- `QSplashScreen` 只能覆盖 Python/Qt 启动后的阶段，不能覆盖解压段；如果必须单文件，优先考虑 PyInstaller 的 bootloader splash，而不是只加 Qt splash。

---

## 7. 安装包验证清单

在有 GUI 的 Windows 11 机器上：

1. 安装 `Setup.exe`，确认安装目录、开始菜单、桌面快捷方式和卸载项；
2. 启动应用，打开图片，跑一次自动标注；
3. 检查 `%LOCALAPPDATA%\Programs\X-AnyLabeling` 下的 `build-info.json`、版本目录、`xanylabeling-updater.exe`；
4. 安装旧版本，再用新版本 `Setup.exe` 覆盖安装，确认旧版本目录被清理、配置/模型保留；
5. 卸载，确认程序目录和快捷方式被清理，用户数据（模型、配置）按预期保留；
6. 如果启用自动更新：构造一个更高版本的签名清单，确认应用能下载 `Setup.exe`、staging、替换并重启；再模拟失败，确认回滚；
7. CPU 版在无 NVIDIA 驱动的机器上验证只使用 `CPUExecutionProvider`。

---

## 8. 目标机要求

### 8.1 CPU 安装包

| 要求 | 说明 |
|---|---|
| Windows 11 x64 | 安装包按 x64 构建；ARM64 未验证 |
| 普通用户权限 | 安装到 `%LOCALAPPDATA%`，不需要管理员 |
| Visual C++ 2015-2022 x64 | 通常已安装；若提示缺 `VCRUNTIME140.dll`/`MSVCP140.dll`，安装 `VC_redist.x64.exe` |
| 磁盘 | 安装目录约 1 GB 级；额外空间用于配置/模型 |
| 网络或预置模型 | 自动标注模型权重不打进安装包 |

CPU 版**不需要**：Python、conda、CUDA、cuDNN、PyTorch、onnxruntime 的手动安装。

### 8.2 GPU 安装包

额外需要：

- NVIDIA 驱动；
- 对应版本 CUDA Runtime；
- 对应版本 cuDNN；
- CUDA/cuDNN 的 `bin` 在 `PATH` 中。

GPU 安装包不是“复制即用”的完全绿色包；CUDA/cuDNN 运行库仍由目标机提供，除非你自行把对应 DLL 一并分发。

### 8.3 模型权重

模型权重不在安装包内，默认目录：

```text
%USERPROFILE%\xanylabeling_data\models\<模型名>\<模型文件>
```

首次使用自动标注时下载；离线部署可把整个 `xanylabeling_data\models` 目录复制到目标机，或在设置里配置 `model_directory`。

---

## 9. 常见问题

### 9.1 `ISCC.exe` 找不到

安装 Inno Setup 6.7.3 或更高版本，并确认：

```powershell
where.exe ISCC.exe
```

`package_windows.ps1` 也会尝试 `%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe`。如果安装在其他位置，把 `ISCC.exe` 加入 `PATH` 或使用脚本中的默认路径。

### 9.2 `bash` 不是命令

安装 Git for Windows 后，使用：

```powershell
& "D:\soft\Git\bin\bash.exe" scripts/build_executable.sh win-cpu-installer
```

或把 Git 的 `bin` 加入 `PATH`。

### 9.3 `No module named PyInstaller`

说明当前 `python` 不是安装了打包工具的环境：

```powershell
python -c "import sys; print(sys.executable)"
python -m pip install -e ".[cpu,dev]"
python -m pip install "pyinstaller==6.22.3"
```

### 9.4 CPU/GPU onnxruntime 混装

```powershell
python -m pip uninstall -y onnxruntime onnxruntime-gpu
# CPU
python -m pip install -e ".[cpu,dev]"
# 或 GPU
python -m pip install -e ".[gpu,dev]"
```

### 9.5 GPU 版只有 CPUExecutionProvider

依次检查：

```powershell
where.exe nvidia-smi
where.exe cudart64_12.dll
where.exe cudnn64_9.dll
python -m pip show onnxruntime-gpu
python -m pip show onnxruntime
```

- 有 `onnxruntime` 说明混装，卸载后重装；
- 找不到 CUDA/cuDNN DLL，检查驱动、CUDA Runtime、cuDNN 和 `PATH`；
- CUDA 11/13 要使用对应 `X_ANYLABELING_VARIANT` 构建。

### 9.6 安装包安装成功但自动更新不生效

- 构建时是否设置了 `X_ANYLABELING_UPDATE_PUBLIC_KEY`；
- 发布页是否有 `update-manifest.json` 和对应 `update-artifact-*.json`；
- 清单版本是否高于当前版本；
- 清单签名是否与公钥匹配；
- 更新 URL 是否 HTTPS、目标机是否能访问；
- 变体标识是否一致。

### 9.7 单文件版启动报临时目录错误

单文件版需要可写的 `%TEMP%`。检查：

```powershell
cmd /c "echo TEMP=%TEMP% & echo TMP=%TMP%"
```

必要时设置一个专用可写目录：

```powershell
$t = "D:\XAL-Temp"
New-Item -ItemType Directory -Force -Path $t
icacls $t /grant "$($env:USERNAME):(OI)(CI)F"
$env:TEMP = $t
$env:TMP = $t
```

安装包/onedir 版不需要每次解压到 `%TEMP%`，遇到这类问题优先改用安装包。

---

## 10. 最短流程（CPU 安装包）

```powershell
# 1. 激活环境
conda activate xanylabeling-cpu
Set-Location "E:\path\to\X-AnyLabeling-main"

# 2. 安装项目与打包工具
python -m pip install -e ".[cpu,dev]"
python -m pip install "pyinstaller==6.22.3"

# 3. 自检
python -c "import onnxruntime as ort; p=ort.get_available_providers(); print(p); assert 'CPUExecutionProvider' in p and 'CUDAExecutionProvider' not in p"
python -m PyInstaller --version
where.exe ISCC.exe

# 4. 构建安装包
& "D:\soft\Git\bin\bash.exe" scripts/build_executable.sh win-cpu-installer

# 5. 安装测试
# 运行 dist\X-AnyLabeling-v<version>-Windows-CPU-Setup.exe
```
