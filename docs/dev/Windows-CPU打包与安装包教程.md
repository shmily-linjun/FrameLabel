# Windows 11 CPU / GPU 打包环境、构建与安装包教程（从零开始）

本文面向第一次打包的人，按顺序执行即可；内容合并自原《Windows-CPU打包与安装包教程》与《打包环境-conda》（环境创建、YAML 路径问题、环境更新与重建）。

最终目标：生成一个 **`Setup.exe` 安装包**。用户双击安装后，程序以文件夹形式
安装到 `%LOCALAPPDATA%\Programs\X-AnyLabeling`，创建快捷方式和卸载项；以后
发布新版本时，客户端可以复用新的 `Setup.exe` 做自动更新。

> 本文命令默认在 **Anaconda Prompt（CMD）** 中执行，并且默认当前目录是仓库
> 根目录。每一条命令输入后按回车。
>
> 如果你用的是 PowerShell：
> - `cd /d 路径` 改成 `Set-Location "路径"`；
> - 执行 exe 或 bash 时，在命令前加 `&`，例如
>   `& "D:\soft\Git\bin\bash.exe" scripts\build_executable.sh win-cpu-installer`。

---

## 0. 最短路径（先看这里）

如果你只要 **CPU 安装包**，并且机器已经装好 Miniconda、Git for Windows、
Inno Setup 6.7.3+，那么在 **Anaconda Prompt** 里依次执行这 5 步即可：

```bat
:: 1. 进入仓库（换成你的实际路径）
cd /d E:\dev-GitHub\X-AnyLabeling-main

:: 2. 激活环境（换成你的环境名）
conda activate xanylabeling-cpu

:: 3. 第一次打包才需要：安装项目依赖和 PyInstaller
python -m pip install -e ".[cpu,dev]"
python -m pip install "pyinstaller==6.22.3"

:: 4. 构建安装包
"D:\soft\Git\bin\bash.exe" scripts\build_executable.sh win-cpu-installer

:: 5. 看产物
dir dist
```

安装包在：

```text
dist\X-AnyLabeling-v<version>-Windows-CPU-Setup.exe
```

后面的第 1～9 章是这些命令的详细解释、检查方法和排错。先按上面 5 步做，
卡住了再查对应章节。

### 0.1 为什么不是 `pyinstaller ./anylabeling/app.py`？

你写的这条命令：

```bat
pyinstaller ./anylabeling/app.py
```

**能启动 PyInstaller，但它不知道这个项目的打包规则**。它只会按 PyInstaller 的
默认行为，把 `app.py` 和它“看得见”的 import 打进去；而 X-AnyLabeling 还需要：

- `anylabeling/configs/*.yaml`：模型列表、自动标注配置；
- `anylabeling/views/labeling/widgets/auto_labeling/auto_labeling.ui`：界面文件；
- `anylabeling/services/auto_labeling/configs/*`：OCR/CLIP/BERT 等运行时数据；
- `anylabeling/resources/translations/*.qm`：中文/英文/日文/韩文翻译；
- ONNX Runtime 的 DLL 收集规则和 DLL 搜索路径 runtime hook；
- 图标、`console=False`、onedir/onefile 模式、版本目录等参数。

这些规则都写在：

```text
packaging/pyinstaller/specs/x-anylabeling-win-cpu.spec
```

所以项目实际使用的是：

```bat
python -m PyInstaller --noconfirm packaging\pyinstaller\specs\x-anylabeling-win-cpu.spec
```

它和 `pyinstaller app.py` 的区别是：**前者会读 spec，按清单把数据、依赖、
运行时 hook 一起打进去；后者不会。**

用错命令的典型结果：

- 可能也能生成一个 exe，但自动标注模型列表为空；
- 界面/翻译/配置缺失；
- ONNX Runtime DLL 找不到；
- 生成的是普通文件夹，不是安装包；
- 没有更新助手和 `build-info.json`，不能自动更新。

### 0.2 安装包其实分三步，不是一条 PyInstaller

```text
第 1 步：PyInstaller 按 spec 生成文件夹
        dist\X-AnyLabeling\X-AnyLabeling.exe
        dist\X-AnyLabeling\<version>\...
                ↓
第 2 步：生成更新助手 + build-info.json
        xanylabeling-updater.exe
        <version>\build-info.json
                ↓
第 3 步：Inno Setup 把文件夹压成安装器
        X-AnyLabeling-v<version>-Windows-CPU-Setup.exe
```

`scripts\build_executable.sh win-cpu-installer` 就是把这三步串起来的一条命令。
它不是“另一套打包方式”，而是替你执行了：

```text
PyInstaller（spec）
  → 更新助手
  → build-info.json
  → Inno Setup（installer.iss）
  → Setup.exe + update-artifact-*.json
```

**如果你只想先要一个能运行的文件夹版**，可以只做第 1 步：

```bat
set X_ANYLABELING_ROOT=%CD%
set X_ANYLABELING_DEVICE=CPU
set X_ANYLABELING_PACKAGE_MODE=onedir
python -m PyInstaller --noconfirm --clean packaging\pyinstaller\specs\x-anylabeling-win-cpu.spec
```

结果：

```text
dist\X-AnyLabeling\X-AnyLabeling.exe
```

这个文件夹版不需要 Inno Setup，适合先验证环境；要做成安装包，再执行第 4 步的
`build_executable.sh win-cpu-installer`。

---

## 1. 先安装构建工具（只装一次）

### 1.1 安装 Miniconda

下载并安装 Miniconda：

<https://docs.anaconda.com/miniconda/>

安装完成后，开始菜单里会有 **Anaconda Prompt**。后面所有命令都在这个窗口里
执行。不要直接双击 `.sh` 或 `.py` 文件。

检查：

```bat
conda --version
```

能输出版本号即可。

### 1.2 安装 Git for Windows

下载并安装：

<https://git-scm.com/download/win>

安装时会同时安装 **Git Bash**。我们需要的是 `bash.exe`，不是图形界面的
Git Bash 窗口。

检查：

```bat
where git
where bash
```

如果 `where bash` 没有输出，去 Git 安装目录找：

```text
C:\Program Files\Git\bin\bash.exe
```

或者你机器上的：

```text
D:\soft\Git\bin\bash.exe
```

后面命令里的 `bash.exe` 路径按你实际安装位置替换。

### 1.3 安装 Inno Setup（生成 Setup.exe 必需）

下载并安装 **Inno Setup 6.7.3 或更高版本**：

<https://jrsoftware.org/isdl.php>

安装时保持默认路径即可。检查：

```bat
where ISCC.exe
```

`ISCC.exe` 是 Inno Setup 的命令行编译器。没有输出也没关系，
`scripts\package_windows.ps1` 还会依次尝试：

```text
C:\Program Files (x86)\Inno Setup 6\ISCC.exe
C:\Program Files\Inno Setup 6\ISCC.exe
%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe
```

如果装在别的位置，把 `ISCC.exe` 所在目录加入 `PATH`，或者设置：

```bat
set "INNO_SETUP_COMPILER=D:\你的路径\Inno Setup 6\ISCC.exe"
```

然后重新执行 `build_executable.sh`；脚本会读取这个变量。

> 只打便携文件夹/单文件 exe 时，不需要 Inno Setup；但本文要打安装包，所以
> 必须安装。

### 1.4 检查工具是否齐全

在 Anaconda Prompt 中执行：

```bat
where conda
where git
where bash
where ISCC.exe
```

每一项都应该输出一个路径。没有输出的项，回到对应小节安装。

---

## 2. 进入仓库根目录

假设仓库在：

```text
E:\dev-GitHub\X-AnyLabeling-main
```

**请把下面命令里的路径换成你电脑上的实际仓库路径**。在 Anaconda Prompt 中执行：

```bat
cd /d E:\dev-GitHub\X-AnyLabeling-main
```

确认自己真的在仓库根目录：

```bat
dir pyproject.toml
dir scripts\build_executable.sh
dir packaging\windows\installer.iss
```

三个文件都能找到，才说明目录正确。后面的 `python -m PyInstaller`、`bash
scripts\...` 都必须在这个目录执行。

> 路径尽量不要太长，也不要包含特殊符号。中文路径通常可以，但为了少踩坑，
> 建议仓库放在 `E:\dev-GitHub\...` 这类简单路径下。

---

## 3. 准备 Conda 环境

### 3.1 使用仓库根目录的环境文件

仓库根目录提供两份环境文件：

| 文件 | 环境名 | 用途 |
|---|---|---|
| [`environment-cpu.yml`](../../environment-cpu.yml) | `xanylabeling-cpu` | 无显卡机器，CPU ONNX Runtime |
| [`environment-gpu.yml`](../../environment-gpu.yml) | `xanylabeling-gpu` | NVIDIA 显卡，默认 CUDA 12.x + cuDNN 9.x |

两份文件都安装 `dev` 依赖，因此包含 `PyInstaller`、`pytest`、`PySide6`（提供 `pyside6-lrelease`）等打包工具。**不要在同一环境中同时装 CPU 和 GPU 的 onnxruntime**。

为便于检查，`environment-cpu.yml` 的 pip 段显式列出 `onnx`、`onnxruntime`，`environment-gpu.yml` 显式列出 `onnx`、`onnxruntime-gpu`；版本约束仍由 `pyproject.toml` 的 `[cpu]` / `[gpu]` extra 决定。

> 环境名说明：仓库 YAML 的默认环境名是 `xanylabeling-cpu` / `xanylabeling-gpu`（没有中间连字符）。如果你本机已有名为 `x-anylabeling-cpu` 的旧环境，可以直接 `conda activate x-anylabeling-cpu`；下文的 `conda activate` 请按你实际的环境名替换。

### 3.2 使用已有环境

例如你已经有一个名为 `x-anylabeling-cpu` 的环境：

```bat
conda activate x-anylabeling-cpu
```

激活成功后，命令行提示符前面通常会出现环境名，例如：

```text
(x-anylabeling-cpu) E:\dev-GitHub\X-AnyLabeling-main>
```

确认当前 Python 是这个环境的：

```bat
python -c "import sys; print(sys.executable)"
```

输出的路径应该包含你的环境目录（例如 `D:\soft\miniconda3\envs\x-anylabeling-cpu\python.exe`）。如果输出的是 base 或其他环境，说明没有激活成功，先不要继续。

### 3.3 最常见的错误：YAML 不在仓库根目录

Conda 在安装 `pip:` 段时，会把 pip 子进程的工作目录设为 **environment.yml 所在目录**（不是终端的当前目录）。所以：

- `environment-*.yml` 必须和 `pyproject.toml` 放在同一个仓库根目录；
- 不能只把 YAML 复制到 `D:\cbg` 再执行，否则 `-e .` 会指向 `D:\cbg`，报：

```text
ERROR: file:///D:/cbg does not appear to be a Python project:
neither 'setup.py' nor 'pyproject.toml' found.
```

如果环境创建在 `Obtaining file:///D:/cbg` 这一步失败，pip 还没有开始安装依赖，所以环境里看不到 `onnxruntime`/`onnxruntime-gpu` 是正常的。必须先解决 YAML 路径问题，再重建环境；不是依赖清单漏写。

正确做法是使用仓库根里的 YAML，路径可以写绝对路径，终端在哪个目录都可以（示例路径 `D:\cbg\X-AnyLabeling-main`，请换成你的实际仓库路径）：

```powershell
# 先确认仓库根有 pyproject.toml
Test-Path D:\cbg\X-AnyLabeling-main\pyproject.toml

# 必须使用仓库根里的 environment-*.yml
conda env create -f D:\cbg\X-AnyLabeling-main\environment-gpu.yml
```

不要使用 `D:\cbg\environment-gpu.yml` 这种复制出来的副本。

如果上一次已经留下不完整的环境，先删除再重来：

```powershell
conda env remove -n xanylabeling-gpu -y
```

也可以在仓库根目录用脚本自动使用正确路径（`-Device` 支持 `cpu` / `gpu`，`-Recreate` 会先删除同名环境）：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_conda_env.ps1 -Device gpu
```

失败后重建：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_conda_env.ps1 -Device gpu -Recreate
```

### 3.4 创建 CPU 环境并验证

在仓库根目录执行：

```powershell
conda env create -f environment-cpu.yml
conda activate xanylabeling-cpu
```

如果不想使用默认环境名，改 `environment-cpu.yml` 里的 `name:` 后再创建。

验证：

```powershell
python -c "import sys, onnxruntime as ort; print(sys.version); print(ort.__version__); print(ort.get_available_providers())"
python -c "import PyInstaller, PyQt6, PySide6; print('build deps ok')"
pyside6-lrelease -version
```

CPU 环境应包含 `CPUExecutionProvider`，不能包含 `CUDAExecutionProvider`；`AzureExecutionProvider` 不是 GPU，不影响 CPU 推理。

### 3.5 创建 GPU 环境并验证

#### GPU 额外前置条件

- NVIDIA 驱动（建议 550 以上，以 ONNX Runtime 文档为准）；
- CUDA 12.x Runtime；
- cuDNN 9.x；
- CUDA/cuDNN 的 `bin` 目录在 `PATH` 中。

先安装好 NVIDIA 驱动、CUDA 12.x Runtime 和 cuDNN 9.x，并确认 `nvidia-smi` 可用，然后在仓库根目录执行：

```powershell
conda env create -f environment-gpu.yml
conda activate xanylabeling-gpu
```

验证：

```powershell
python -c "import onnxruntime as ort; print(ort.__version__); print(ort.get_available_providers())"
```

应至少包含 `CUDAExecutionProvider`。如果只有 `CPUExecutionProvider`，依次检查：

```powershell
where.exe nvidia-smi
where.exe cudart64_12.dll
where.exe cudnn64_9.dll
pip show onnxruntime-gpu
pip show onnxruntime
```

- `pip show onnxruntime` 如果存在，说明混装了 CPU 版；卸载后重装：
  ```powershell
  pip uninstall -y onnxruntime onnxruntime-gpu
  pip install -e ".[gpu,dev]"
  ```
- `cudart64_12.dll` / `cudnn64_9.dll` 找不到时，把 CUDA/cuDNN 的 `bin` 加入 `PATH`，重新打开终端再验证。

#### CUDA 13 或 11

`environment-gpu.yml` 默认使用 `[gpu]`（CUDA 12.x）。如果目标机是 CUDA 13.x 或 11.x，修改该文件中的 pip 行后**重建环境**：

```yaml
# CUDA 13.x
- -e .[gpu-cu13,dev]

# CUDA 11.x
- -e .[gpu-cu11,dev]
```

三个 extra 互斥，不要叠加安装。

### 3.6 安装项目本体和打包工具

在仓库根目录，且已经激活环境后：

```bat
python -m pip install -e ".[cpu,dev]"
python -m pip install "pyinstaller==6.22.3"
```

GPU 环境把第一行换成：

```bat
python -m pip install -e ".[gpu,dev]"
```

说明：

- `-e .` 是 editable 安装，后面改代码不用重新安装；
- `[cpu,dev]` 会安装 CPU 版 ONNX Runtime、PyQt6、PySide6、PyInstaller 等；
- `[gpu,dev]` 会安装 GPU 版 ONNX Runtime 和同样的构建工具；
- 如果环境已经由 `environment-*.yml` 创建，依赖和 `dev` 已安装，可以只按本文验证过的版本补装 PyInstaller；
- `pyinstaller==6.22.3` 是本文验证过的版本；如果你已经安装了别的 6.x 版本，也可以先继续，但遇到构建差异时优先回到这个版本。

### 3.7 更新与重建环境

项目依赖变化后，在仓库根目录更新环境：

```powershell
conda activate xanylabeling-cpu
conda env update -f environment-cpu.yml --prune
```

彻底重建（推荐，避免残留 CPU/GPU onnxruntime）：

```powershell
conda deactivate
conda env remove -n xanylabeling-cpu
conda env create -f environment-cpu.yml
```

GPU 环境同理，把环境名和文件名换成 `xanylabeling-gpu` / `environment-gpu.yml`。如果 `conda env create` 的 pip 阶段没有在仓库根目录执行，`-e .` 会指向错误目录；进入仓库根目录后手动补一次：

```powershell
conda activate xanylabeling-cpu
python -m pip install -e ".[cpu,dev]"
```

### 3.8 环境文件为什么没有锁死所有版本

`environment-cpu.yml` / `environment-gpu.yml` 跟随 `pyproject.toml` 的下界，便于不同机器上解析到兼容的新版本；真正发布前建议记录一次实际版本：

```powershell
python -m pip freeze > temporary/requirements-build-cpu.txt
```

如果目标机需要完全可复现的构建，可把该文件作为约束使用；不要把它提交成项目依赖清单，避免把本机 CUDA/驱动相关包带进其他机器。

---

## 4. 打包前检查环境

### 4.1 检查 Python 和常用包

在仓库根目录执行：

```bat
python -c "import sys; print(sys.executable); print(sys.version)"
python -m PyInstaller --version
python -c "import PyQt6, PySide6; print('PyQt6/PySide6 ok')"
python -c "from PyQt6 import QtWebEngineWidgets; print('QtWebEngine ok')"
python -c "import cv2, numpy, scipy, shapely, lap, PIL, qimage2ndarray; print('runtime deps ok')"
pyside6-lrelease -version
```

期望：

- `sys.executable` 指向当前 conda 环境的 Python；
- `PyInstaller` 输出版本号（例如 `6.22.3`）；
- QtWebEngine、OpenCV、NumPy、SciPy、Shapely、`lap` 都能导入；
- `pyside6-lrelease` 能输出版本。

### 4.2 检查 CPU 版 ONNX Runtime

```bat
python -c "import onnxruntime as ort; p = ort.get_available_providers(); print(p); assert 'CPUExecutionProvider' in p; assert 'CUDAExecutionProvider' not in p"
```

期望输出类似：

```text
['AzureExecutionProvider', 'CPUExecutionProvider']
```

要求：

- 必须包含 `CPUExecutionProvider`；
- 不能包含 `CUDAExecutionProvider`；
- `AzureExecutionProvider` 不是 GPU，不影响 CPU 推理；
- 不要同时安装 `onnxruntime` 和 `onnxruntime-gpu`。

如果输出里有 `CUDAExecutionProvider`，卸载后按 CPU 版重装：

```bat
python -m pip uninstall -y onnxruntime onnxruntime-gpu
python -m pip install -e ".[cpu,dev]"
```

### 4.3 检查 GPU 版 ONNX Runtime

```bat
python -c "import onnxruntime as ort; p = ort.get_available_providers(); print(p); assert 'CUDAExecutionProvider' in p"
python -m pip show onnxruntime-gpu
python -m pip show onnxruntime
```

要求：

- 包含 `CUDAExecutionProvider`；
- 有 `onnxruntime-gpu`；
- 不应有 CPU 版 `onnxruntime`；
- `nvidia-smi` 可用；
- CUDA 12 还要能找到 `cudart64_12.dll` 和 `cudnn64_9.dll`。

检查：

```bat
where nvidia-smi
where cudart64_12.dll
where cudnn64_9.dll
```

如果只有 CPU provider：

1. 检查 NVIDIA 驱动是否安装；
2. 检查 CUDA/cuDNN 的 `bin` 是否在 `PATH`；
3. 检查是否混装了 CPU/GPU 两个 `onnxruntime`；
4. CUDA 11/13 要使用对应的依赖和 `X_ANYLABELING_VARIANT`。

### 4.4 检查 Inno Setup 和 Git Bash

```bat
where ISCC.exe
where bash
```

- `ISCC.exe`：Inno Setup 编译器；没有就安装 Inno Setup 6.7.3+；
- `bash`：Git Bash；没有就用 `D:\soft\Git\bin\bash.exe` 的完整路径。

---

## 5. 构建安装包 `Setup.exe`（重点）

### 5.1 先确认目录和终端

打开 **Anaconda Prompt**，执行：

```bat
cd /d E:\dev-GitHub\X-AnyLabeling-main
conda activate xanylabeling-cpu
```

然后确认：

```bat
python -c "import sys; print(sys.executable)"
dir scripts\build_executable.sh
```

输出必须指向当前 conda 环境，且 `build_executable.sh` 存在。

### 5.2 CPU 安装包：一条命令

先看一眼当前版本号（后面产物名会用到）：

```bat
findstr /C:"__version__" anylabeling\app_info.py
```

然后仍在仓库根目录，执行：

```bat
"D:\soft\Git\bin\bash.exe" scripts\build_executable.sh win-cpu-installer
```

如果你的 `bash.exe` 已经在 `PATH` 中，也可以：

```bat
bash scripts\build_executable.sh win-cpu-installer
```

> 不要双击 `build_executable.sh`；必须在终端里执行，并且让它继承当前 conda
> 环境的 `PATH`，否则脚本找不到 `python` / `pyinstaller`。

### 5.3 这条命令内部做了什么

`build_executable.sh win-cpu-installer` 不是只跑一条 PyInstaller，它按顺序做：

1. **构建 onedir 文件夹**

   脚本设置：

   ```text
   X_ANYLABELING_PACKAGE_MODE=onedir
   X_ANYLABELING_DEVICE=CPU
   ```

   然后执行：

   ```text
   pyinstaller --noconfirm packaging/pyinstaller/specs/x-anylabeling-win-cpu.spec
   ```

   结果：

   ```text
   dist\X-AnyLabeling\X-AnyLabeling.exe
   dist\X-AnyLabeling\<version>\...
   ```

   其中 `<version>` 是 `anylabeling/app_info.py` 里的版本号；依赖和 Python
   运行库在版本目录里，程序启动时不需要解压到 `%TEMP%`。

2. **构建更新助手**

   脚本执行：

   ```text
   pyinstaller --onefile --noupx ... anylabeling/services/updates/installer.py
   ```

   得到：

   ```text
   build\updater-dist\xanylabeling-updater.exe
   ```

   然后复制到：

   ```text
   dist\X-AnyLabeling\<version>\xanylabeling-updater.exe
   ```

3. **写入 build-info.json**

   `scripts/package_updates.py prepare` 在版本目录里写：

   ```text
   dist\X-AnyLabeling\<version>\build-info.json
   ```

   里面记录版本、平台、架构、CPU/GPU 变体、更新公钥和 feed 地址。

4. **调用 Inno Setup 生成 Setup.exe**

   脚本调用：

   ```text
   powershell.exe -File scripts/package_windows.ps1 -Variant CPU
   ```

   `package_windows.ps1` 再调用：

   ```text
   ISCC.exe /DAppVersion=<实际版本号> /DVariant=CPU ...
     packaging\windows\installer.iss
   ```

   `package_windows.ps1` 会自动从 `anylabeling/app_info.py` 读取实际版本号，
   不需要你手动填。

   产物：

   ```text
   dist\X-AnyLabeling-v<version>-Windows-CPU-Setup.exe
   ```

5. **生成更新清单素材**

   `scripts/package_updates.py package` 生成：

   ```text
   dist\update-artifact-Windows-x86_64-CPU.json
   dist\X-AnyLabeling-v<version>-Windows-CPU-Setup.exe.sha256
   ```

   这些文件用于后续发布和自动更新。

### 5.4 GPU 安装包

先设置变体，再执行同一个脚本。CMD：

```bat
set X_ANYLABELING_VARIANT=CUDA12
"D:\soft\Git\bin\bash.exe" scripts\build_executable.sh win-gpu-installer
```

CUDA 11 / 13：

```bat
set X_ANYLABELING_VARIANT=CUDA11
"D:\soft\Git\bin\bash.exe" scripts\build_executable.sh win-gpu-installer
```

```bat
set X_ANYLABELING_VARIANT=CUDA13
"D:\soft\Git\bin\bash.exe" scripts\build_executable.sh win-gpu-installer
```

PowerShell：

```powershell
$env:X_ANYLABELING_VARIANT = "CUDA12"
& "D:\soft\Git\bin\bash.exe" scripts/build_executable.sh win-gpu-installer
```

### 5.5 检查构建结果

在仓库根目录执行：

```bat
dir dist
dir dist\X-AnyLabeling
```

你应该看到类似：

```text
dist\X-AnyLabeling-v<version>-Windows-CPU-Setup.exe
dist\X-AnyLabeling-v<version>-Windows-CPU-Setup.exe.sha256
dist\X-AnyLabeling\X-AnyLabeling.exe
dist\update-artifact-Windows-x86_64-CPU.json
```

`<version>` 是实际版本号。安装包旁边已经由脚本生成了 `.sha256` 文件，不需要
自己再算；发布时把这个 `.sha256` 一起上传即可。

### 5.6 安装并验证

1. 双击：

   ```text
   dist\X-AnyLabeling-v<version>-Windows-CPU-Setup.exe
   ```

2. 安装完成后，默认目录：

   ```text
   %LOCALAPPDATA%\Programs\X-AnyLabeling
   ```

3. 启动程序，打开图片，跑一次自动标注。

4. 检查安装目录：

   ```text
   %LOCALAPPDATA%\Programs\X-AnyLabeling\X-AnyLabeling.exe
   %LOCALAPPDATA%\Programs\X-AnyLabeling\<version>\build-info.json
   %LOCALAPPDATA%\Programs\X-AnyLabeling\<version>\xanylabeling-updater.exe
   ```

5. 在“设置 → 应用 → 已安装的应用”里能看到卸载项。

6. 卸载后，安装目录和快捷方式应被清理；配置和模型缓存按应用设计保留。

### 5.7 如果只想先构建文件夹版

不生成安装包，只构建 onedir 文件夹：

```bat
set X_ANYLABELING_ROOT=%CD%
set X_ANYLABELING_DEVICE=CPU
set X_ANYLABELING_PACKAGE_MODE=onedir

python -m PyInstaller --noconfirm --clean packaging\pyinstaller\specs\x-anylabeling-win-cpu.spec
```

结果：

```text
dist\X-AnyLabeling\X-AnyLabeling.exe
```

把整个 `dist\X-AnyLabeling` 文件夹复制到目标机即可运行。这个步骤也是安装包
构建的第一步，适合先验证环境。

### 5.8 如果只想要单文件 exe

```bat
set X_ANYLABELING_ROOT=%CD%
set X_ANYLABELING_DEVICE=CPU
set X_ANYLABELING_PACKAGE_MODE=

python -m PyInstaller --noconfirm --clean packaging\pyinstaller\specs\x-anylabeling-win-cpu.spec
```

结果：

```text
dist\X-AnyLabeling-v<version>-CPU.exe
```

单文件版每次启动都要解压约 900 MB 到 `%TEMP%`，冷启动明显更慢；需要自动更新
和更快的启动时，优先用安装包或 onedir。

### 5.9 用脚本直接构建单文件 exe（CPU / GPU）

在 Git Bash 中、仓库根目录执行：

```bash
# CPU 单文件 exe
bash scripts/build_executable.sh win-cpu

# GPU 单文件 exe
bash scripts/build_executable.sh win-gpu
```

输出在 `dist/`，例如：

```text
dist/X-AnyLabeling-v<version>-CPU.exe
dist/X-AnyLabeling-v<version>-GPU.exe
```

需要安装包时：

```bash
# 需要 Inno Setup 6.7.3+
bash scripts/build_executable.sh win-cpu-installer
bash scripts/build_executable.sh win-gpu-installer
```

GPU 安装包默认按 `CUDA12` 打包；CUDA 13 使用：

```bash
X_ANYLABELING_VARIANT=CUDA13 bash scripts/build_executable.sh win-gpu-installer
```

> **GPU exe 不是完全绿色包**：当前 PyInstaller 规格收集 ONNX Runtime 的 Provider DLL，但 CUDA/cuDNN 运行库仍需目标机安装，或由你自行把对应 DLL 一并分发。只追求“复制即可运行”时，优先用 CPU 版 exe。

---

## 6. 自动更新：复用已发布的 `Setup.exe`

这一节可以先跳过；只有你要发布自动更新时才需要。

### 6.1 更新原理

1. 应用读取安装目录里的 `build-info.json`；
2. 下载并校验签名后的 `update-manifest.json`；
3. 发现新版本后，下载发布页上的 **`Setup.exe`**；
4. 用 `/UPDATESTAGE=1` 把安装器静默展开到临时 staging 目录；
5. 校验 staging 里的版本、`build-info.json` 和 exe；
6. 替换当前版本目录并重启；
7. 升级失败时用安装器备份回滚。

更新器复用的是发布页的 `Setup.exe`，不需要额外的 `Update.zip`。

### 6.2 构建时配置公钥和 feed

只有配置了公钥，`build-info.json` 才会启用自动更新。下面命令里的中文是占位
说明，实际执行时换成你的值（不要把“你的公钥”原样留着）：

```bat
set "X_ANYLABELING_UPDATE_PUBLIC_KEY=你的公钥"
set "X_ANYLABELING_UPDATE_FEED_URL=https://你的域名/updates/"
```

生成/签名发布清单时还需要私钥：

```bat
set "X_ANYLABELING_UPDATE_SIGNING_KEY=你的私钥"
```

如果发布在自己的 fork 仓库，还要让下载地址指向你的仓库：

```bat
set "GITHUB_REPOSITORY=shmily-linjun/FrameLabel"
```

或者直接指定 release 下载前缀（把 `4.3.2+fork.89` 换成你的实际版本）：

```bat
set "X_ANYLABELING_RELEASE_BASE_URL=https://github.com/shmily-linjun/FrameLabel/releases/download/v4.3.2+fork.89/"
```

不设置时，默认地址会指向上游 `CVHub520/X-AnyLabeling`，你的 fork 客户端会
下载不到自己的更新包。

### 6.3 生成更新清单

发布时，`dist` 中需要有 `Setup.exe` 和对应的 `update-artifact-*.json`。先设置
版本变量（改成 `anylabeling/app_info.py` 里的实际版本）：

```bat
set "VERSION=4.3.2+fork.89"
```

然后生成并签名清单：

```bat
python scripts\package_updates.py manifest --directory dist --version "%VERSION%" --notes CHANGELOG-fork.md --expected "Windows-x86_64-CPU"
```

执行前设置 `X_ANYLABELING_UPDATE_SIGNING_KEY`。生成：

```text
dist\update-manifest.json
```

如果这次同时发布 GPU 版，`--expected` 要把对应变体也列上，例如：

```bat
--expected "Windows-x86_64-CPU" "Windows-x86_64-CUDA12"
```

发布页至少上传：

```text
X-AnyLabeling-v<version>-Windows-CPU-Setup.exe
update-artifact-Windows-x86_64-CPU.json
update-manifest.json
```

GitHub Actions 对应变量：

| 名称 | 类型 | 用途 |
|---|---|---|
| `UPDATE_SIGNING_KEY` | Secret | 签发更新清单的私钥 |
| `UPDATE_PUBLIC_KEY` | Variable | 构建时嵌入 `build-info.json` 的公钥 |
| `UPDATE_FEED_URL` | Variable | 更新清单 HTTPS 地址 |
| `AUTO_UPDATE_ENABLED` | Variable | 验证安装/更新流程后设为 `true` |

---

## 7. 目标机要求

### 7.1 CPU 安装包

| 要求 | 说明 |
|---|---|
| Windows 11 x64 | 安装包按 x64 构建；ARM64 未验证 |
| 普通用户权限 | 安装到 `%LOCALAPPDATA%`，不需要管理员 |
| Visual C++ 2015-2022 x64 | 通常已安装；缺 `VCRUNTIME140.dll`/`MSVCP140.dll` 时安装 `VC_redist.x64.exe` |
| 磁盘 | 安装目录约 1 GB 级；模型另算 |
| 网络或预置模型 | 模型权重不在安装包里 |

CPU 版不需要：Python、conda、CUDA、cuDNN、PyTorch、手动安装 onnxruntime。

### 7.2 GPU 安装包

额外需要：

- NVIDIA 驱动；
- 对应版本 CUDA Runtime；
- 对应版本 cuDNN；
- CUDA/cuDNN 的 `bin` 在 `PATH` 中。

GPU 安装包不是完全绿色包；CUDA/cuDNN 运行库仍由目标机提供，除非你自行
把对应 DLL 一并分发。

### 7.3 模型权重

默认目录：

```text
%USERPROFILE%\xanylabeling_data\models\<模型名>\<模型文件>
```

首次使用自动标注会下载；离线部署时把整个 `xanylabeling_data\models` 复制到
目标机，或在设置里配置 `model_directory`。

---

## 8. 常见错误

### 8.1 `ISCC.exe` 找不到 / `Inno Setup 6.7.3+ was not found`

安装 Inno Setup 6.7.3+（<https://jrsoftware.org/isdl.php>），重新打开终端，
然后：

```bat
where ISCC.exe
```

如果装了但不在 `PATH`，`package_windows.ps1` 会自动尝试：

```text
C:\Program Files (x86)\Inno Setup 6\ISCC.exe
C:\Program Files\Inno Setup 6\ISCC.exe
%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe
```

也可以手动指定：

```bat
set "INNO_SETUP_COMPILER=D:\你的路径\Inno Setup 6\ISCC.exe"
```

如果 PyInstaller/更新助手已经构建成功（`build-info.json` 和
`xanylabeling-updater.exe` 已存在），只补生成安装包可以运行：

```bat
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\package_windows.ps1 -Variant CPU

python scripts\package_updates.py package --bundle dist\X-AnyLabeling --artifact dist\X-AnyLabeling-v4.3.2+fork.89-Windows-CPU-Setup.exe --output dist
```

不需要重新跑完整的 PyInstaller。

### 8.2 `bash` 不是内部或外部命令

Git Bash 没装或没在 PATH：

```bat
where bash
```

没有就使用完整路径：

```bat
"D:\soft\Git\bin\bash.exe" scripts\build_executable.sh win-cpu-installer
```

### 8.3 `No module named PyInstaller`

说明当前 `python` 不是打包环境：

```bat
python -c "import sys; print(sys.executable)"
python -m pip install -e ".[cpu,dev]"
python -m pip install "pyinstaller==6.22.3"
```

### 8.4 CPU/GPU onnxruntime 混装

```bat
python -m pip uninstall -y onnxruntime onnxruntime-gpu
```

CPU：

```bat
python -m pip install -e ".[cpu,dev]"
```

GPU：

```bat
python -m pip install -e ".[gpu,dev]"
```

### 8.5 GPU 版只有 CPUExecutionProvider

依次检查：

```bat
where nvidia-smi
where cudart64_12.dll
where cudnn64_9.dll
python -m pip show onnxruntime-gpu
python -m pip show onnxruntime
```

- 有 `onnxruntime` 说明混装，卸载后重装；
- 找不到 DLL，检查驱动、CUDA Runtime、cuDNN 和 `PATH`；
- CUDA 11/13 要用对应的 `set X_ANYLABELING_VARIANT=...`。

### 8.6 安装包生成成功但自动更新不生效

检查：

- 构建时是否设置了 `X_ANYLABELING_UPDATE_PUBLIC_KEY`；
- 发布页是否有 `update-manifest.json` 和对应 `update-artifact-*.json`；
- 清单版本是否高于当前版本；
- 签名是否与公钥匹配；
- 是否设置了正确的 `GITHUB_REPOSITORY` 或 `X_ANYLABELING_RELEASE_BASE_URL`；
- 目标机是否能访问 HTTPS feed。

### 8.7 单文件版报临时目录错误

单文件版需要可写 `%TEMP%`。检查：

```bat
echo %TEMP%
echo %TMP%
```

必要时设置专用目录：

```bat
mkdir D:\XAL-Temp
icacls D:\XAL-Temp /grant %USERNAME%:(OI)(CI)F
set TEMP=D:\XAL-Temp
set TMP=D:\XAL-Temp
```

安装包/onedir 版启动时不需要把整个应用解压到 `%TEMP%`，遇到这类问题优先
改用安装包。

### 8.8 构建时报 `Could not create temporary directory!`，或 exe 目录出现 `tmp*` 空文件夹

这是 `%TEMP%`/`%TMP%` 指向了不存在、不可写、或当前终端继承的受限临时目录。
PyInstaller 的 onefile 更新助手、以及应用里用到 `tempfile` 的代码会退回到
当前目录，于是 `dist\X-AnyLabeling` 下出现 `tmp225bo87b` 这类空文件夹。

构建脚本 `scripts\build_executable.sh` 已把构建期的 `TEMP`/`TMP` 指到
`build\tmp`，但**运行 exe 的终端**仍然需要正确的 `%TEMP%`。在运行/构建前
执行：

```bat
set "TEMP=%LOCALAPPDATA%\Temp"
set "TMP=%TEMP%"
```

确认目录存在且可写：

```bat
if not exist "%TEMP%" mkdir "%TEMP%"
dir "%TEMP%"
```

然后重新打开终端/重新启动 exe。`tmp*` 空文件夹可以删除：

```bat
rmdir /s /q dist\X-AnyLabeling\tmp225bo87b
```

不要删除 `dist\X-AnyLabeling` 里的版本目录（例如 `4.3.2+fork.89`）和
`X-AnyLabeling.exe`。

如果希望永久修改用户环境变量：

```bat
setx TEMP "%LOCALAPPDATA%\Temp"
setx TMP "%LOCALAPPDATA%\Temp"
```

`setx` 只影响新开的终端/新启动的进程；已经打开的 Anaconda Prompt 需要重开。

### 8.9 打开已有数据集提示“无法打开数据库”

如果目标目录里已经存在 `xanylabeling.db`，程序不会重新创建，而是打开它。
SQLite 打开读写库时会尝试在**同一目录**创建 `xanylabeling.db-wal` /
`xanylabeling.db-shm`，因此目录必须可写；仅有数据库文件可读是不够的。

排查：

1. 关闭所有 `X-AnyLabeling.exe`（包括之前卡住的实例）：
   ```bat
   taskkill /IM X-AnyLabeling.exe /F
   ```
2. 在**普通 CMD/资源管理器**（不要用受限的沙箱/代理终端）里测试目录写权限：
   ```bat
   echo test > "E:\project\dataset\20261130-材料纹\images\.write_test"
   del "E:\project\dataset\20261130-材料纹\images\.write_test"
   ```
   如果这里就“拒绝访问”，是 Windows 权限/只读目录问题，不是打包问题。
3. 确认数据库文件没有被其他实例占用；确认 `xanylabeling.db` 及同目录
   `-wal` / `-shm` 不是只读属性。
4. 仍无法打开时，先备份数据库，再让程序按“无库目录”重建：
   ```bat
   ren "E:\project\dataset\20261130-材料纹\images\xanylabeling.db" xanylabeling.db.bak
   ```
   注意：重建只会从 JSON 标注导入；目录里只有 `.txt` 时不会自动转成数据库标注。

---

## 9. 一页速查（CPU 安装包）

```bat
:: 1. 打开 Anaconda Prompt，进入仓库
cd /d E:\dev-GitHub\X-AnyLabeling-main

:: 2. 激活环境
conda activate xanylabeling-cpu

:: 3. 安装项目和打包工具
python -m pip install -e ".[cpu,dev]"
python -m pip install "pyinstaller==6.22.3"

:: 4. 检查 CPU 推理后端
python -c "import onnxruntime as ort; p=ort.get_available_providers(); print(p); assert 'CPUExecutionProvider' in p and 'CUDAExecutionProvider' not in p"

:: 5. 检查 Inno Setup
where ISCC.exe

:: 6. 构建安装包
"D:\soft\Git\bin\bash.exe" scripts\build_executable.sh win-cpu-installer

:: 7. 检查产物
dir dist
```

安装包：

```text
dist\X-AnyLabeling-v<version>-Windows-CPU-Setup.exe
```

安装后的程序：

```text
%LOCALAPPDATA%\Programs\X-AnyLabeling\X-AnyLabeling.exe
```
