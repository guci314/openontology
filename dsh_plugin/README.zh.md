# OpenOntology Builder（DSH 自包含插件）

无需拉取源码、无需手动起服务。安装后，使用一条 `dsh web` 命令即可启用完整的对话式业务建模工作台（业务蓝图交互图、业务台账、对外接待柜台、`ontology-builder` 技能与自动托管的 Python 引擎）。

---

## 一、Windows 用户 1 分钟安装与启动

### 1. 前置准备（一次性）

1. 已安装 **DeepSeek Harness（DSH）** 桌面端或命令行 `dsh`。
2. 确保有 **uv**（最省心，会自动拉取 Python 3.11+ 与依赖）或本机已安装 **Python 3.11+**：
   - **安装 `uv`（PowerShell 管理员或普通终端执行一行即可）**：
     ```powershell
     powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
     ```
     装完后重新打开一次 PowerShell。

### 2. 安装插件（一次性）

把拿到的安装包 `dsh-openontology-builder-0.1.0.tgz` 放到任意本地目录（例如 `C:\Downloads\dsh-openontology-builder-0.1.0.tgz`），在 PowerShell 中执行：

```powershell
dsh plugin --profile web add C:\Downloads\dsh-openontology-builder-0.1.0.tgz
```

> 若使用 **DSH 官方桌面端**，可在应用内「插件」页选择本地路径安装（支持 `.tgz` 压缩包绝对路径）。

### 3. 日常启动（永远只需 1 条命令）

```powershell
dsh web
```

首次启动会自动完成 Python 运行时准备并预置两套干净的示范业务模板（`customer_repair_settlement` 与 `equipment_maintenance_core`），随后在浏览器中直接说：
- **“先带我看看目前有哪些模型和蓝图”** 或
- **“帮我新建一个门店设备巡检管理系统”**

---

## 二、macOS / Linux 安装命令

```bash
dsh plugin --profile web add /path/to/dsh-openontology-builder-0.1.0.tgz
dsh web
```

---

## 三、数据目录与排障日志

- **你的业务模型与台账数据目录**（完全本地持久化）：
  - Windows：`%USERPROFILE%\.openontology\ontologies`
  - macOS / Linux：`~/.openontology/ontologies`
- **后台引擎启动日志**：
  - Windows：`%USERPROFILE%\.openontology\builder-engine.log`
  - macOS / Linux：`~/.openontology/builder-engine.log`
- **模型 API Key**：自动复用 `$DSH_HOME\.env`（如 `%USERPROFILE%\.dsh\.env`）或 `%USERPROFILE%\.openontology\.env`。

> 如果你是本地源码开发者，仍可继续使用仓库脚本 `oo-builder`；插件在检测到现有引擎或显式 `mcp-openontology-builder` 配置时会自动复用并让位，互不冲突。
