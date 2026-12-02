# OpenOntology Agent 协作宪章（AGENTS.md）

本文件是 **OpenOntology** 仓库的顶层项目级规则，对所有在本仓库内进行架构设计、代码实现、重构、评测与文档维护的 AI Agent 持续生效。任何方案、代码与评审判断都必须对齐以下三大北极星目标及对应工程红线。

---

## 一、OpenOntology 的三大终极目标与工程红线

主干架构为 **Agent → Ontology → Tool**（业务纯洁性是**依赖边界**，不是词汇禁令）。所有设计取舍均以以下三大目标为最高准则：

### 目标 1：MDA（Model-Driven Architecture · 模型即 PIM，运行时即 PSM）

> 兑现模型驱动架构的工程理想：业务本体（`OntologySpec` / `OverlayBuilder`）是平台无关、可直接执行的 **PIM**；`OntologyRuntime`、`OntologyStore` SPI、切面与运行壳构成可替换的 **PSM**。模型只写一次，底层存储与传输壳按需替换，不靠代码生成器往复魔改。

**硬性工程准绳：**
- **技术不污染业务（Gate 1）**：纯 M1 领域本体声明模块严禁导入 `OntologyRuntime`、数据库驱动（`sqlite3` / `psycopg`）、网络/HTTP、OS/文件系统或外部系统 SDK，只依赖 `pydantic`、`open_ontology.spec` / `overlay` / `blueprint` / `inbox` 及允许的父本体。
- **M1 与供应商不污染 M2（Gate 2 / Gate 3 / Gate 4）**：`open_ontology/` 严守跨领域通用元模型（OMG MOF M2）定位，严禁反向导入 `examples/`、严禁夹带具体行业实体或供应商标识（如 `odoo`、`bottlecrm`、`feishu`、`lark`、`salesforce`、`erpnext`），必须随时能跑通完全虚构领域的盲测。
- **M1/M2 类与类型描述符双层分离**：
  - `OntologyObject`（保留直指兼容别名 `ObjectType = OntologyObject`，严禁分叉空子类）是 M0/M1 Pydantic 实例载体基类；**业务领域 M1 对象优先继承 M1 原型并用 `@spec.object_type(...)` 登记**（纯独立域或元数据模型才直接继承 `OntologyObject`）。
  - 所有类型级元语义（主键、标题、抽象标记、FSM、`ObjectProperty` 关系、安全标签、脱敏与字段主权等）按 `OntologySpec` 隔离编译为不可变 M2 **`ObjectTypeDef`**，严禁原地改写共享 Python 类 `__dict__`（`OverlayBuilder` 通过 `ObjectTypeDef.evolve` / `derive_subclass` 单调演化）。
- **Code-First 动力学三分法与微内核边界（Gate 5 / Gate 6 / Gate 8）**：
  - 统一使用 `FunctionDef`（严格只读）、`EditFunctionDef`（纯图灵完备状态变更）与 `ActionDef`（唯一写治理入口），禁止恢复旧 `.action(` 装饰器，禁止引入自造 JSON 规则编程语言（已退役的 DOAL / Z3 / M2.5 挂起审批态严禁回流）。
  - 动作账本终态严格收敛于 `COMMITTED / REVERTED / REJECTED`，审批协同在 M1 显式建模（如 `WorkItem` / `WorkCard`）。
  - 守住 Pure Runtime 导入隔离与核心文件体量上限（`runtime.py <= 1,335` 行、`blueprint.py <= 550` 行、`overlay.py <= 350` 行），`open_ontology/__init__.py` 严禁引入延迟加载后门。
- **单调扩展**：面向具体企业定制标准本体时，使用 `OverlayBuilder` 冻结基座、`x_` 客户字段前缀、只追加不变量与前置守卫，不得破坏父本体契约（LSP）。

### 目标 2：FDE 寄生（寄生 → 共生 → 接管，零侵入存量系统）

> 不推翻企业现有老软件（ERP / CRM / WMS / 财务 / Excel），由人或 AI-FDE（Forward Deployed Engineer）通过薄驱动与实体对齐“寄生”在真实系统之上长出可推演的数字孪生，经影子爬坡逐步共生并按需收回字段主权。

**硬性工程准绳：**
- **零侵入优先**：接入存量系统必须默认采用 `SourceBridge`、`MountedDevice`、`SnapshotIngestionDriver`、`CrosswalkTable`、`__owned__` overlay 或零内核污染外挂 Sidecar（如 `MDMSidecarPlugin`）；**严禁**提出“修改老系统源码、停机洗库、大爆炸替换”类方案。
- **单写红线与同态结算**：凡涉及写外部源系统，必须走「`fork()` / `EditBatch` 纯内存沙盘预测 → 单写外设驱动（守住 `CROSS_DEVICE_WRITE_FORBIDDEN`）→ 独立只读回读核验 → 同态提交或零污染拒收」（`HomomorphicSettlementAspect`）。网络写后超时失联一律执行 **Observe-Before-Retry**（`SagaReconciler` 先只读回读物理终态再裁决），严禁盲重试重复下账。
- **渐进自治与可证伪闭环**：生产放权严格遵循 `SHADOW` → `COPILOT_ESCALATE` → `AUTO_UNDER_CEILING`（`AutonomyRampController`）。FDE 生成的薄驱动与对齐产物必须通过 `python3 -m open_ontology.design check | verify` 静态检查与隐藏世界差分证伪闭环，禁止篡改只读源库/裁判脚本或硬编码作弊。

### 目标 3：全世界的企业软件互通互联（常识细腰 + 开放协议）

> 用统一的企业常识细腰（REA 原语 + 标准业务域）与开放协议边界，把异构、跨厂商、跨企业的软件系统连成可治理、可审计的协作网络，终结 N × N 点对点硬编码胶水集成。

**硬性工程准绳：**
- **常识细腰零横向耦合（Gate 7）**：`examples/std_*_ontology.py`（CRM / O2C / P2P / P2M / R2R / H2R 等）之间严禁同级横向交叉导入，关系与引用严格收束于本域对象与 `std_core_ontology` 常识细腰。
- **跨企业/跨系统信封隔离**：跨组织业务交互必须仅经由标准 REA 5 原语常识信封（`BusinessParty`、`TradeResource`、`TradeCommitment`、`FulfillmentEvent`、`WorkCard`，协议 `open-ontology-rea-waist/v1`）交换状态，拒绝携带对方私有字段、内部动作名或内部错误码；禁止编写跨企业点对点硬编码适配胶水。
- **开放协议与安全膜边界**：对外部 Agent 与应用统一经由标准 MCP（`open_ontology/mcp_server.py`）、只读 ANSI SQL 语义壳（`sql_shell.py`）、OSDK 与 OpenAPI 3.1 自发现暴露能力；服务端必须钉死 `Actor`、行级隔离（RLS）与列脱敏，守住防侧信道门禁（`masked_fields ⊥ indexed_fields` 及禁止在脱敏字段上做 SQL 谓词过滤）。

---

## 二、权威文档与工作流索引

开始大幅改动前，按需查阅以下单一事实源（不要凭记忆臆断）：

- **M2 平台架构宪法**：`docs/ARCHITECTURE.md`（仅放跨领域 M2 规范，严禁夹带 M0 具体实例 ID）
- **统一术语表**：`GLOSSARY.md`（严格区分 `Model · 领域模型` / `World · 世界状态（Workspace）` / `Runtime` / `Device`；禁止回流 `LinkType`、`未激活的知识` 等已退役表述）
- **实施方法论（MDA / 寄生 / 共生 / 接管）**：`docs/USE_CASES_IMPLEMENTATION.md`
- **自举看板 M1/M0 契约**：`docs/TASK_BOARD.md`
- **当前实施状态与里程碑**：`README.md`、`_state.md`
- **仓内专用工作流参考**：`skills/openontology-fde/SKILL.md`（AI-FDE 异构接入）、`skills/ontology-builder/SKILL.md`（对话建模）、`skills/ontology-worker/SKILL.md`（OpenAPI 自发现上岗）、`skills/platform-genesis/SKILL.md`（平台创世）

---

## 三、开发与验收门禁

1. **任何涉及 `open_ontology/`、`examples/std_*` 或核心规范文档的修改，提交前必须通过结构性门禁与文档一致性测试**：
   ```bash
   pytest tests/test_architecture_boundaries.py tests/test_docs_consistency.py -v
   ```
2. **离线核心回归**（排除需外部容器与视频构建的用例）：
   ```bash
   pytest --ignore=tests/test_agent_value_mcts.py \
     -k "not odoo and not camel and not jsherp and not video_artifact_quality" -q
   ```
3. **文档与实现保持一致**：新增或修改核心架构机制时，同步检查是否触及 `tests/test_docs_consistency.py` 断言；不得将规划中的目标写成已上线事实。
