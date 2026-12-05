# 给 DSH 的自动化安装任务

请你在当前 Windows 本机直接通过终端工具，自动完成 **OpenOntology Builder**（自包含 DSH 插件 `dsh-openontology-builder`）的安装、依赖预热与配置验收。

### 执行红线（必须遵守）
1. **自主执行，不要让用户手工敲命令**：除「GitHub 不通需要用户提供离线 `.tgz` 路径」和「最后由用户重启 `dsh web`」外，全部检测、安装、预热、校验均由你直接执行。
2. **严禁 `git clone` 源码、严禁手动安装 `fastapi`/`uvicorn` 或自建业务目录**：本插件是单文件自包含 `.tgz`，内置 Python wheel、技能与示范模板，由插件自身在启动时自动托管运行。
3. **严禁在你的 Shell 工具里启动前台 `dsh web` 或杀掉当前宿主 `dsh` 进程**：当前对话可能正运行在 `dsh` 中，执行前台 `dsh web` 会阻塞超时，杀进程会中断对话。只需完成安装、预热与 `--dump-config` 验配，最后提示用户重启 `dsh web` 即可。
4. **注意 Windows Shell 差异**：先确认你当前工具是 PowerShell 还是 Git Bash，按对应语法执行；通过 `setx` 写入的环境变量不会立即作用于当前子进程，预热阶段需在当前命令中同步显式传入 `PATH` / `UV_DEFAULT_INDEX`。

---

### 权威参数表
- 插件包名：`dsh-openontology-builder`（v0.1.0）
- 官方在线 `.tgz` 地址：
  https://github.com/guci314/openontology/releases/download/v0.1.0-dsh-plugin/dsh-openontology-builder-0.1.0.tgz
- 安装包 SHA256：`f1c8962919c8a1141485d4cd016c46cdd77abeacaca5790c40d4830c470382b5`
- 引擎默认监听地址：http://127.0.0.1:8765（健康检查：http://127.0.0.1:8765/api/builder/blueprint-view）
- 业务数据持久目录：`%USERPROFILE%\.openontology\ontologies`
- 引擎启动日志：`%USERPROFILE%\.openontology\builder-engine.log`
- 模型 Key 读取顺序：自动复用 `$DSH_HOME\.env`（默认 `%USERPROFILE%\.dsh\.env`）或 `%USERPROFILE%\.openontology\.env`

---

### 自动化执行流程（按序完成）

#### Step 1：探测本机环境与 DSH 目录
执行只读探测：
- 确认 `dsh --version` 可用；
- 确定 `DSH_HOME`（若环境变量 `DSH_HOME` 未设置，则为 `%USERPROFILE%\.dsh`），并检查 `$DSH_HOME/profiles/` 下已有哪些 profile（默认安装到 `web`；若仅有 `desktop` 或用户明确说明用桌面端，请告知或按对应 profile 安装）；
- 检查 `uv --version` 以及 `py -3 --version` / `python --version`（要求 Python ≥ 3.11）。

#### Step 2：准备 `uv`（或确认 Python ≥ 3.11）并配置国内镜像
- **首选 `uv`**（插件会用 `uv run --no-project --python >=3.11` 自动托管 Python 和依赖，零环境冲突）：
  - 若尚未安装 `uv`，执行安装（PowerShell）：
    ```powershell
    powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
    ```
    若 `astral.sh` 不可达，尝试 `winget install --id=astral-sh.uv -e`。
  - 若 `uv` 仍无法安装，只要本机已有 Python ≥ 3.11（且非 Microsoft Store 空壳），可继续——插件首次启动会自动创建 `%USERPROFILE%\.openontology\venv`；若两者皆无，再引导用户安装 Python 3.11/3.12。
- **配置 PyPI 清华镜像（预防首次启动超过 90 秒超时）**：
  - 如在境内网络环境或默认 PyPI 较慢，执行一次持久化设置：
    ```powershell
    setx UV_DEFAULT_INDEX "https://pypi.tuna.tsinghua.edu.cn/simple"
    ```

#### Step 3：安装（或升级）DSH 插件
1. 若 `web` profile 中此前已安装过同名旧版 `dsh-openontology-builder`，先卸载避免命中缓存：
   ```powershell
   dsh plugin --profile web remove dsh-openontology-builder
   ```
   > 放心：卸载插件不会删除 `%USERPROFILE%\.openontology\ontologies` 下的任何业务数据。
2. 执行在线安装：
   ```powershell
   dsh plugin --profile web add https://github.com/guci314/openontology/releases/download/v0.1.0-dsh-plugin/dsh-openontology-builder-0.1.0.tgz
   ```
3. **离线兜底（仅当 GitHub 连接超时/失败时触发）**：
   - 先自动检查 `%USERPROFILE%\Downloads\dsh-openontology-builder-0.1.0.tgz` 是否已存在；若不存在，请向用户索要该离线 `.tgz` 文件的本机绝对路径；
   - 校验文件 SHA256 是否匹配 `f1c8962919c8a1141485d4cd016c46cdd77abeacaca5790c40d4830c470382b5`，确认后用**绝对路径加双引号**执行 `dsh plugin --profile web add "<绝对路径>"`（DSH 拒绝相对路径）。

#### Step 4：验证 Cordis 插件配置合并无冲突
执行：
```powershell
dsh web --dump-config
```
- **通过标准**：命令退出码为 `0`，输出中同时包含 `ui-openontology-builder` 与 `mcp-openontology-builder-bundled`，且无重复插件 ID 或语法报错。

#### Step 5：预热内置 Wheel 依赖缓存（消除首次 90 秒启动超时）
若本机已安装 `uv`，找到已安装的内置 wheel 并提前跑一次导入预热（注意 PowerShell 中用字符串拼接 `${whl}[builder]`，勿直接写 `$whl[builder]`）：
```powershell
$dshHome = if ($env:DSH_HOME) { $env:DSH_HOME } else { Join-Path $env:USERPROFILE ".dsh" }
$env:PATH = "$env:USERPROFILE\.local\bin;$env:USERPROFILE\.cargo\bin;$env:PATH"
$env:UV_DEFAULT_INDEX = "https://pypi.tuna.tsinghua.edu.cn/simple"
$whl = (Get-ChildItem (Join-Path $dshHome "profiles\web\node_modules\dsh-openontology-builder\wheels\open_ontology*.whl") | Select-Object -First 1).FullName
$spec = "${whl}[builder]"
uv run --no-project --python ">=3.11" --with $spec python -c "import open_ontology_builder, fastapi, uvicorn; print('PREWARM_OK')"
```
- **通过标准**：输出 `PREWARM_OK` 且退出码为 `0`。

#### Step 6：检查端口 `8765` 占用情况
- 检查 `http://127.0.0.1:8765/api/builder/blueprint-view` 是否已有响应，或用 `netstat -ano | findstr :8765` 确认端口是否被无关进程占用：
  - 未占用：正常；
  - 已被无关服务占用：在最终汇报中标出占用 PID 提醒用户释放。

---

### 故障自愈速查
- **`uv` 装完找不到命令**：在当前命令里手动把 `%USERPROFILE%\.local\bin` 和 `%USERPROFILE%\.cargo\bin` 拼到 `PATH` 最前面（重启 `dsh web` 后插件自身会自动扫描这些目录）。
- **`uv` 预热报 TLS / 镜像源错误**：尝试去掉 `UV_DEFAULT_INDEX` 用默认 PyPI 重试，或改用阿里源 `https://mirrors.aliyun.com/pypi/simple`。
- **用户重启 `dsh web` 后报告插件未生效 / 引擎报错**：立刻读取 `%USERPROFILE%\.openontology\builder-engine.log` 最后 40 行定位根因，不要盲猜。

---

### 完成后的最终汇报要求
全部验证通过后，用简洁中文向用户汇报：
1. 安装方式（在线链接 / 离线包）、`uv` 与依赖预热结果、`dsh web --dump-config` 验配结果、8765 端口状态；
2. 明确提醒用户：**请重启一次 `dsh web`**（在运行 `dsh web` 的终端按 `Ctrl+C` 停止后再重新执行 `dsh web`）；
3. 重启打开界面后，直接发送：「先带我看看目前有哪些模型和蓝图」，即可看到内置示范模型并开始使用。
