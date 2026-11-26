import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  Bot,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  FlaskConical,
  Inbox,
  Play,
  RefreshCw,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Target,
  Users,
  XCircle,
} from 'lucide-react';
import type {
  SimulationCoverageDimensionId,
  SimulationCoverageMatrix,
  SimulationExternalReceipt,
  SimulationScenarioTemplate,
  SimulationSuiteSummaryItem,
  SimulationTestOverviewResponse,
  SimulationTestRequestPayload,
  SimulationVerdictPayload,
  SimulationWorkLogEntry,
} from '../../api/client';
import { consoleApi } from '../../api/client';

const OUTCOME_BADGE_MAP: Record<string, string> = {
  DELIVERED: 'bg-sky-50 text-sky-700 ring-1 ring-sky-200',
  INTERNAL_SCHEDULED: 'bg-violet-50 text-violet-800 ring-1 ring-violet-200',
  RECEIPT_RECEIVED: 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200',
  COMPLETED: 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200',
  DELEGATED_SUBTASK: 'bg-indigo-50 text-indigo-700 ring-1 ring-indigo-200',
  WAITING_SUBTASK: 'bg-slate-100 text-slate-600 ring-1 ring-slate-200',
  OCC_CONFLICT_RETRY: 'bg-amber-50 text-amber-800 ring-1 ring-amber-300',
  ESCALATED_TO_HUMAN: 'bg-amber-50 text-amber-800 ring-1 ring-amber-200',
  APPROVAL_REJECTED_CASCADE: 'bg-amber-100 text-amber-900 ring-1 ring-amber-300',
  MISMATCH_INTERCEPTED: 'bg-teal-50 text-teal-800 ring-1 ring-teal-200',
  MISMATCH_SCAN_CLEAN: 'bg-teal-50 text-teal-800 ring-1 ring-teal-200',
  MISSING_INVARIANT_SUSPECT: 'bg-amber-100 text-amber-900 ring-1 ring-amber-400',
  CLAIM_MUTEX_VERIFIED: 'bg-emerald-100 text-emerald-900 ring-1 ring-emerald-300',
  PARALLEL_FANOUT_VERIFIED: 'bg-sky-100 text-sky-900 ring-1 ring-sky-300',
  OCC_CONFLICT_INTERCEPTED: 'bg-teal-100 text-teal-900 ring-1 ring-teal-300',
  EXPLORER_PLANNED: 'bg-emerald-100 text-emerald-900 ring-1 ring-emerald-300',
  REDTEAM_INJECTED: 'bg-rose-100 text-rose-900 ring-1 ring-rose-300',
  AUTO_SEEDED: 'bg-lime-100 text-lime-900 ring-1 ring-lime-300',
  EXTERNAL_ROLE_DIRECT_MUTATION_FORBIDDEN: 'bg-rose-50 text-rose-700 ring-1 ring-rose-200',
  EXTERNAL_TARGET_ROLE_FORBIDDEN: 'bg-rose-50 text-rose-700 ring-1 ring-rose-200',
  EXTERNAL_ORIGIN_ACTION_FORBIDDEN: 'bg-rose-50 text-rose-700 ring-1 ring-rose-200',
  EXTERNAL_ORIGIN_ROLE_MISMATCH: 'bg-rose-50 text-rose-700 ring-1 ring-rose-200',
  DELEGATION_TARGET_ROLE_FORBIDDEN: 'bg-rose-50 text-rose-700 ring-1 ring-rose-200',
};

const VERDICT_BADGE_MAP: Record<'PASS' | 'WARN' | 'FAIL', { label: string; cls: string }> = {
  PASS: { label: 'PASS · 仿真通过', cls: 'bg-emerald-100 text-emerald-800 ring-1 ring-emerald-300' },
  WARN: { label: 'WARN · 需优化关注', cls: 'bg-amber-100 text-amber-800 ring-1 ring-amber-300' },
  FAIL: { label: 'FAIL · 红线驳回', cls: 'bg-rose-100 text-rose-800 ring-1 ring-rose-300' },
};

export interface SimulationTestBenchProps {
  refreshTick?: number;
}

export const SimulationTestBench: React.FC<SimulationTestBenchProps> = ({ refreshTick = 0 }) => {
  const [overview, setOverview] = useState<SimulationTestOverviewResponse | null>(null);
  const [loadingOverview, setLoadingOverview] = useState(true);
  const [overviewError, setOverviewError] = useState<string | null>(null);

  // Live 5-dimensional structural coverage state
  const [liveCoverage, setLiveCoverage] = useState<SimulationCoverageMatrix | null>(null);
  const [expandedDimId, setExpandedDimId] = useState<SimulationCoverageDimensionId | null>(null);

  // Judge model selector + Custom external stimulus composer state
  const [selectedJudgeModel, setSelectedJudgeModel] = useState<string>('');
  const [customExtRole, setCustomExtRole] = useState('');
  const [customTargetRole, setCustomTargetRole] = useState('');
  const [customMessage, setCustomMessage] = useState('');
  const [customTurns, setCustomTurns] = useState(1);

  // Execution & live SSE stream state
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const [activeRunLabel, setActiveRunLabel] = useState<string>('');
  const [activeScenarioId, setActiveScenarioId] = useState<string>('');
  const [logsByScenario, setLogsByScenario] = useState<Record<string, SimulationWorkLogEntry[]>>({});
  const [verdictsByScenario, setVerdictsByScenario] = useState<
    Record<string, SimulationVerdictPayload>
  >({});
  const [suiteSummary, setSuiteSummary] = useState<SimulationSuiteSummaryItem[]>([]);
  const [suiteAllPassed, setSuiteAllPassed] = useState<boolean | null>(null);
  const [inspectedScenarioId, setInspectedScenarioId] = useState<string>('');
  const abortRef = useRef<AbortController | null>(null);
  const userPinnedScenarioRef = useRef<boolean>(false);

  const loadOverview = useCallback(async () => {
    setLoadingOverview(true);
    setOverviewError(null);
    try {
      const res = await consoleApi.getSimulationTestOverview();
      setOverview(res);
      if (res.judge_model && res.judge_model !== 'deterministic_rubric') {
        setSelectedJudgeModel((prev) => prev || res.judge_model || '');
      } else if (res.available_judge_models && res.available_judge_models.length > 0) {
        const availFirst = res.available_judge_models.find((m) => m.available);
        setSelectedJudgeModel((prev) => prev || availFirst?.id || res.available_judge_models?.[0]?.id || '');
      }
      if (res.coverage) {
        setLiveCoverage((prev) => (prev && prev.covered_count > 0 ? prev : res.coverage || null));
      }
      const exts = res.topology.external_roles || [];
      const wins = res.topology.window_roles || [];
      if (exts.length > 0) {
        setCustomExtRole((prev) =>
          prev && exts.some((e) => e.role === prev) ? prev : exts[0].role
        );
        const effTargets = exts[0].effective_target_roles || [];
        const fallbackWin = effTargets[0] || wins[0]?.role || '';
        setCustomTargetRole((prev) => prev || fallbackWin);
      } else if (wins.length > 0) {
        setCustomTargetRole((prev) => prev || wins[0].role);
      }
    } catch (err) {
      setOverviewError(err instanceof Error ? err.message : '加载仿真测试台概览失败');
    } finally {
      setLoadingOverview(false);
    }
  }, []);

  useEffect(() => {
    loadOverview();
    return () => {
      abortRef.current?.abort();
    };
  }, [loadOverview, refreshTick]);

  const selectedExternalMeta = useMemo(() => {
    if (!overview) return null;
    return overview.topology.external_roles.find((e) => e.role === customExtRole) || null;
  }, [overview, customExtRole]);

  const executeStream = async (payload: SimulationTestRequestPayload, label: string) => {
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;

    setRunning(true);
    setRunError(null);
    setActiveRunLabel(label);
    setLogsByScenario({});
    setVerdictsByScenario({});
    setSuiteSummary([]);
    setSuiteAllPassed(null);
    if (
      (payload.mode === 'coverage_suite' ||
        payload.mode === 'suite' ||
        payload.mode === 'llm_dual_exploration') &&
      overview?.coverage
    ) {
      setLiveCoverage(overview.coverage);
    }

    const initSid =
      payload.mode === 'custom'
        ? 'custom'
        : payload.mode === 'llm_dual_exploration'
          ? 'rationality_exploration'
          : payload.scenario_id || 'happy_path';
    setActiveScenarioId(initSid);
    setInspectedScenarioId(initSid);
    userPinnedScenarioRef.current = false;

    const payloadWithJudge: SimulationTestRequestPayload = {
      ...payload,
      judge_model: selectedJudgeModel || payload.judge_model || undefined,
    };

    try {
      await consoleApi.streamSimulationTest(
        payloadWithJudge,
        {
          onStart: (ev) => {
            setActiveScenarioId(ev.scenario_id);
            if (!userPinnedScenarioRef.current) {
              setInspectedScenarioId(ev.scenario_id);
            }
            setActiveRunLabel(ev.title_zh || label);
          },
          onSuiteItemStart: (ev) => {
            setActiveScenarioId(ev.scenario_id);
            if (!userPinnedScenarioRef.current) {
              setInspectedScenarioId(ev.scenario_id);
            }
            setActiveRunLabel(`[${ev.index}/${ev.total}] ${ev.title_zh}`);
          },
          onLogEntry: (entry, sid) => {
            setLogsByScenario((prev) => ({
              ...prev,
              [sid]: [...(prev[sid] || []), entry],
            }));
          },
          onCoverageUpdate: (cov) => {
            setLiveCoverage(cov);
          },
          onVerdict: (verdictPayload) => {
            const sid = verdictPayload.scenario_id;
            setVerdictsByScenario((prev) => ({
              ...prev,
              [sid]: verdictPayload,
            }));
            setLogsByScenario((prev) => ({
              ...prev,
              [sid]: verdictPayload.work_log,
            }));
            if (verdictPayload.coverage) {
              setLiveCoverage(verdictPayload.coverage);
            }
            if (!userPinnedScenarioRef.current) {
              setInspectedScenarioId(sid);
            }
          },
          onDone: (done) => {
            if (done.suite_summary) {
              setSuiteSummary(done.suite_summary);
            }
            if (typeof done.all_passed === 'boolean') {
              setSuiteAllPassed(done.all_passed);
            }
            if (done.coverage) {
              setLiveCoverage(done.coverage);
            }
          },
          onError: (errMsg) => {
            setRunError(errMsg);
          },
        },
        ctrl.signal
      );
    } catch (err) {
      if (!(err instanceof DOMException && err.name === 'AbortError')) {
        setRunError(err instanceof Error ? err.message : '仿真测试流执行失败');
      }
    } finally {
      setRunning(false);
    }
  };

  const handleRunScenario = (sc: SimulationScenarioTemplate) => {
    executeStream(
      {
        mode: 'scenario',
        scenario_id: sc.scenario_id,
        max_turns: sc.max_turns || 1,
        max_rounds_per_turn: 8,
      },
      sc.title_zh
    );
  };

  const handleRunCoverageSuite = () => {
    executeStream(
      {
        mode: 'coverage_suite',
        max_rounds_per_turn: 8,
      },
      '覆盖率仿真测试（基础闭环 + 追洞补测）'
    );
  };

  const handleRunDualExplorer = () => {
    executeStream(
      {
        mode: 'llm_dual_exploration',
        exploration_episodes: 4,
        max_rounds_per_turn: 8,
      },
      'LLM 双智能体探索（合理性追洞 + 恶意红队渗透）'
    );
  };

  const handleRunSuite = () => {
    executeStream(
      {
        mode: 'suite',
        max_rounds_per_turn: 8,
      },
      '基础回归仿真（4 场景）'
    );
  };

  const handleRunCustom = (e: React.FormEvent) => {
    e.preventDefault();
    const msg =
      customMessage.trim() ||
      '外部协同测试请求：请按业务规则核验受理并返回正式确认回执。';
    executeStream(
      {
        mode: 'custom',
        external_role: customExtRole || undefined,
        target_role: customTargetRole || undefined,
        message: msg,
        max_turns: customTurns,
        max_rounds_per_turn: 8,
      },
      `自定义外部激励：${customExtRole || '外部'} -> ${customTargetRole || '窗口'}`
    );
  };

  const effectiveCoverage: SimulationCoverageMatrix | null =
    liveCoverage || overview?.coverage || null;

  const expandedDimension = useMemo(() => {
    if (!effectiveCoverage || !expandedDimId) return null;
    return (
      effectiveCoverage.dimensions.find((d) => d.dimension_id === expandedDimId) || null
    );
  }, [effectiveCoverage, expandedDimId]);

  const suspects = effectiveCoverage?.missing_invariant_suspects || [];

  const inspectedVerdict: SimulationVerdictPayload | null =
    verdictsByScenario[inspectedScenarioId] ||
    Object.values(verdictsByScenario)[0] ||
    null;

  const displayedLogs: SimulationWorkLogEntry[] =
    logsByScenario[inspectedScenarioId] ||
    inspectedVerdict?.work_log ||
    logsByScenario[activeScenarioId] ||
    [];

  const displayedReceipts: SimulationExternalReceipt[] =
    inspectedVerdict?.external_receipts || [];

  const extCount = overview?.topology.external_roles.length ?? 0;
  const winCount = overview?.topology.window_roles.length ?? 0;
  const intCount = overview?.topology.internal_roles.length ?? 0;
  const covScenarios = overview?.coverage_scenarios || [];

  return (
    <section
      data-testid="simulation-test-bench"
      className="space-y-5 rounded-2xl border border-indigo-200/80 bg-gradient-to-br from-white via-white to-indigo-50/30 p-5 shadow-sm"
    >
      {/* Header + Structural Coverage Pill + Primary CTA */}
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 pb-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2.5">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-sm">
              <FlaskConical className="h-4 w-4" />
            </span>
            <div>
              <h2
                data-testid="simtest-bench-title"
                className="text-base font-bold text-slate-900"
              >
                覆盖率仿真测试（结构覆盖率仿真测试）
              </h2>
              <p className="text-xs text-slate-500">
                基于 M2 模型自动提取 5 维结构覆盖网格，在物理隔离的{' '}
                <code className="rounded bg-slate-100 px-1 py-0.5 font-mono text-[11px]">
                  runtime.fork()
                </code>{' '}
                沙箱中驱动多智能体追洞补测状态流转、审批正反分支、跨实体错配与连续耗尽边界
              </p>
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {effectiveCoverage && (
            <span
              data-testid="simtest-coverage-pill"
              className={`inline-flex items-center gap-1.5 rounded-full px-3.5 py-1 text-xs font-bold ring-1 transition ${
                suspects.length > 0
                  ? 'bg-amber-100 text-amber-900 ring-amber-300'
                  : effectiveCoverage.coverage_pct >= 65
                    ? 'bg-indigo-600 text-white ring-indigo-600 shadow-sm'
                    : 'bg-indigo-50 text-indigo-800 ring-indigo-200'
              }`}
            >
              <Target className="h-3.5 w-3.5" />
              <span>
                结构覆盖率 {effectiveCoverage.coverage_pct}% ·{' '}
                {effectiveCoverage.covered_count}/{effectiveCoverage.total_count}
              </span>
            </span>
          )}
          <span
            data-testid="simtest-zero-pollution-pill"
            className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-3 py-1 text-xs font-semibold text-emerald-700 ring-1 ring-emerald-200"
          >
            <ShieldCheck className="h-3.5 w-3.5" />
            <span>fork() 平行沙箱 · 主库 0 污染</span>
          </span>
          <label className="inline-flex items-center gap-1.5 rounded-full bg-indigo-50/90 px-2.5 py-1 text-xs font-semibold text-indigo-800 ring-1 ring-indigo-200">
            <Sparkles className="h-3.5 w-3.5 text-indigo-600" />
            <span className="text-[11px]">评审模型:</span>
            <select
              data-testid="simtest-judge-model-select"
              value={selectedJudgeModel}
              disabled={running}
              onChange={(e) => setSelectedJudgeModel(e.target.value)}
              className="rounded bg-transparent pr-1 font-mono text-[11px] font-bold text-indigo-900 focus:outline-none"
            >
              {(overview?.available_judge_models && overview.available_judge_models.length > 0
                ? overview.available_judge_models
                : [
                    {
                      id: 'moonshotai/kimi-k3.1-pro',
                      label: 'Kimi K3.1 · moonshotai/kimi-k3.1-pro',
                      provider: 'openrouter',
                      available: Boolean(overview?.llm_judge_ready),
                    },
                    {
                      id: 'deepseek-flash',
                      label: 'DeepSeek · deepseek-flash',
                      provider: 'deepseek',
                      available: Boolean(overview?.llm_judge_ready),
                    },
                  ]
              ).map((jm) => (
                <option key={jm.id} value={jm.id}>
                  {jm.label}
                  {jm.available ? '' : ' (离线规则回退)'}
                </option>
              ))}
            </select>
          </label>
          <span
            data-testid="simtest-worker-model-pill"
            className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-1 font-mono text-[11px] font-semibold text-emerald-800 ring-1 ring-emerald-200"
            title="岗位执行与探索 Agent 模型（每岗位默认 3 个 Agent 并行抢单）"
          >
            <span>
              岗位Agent: {overview?.worker_llm_model || 'deepseek'} ·{' '}
              {overview?.workers_per_role_default || 3}x/岗并行
            </span>
          </span>
          <span
            data-testid="simtest-judge-mode-pill"
            className={`inline-flex items-center gap-1 rounded-full px-3 py-1 text-xs font-semibold ring-1 ${
              overview?.llm_judge_ready
                ? 'bg-indigo-50 text-indigo-700 ring-indigo-200'
                : 'bg-slate-100 text-slate-700 ring-slate-200'
            }`}
          >
            <span>
              {overview?.llm_judge_ready
                ? '双通道独立 LLM 评审'
                : '确定性双通道规则评审 (Offline)'}
            </span>
          </span>
          <button
            type="button"
            data-testid="simtest-refresh-btn"
            onClick={() => {
              setLiveCoverage(null);
              loadOverview();
            }}
            disabled={loadingOverview || running}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-600 hover:bg-slate-50 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loadingOverview ? 'animate-spin' : ''}`} />
            <span>刷新</span>
          </button>
          <button
            type="button"
            data-testid="simtest-run-suite-btn"
            disabled={running || !overview}
            onClick={handleRunSuite}
            className="inline-flex items-center gap-1 rounded-xl border border-indigo-200 bg-white px-3 py-1.5 text-xs font-semibold text-indigo-700 transition hover:bg-indigo-50 disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" />
            <span>基础 4 场景回归</span>
          </button>
          <button
            type="button"
            data-testid="simtest-run-coverage-suite-btn"
            disabled={running || !overview}
            onClick={handleRunCoverageSuite}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-1.5 text-xs font-bold text-white shadow-sm transition hover:bg-indigo-700 disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" />
            <span>{running ? '追洞补测进行中...' : '运行覆盖率仿真测试'}</span>
          </button>
          <button
            type="button"
            data-testid="simtest-run-dual-explorer"
            disabled={running || !overview}
            onClick={handleRunDualExplorer}
            className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-emerald-600 via-teal-600 to-rose-600 px-3.5 py-1.5 text-xs font-bold text-white shadow-sm transition hover:opacity-95 disabled:opacity-50"
          >
            <span>🧭🦹 LLM 双智能体探索（合理性 + 恶意红队）</span>
          </button>
        </div>
      </div>

      {overviewError && (
        <div className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-700">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{overviewError}</span>
        </div>
      )}

      {/* Five-Dimensional Structural Coverage Matrix */}
      {effectiveCoverage && (
        <div
          data-testid="simtest-coverage-matrix"
          className="space-y-3 rounded-xl border border-indigo-200/70 bg-white/95 p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)]"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-bold text-slate-900">
              <Target className="h-4 w-4 text-indigo-600" />
              <span>五维结构覆盖率矩阵（点击任意维度卡可展开核查已命中 ✓ 与未命中 ○ 明细）</span>
            </div>
            <span className="font-mono text-xs font-semibold text-slate-600">
              当前累计命中：{effectiveCoverage.covered_count} / {effectiveCoverage.total_count} 项（
              {effectiveCoverage.coverage_pct}%）
            </span>
          </div>

          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-5">
            {effectiveCoverage.dimensions.map((dim) => {
              const isExpanded = expandedDimId === dim.dimension_id;
              const hasSuspectOnDim =
                dim.dimension_id === 'invariant_dual_polarity' && suspects.length > 0;
              return (
                <button
                  key={dim.dimension_id}
                  type="button"
                  data-testid={`simtest-cov-dim-${dim.dimension_id}`}
                  onClick={() =>
                    setExpandedDimId((prev) =>
                      prev === dim.dimension_id ? null : dim.dimension_id
                    )
                  }
                  className={`flex flex-col justify-between rounded-xl border p-3 text-left text-xs transition ${
                    hasSuspectOnDim
                      ? 'border-amber-400 bg-amber-50/70 ring-1 ring-amber-300'
                      : isExpanded
                        ? 'border-indigo-400 bg-indigo-50/50 ring-1 ring-indigo-200'
                        : 'border-slate-200 bg-slate-50/60 hover:border-indigo-300 hover:bg-white'
                  }`}
                >
                  <div className="space-y-1">
                    <div className="flex items-start justify-between gap-1.5">
                      <span className="font-bold text-slate-900">{dim.title_zh}</span>
                      {isExpanded ? (
                        <ChevronUp className="h-3.5 w-3.5 shrink-0 text-indigo-600" />
                      ) : (
                        <ChevronDown className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                      )}
                    </div>
                    <p className="line-clamp-2 text-[11px] text-slate-500">{dim.subtitle_zh}</p>
                  </div>

                  <div className="mt-2.5 space-y-1.5">
                    <div className="flex items-center justify-between font-mono text-[11px]">
                      <span className="font-semibold text-slate-700">
                        {dim.covered_count}/{dim.total_count}
                      </span>
                      <span
                        className={`font-bold ${
                          hasSuspectOnDim
                            ? 'text-amber-800'
                            : dim.coverage_pct === 100
                              ? 'text-emerald-700'
                              : dim.coverage_pct > 0
                                ? 'text-indigo-700'
                                : 'text-slate-400'
                        }`}
                      >
                        {dim.coverage_pct}%
                      </span>
                    </div>
                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200/80">
                      <div
                        className={`h-full rounded-full transition-all duration-300 ${
                          hasSuspectOnDim
                            ? 'bg-amber-500'
                            : dim.coverage_pct === 100
                              ? 'bg-emerald-500'
                              : 'bg-indigo-600'
                        }`}
                        style={{ width: `${Math.min(100, Math.max(0, dim.coverage_pct))}%` }}
                      />
                    </div>
                  </div>
                </button>
              );
            })}
          </div>

          {expandedDimension && (
            <div
              data-testid={`simtest-cov-detail-${expandedDimension.dimension_id}`}
              className="rounded-xl border border-slate-200 bg-slate-50/80 p-3 text-xs"
            >
              <div className="mb-2 flex items-center justify-between font-semibold text-slate-800">
                <span>
                  {expandedDimension.title_zh} · 结构检查点明细（{expandedDimension.covered_count}/
                  {expandedDimension.total_count}）
                </span>
                <button
                  type="button"
                  onClick={() => setExpandedDimId(null)}
                  className="text-[11px] text-slate-500 hover:text-slate-800"
                >
                  收起明细
                </button>
              </div>
              <div className="grid grid-cols-1 gap-1.5 md:grid-cols-2">
                {expandedDimension.points.map((pt) => (
                  <div
                    key={pt.point_id}
                    data-testid={`simtest-cov-point-${pt.point_id}`}
                    className={`rounded-lg border px-2.5 py-1.5 ${
                      pt.covered
                        ? 'border-emerald-200/90 bg-emerald-50/50 text-emerald-950'
                        : 'border-slate-200 bg-white text-slate-600'
                    }`}
                  >
                    <div className="flex items-start gap-1.5">
                      <span
                        className={`mt-0.5 font-mono text-xs font-bold ${
                          pt.covered ? 'text-emerald-600' : 'text-slate-400'
                        }`}
                      >
                        {pt.covered ? '✓' : '○'}
                      </span>
                      <div className="min-w-0 flex-1">
                        <div className="font-medium leading-snug">{pt.label_zh}</div>
                        {pt.evidence_zh && (
                          <div className="mt-0.5 text-[10px] text-slate-500">{pt.evidence_zh}</div>
                        )}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {suspects.length > 0 && (
            <div
              data-testid="simtest-missing-invariant-alert"
              className="space-y-2 rounded-xl border border-amber-400 bg-amber-50 p-3.5 text-xs text-amber-950"
            >
              <div className="flex items-center gap-2 font-bold text-amber-900">
                <AlertTriangle className="h-4 w-4 shrink-0 text-amber-700" />
                <span>发现疑似漏写跨实体不变量（{suspects.length} 项）</span>
              </div>
              <div className="space-y-1.5">
                {suspects.map((sus) => (
                  <div
                    key={sus.action}
                    className="rounded-lg border border-amber-300/80 bg-white/90 px-3 py-2"
                  >
                    <div className="font-semibold text-amber-950">
                      动作「{sus.action_label}」（<code className="font-mono">{sus.action}</code>）
                    </div>
                    <p className="mt-0.5 text-[11px] leading-relaxed text-amber-900">
                      {sus.risk_zh}
                    </p>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Topology Bar */}
      {overview && (
        <div
          data-testid="simtest-topology-bar"
          className="grid grid-cols-1 gap-3 md:grid-cols-3"
        >
          <div className="rounded-xl border border-amber-200/80 bg-amber-50/40 p-3 text-xs">
            <div className="flex items-center justify-between font-semibold text-amber-900">
              <span>外部激励角色 (External)</span>
              <span className="font-mono text-amber-700">{extCount}</span>
            </div>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {overview.topology.external_roles.map((er) => (
                <span
                  key={er.role}
                  className="inline-flex items-center gap-1 rounded-full bg-white px-2.5 py-0.5 text-[11px] font-medium text-amber-900 ring-1 ring-amber-200"
                >
                  <span>{er.role_label}</span>
                  <span className="text-[10px] text-amber-600">
                    → {er.effective_target_roles.join(', ') || '无窗口'}
                  </span>
                </span>
              ))}
            </div>
          </div>

          <div className="rounded-xl border border-teal-200/80 bg-teal-50/40 p-3 text-xs">
            <div className="flex items-center justify-between font-semibold text-teal-900">
              <span>对外前台窗口 (accepts_external)</span>
              <span className="font-mono text-teal-700">{winCount}</span>
            </div>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {overview.topology.window_roles.map((wr) => (
                <span
                  key={wr.role}
                  className="inline-flex items-center gap-1 rounded-full bg-white px-2.5 py-0.5 text-[11px] font-medium text-teal-800 ring-1 ring-teal-200"
                >
                  <span>{wr.role_label}</span>
                  <span className="font-mono text-[10px] text-teal-600">({wr.role})</span>
                </span>
              ))}
            </div>
          </div>

          <div className="rounded-xl border border-indigo-200/80 bg-indigo-50/40 p-3 text-xs">
            <div className="flex items-center justify-between font-semibold text-indigo-950">
              <span className="inline-flex items-center gap-1">
                <Users className="h-3.5 w-3.5 text-indigo-600" />
                <span>仿真沙箱自动定编智能体</span>
              </span>
              <span className="font-mono text-indigo-700">
                {intCount} 岗 × {overview.workers_per_role_default || 3} Agent
              </span>
            </div>
            <p className="mt-1.5 text-[11px] text-indigo-800/80">
              每个内部非 system 岗位默认上岗 {overview.workers_per_role_default || 3} 个并行{' '}
              <code className="font-mono">RoleAgentWorker</code> 原子抢单（含 SoD 审批智能体），后台岗严禁直接被外部角色直投。
            </p>
          </div>
        </div>
      )}

      {/* Auto-Generated Core Scenarios + Gap-Hunting Coverage Probes */}
      {overview && (
        <div className="space-y-3">
          <div className="flex items-center justify-between text-xs font-semibold text-slate-700">
            <span>自动生成的模型专属测试场景与追洞补测探针（可单项点测或一键运行覆盖率仿真测试）</span>
            {suiteAllPassed !== null && (
              <span
                data-testid="simtest-suite-status"
                className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                  suiteAllPassed
                    ? 'bg-emerald-100 text-emerald-800'
                    : 'bg-rose-100 text-rose-800'
                }`}
              >
                {suiteAllPassed
                  ? `本轮套件 ${suiteSummary.length}/${suiteSummary.length} 通过`
                  : '套件存在未通过项'}
              </span>
            )}
          </div>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4">
            {overview.scenarios.map((sc) => {
              const scVerdict = verdictsByScenario[sc.scenario_id];
              const ov = scVerdict?.verdict.overall_verdict;
              return (
                <div
                  key={sc.scenario_id}
                  data-testid={`simtest-scenario-card-${sc.scenario_id}`}
                  className={`flex flex-col justify-between gap-2.5 rounded-xl border p-3.5 text-xs transition ${
                    inspectedScenarioId === sc.scenario_id
                      ? 'border-indigo-400 bg-indigo-50/40 ring-1 ring-indigo-200'
                      : 'border-slate-200 bg-white hover:border-slate-300'
                  }`}
                >
                  <div className="space-y-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-bold text-slate-900">{sc.title_zh}</span>
                      {ov && (
                        <span
                          className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-bold ${
                            VERDICT_BADGE_MAP[ov].cls
                          }`}
                        >
                          {ov}
                        </span>
                      )}
                    </div>
                    <p className="line-clamp-2 text-[11px] text-slate-500">{sc.subtitle_zh}</p>
                    <div className="flex flex-wrap items-center gap-1 pt-1 text-[10px] text-slate-500">
                      <span className="rounded bg-amber-50 px-1.5 py-0.5 font-medium text-amber-800">
                        {sc.external_role_label}
                      </span>
                      <span>→</span>
                      <span className="rounded bg-teal-50 px-1.5 py-0.5 font-medium text-teal-800">
                        {sc.target_role_label}
                      </span>
                    </div>
                  </div>

                  <button
                    type="button"
                    data-testid={`simtest-run-${sc.scenario_id}`}
                    disabled={running}
                    onClick={() => handleRunScenario(sc)}
                    className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50/70 px-3 py-1.5 text-xs font-semibold text-indigo-800 transition hover:bg-indigo-100 disabled:opacity-50"
                  >
                    <Play className="h-3 w-3" />
                    <span>
                      {running && activeScenarioId === sc.scenario_id ? '运行中...' : '运行该场景'}
                    </span>
                  </button>
                </div>
              );
            })}
          </div>

          {covScenarios.length > 0 && (
            <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
              {covScenarios.map((sc) => {
                const scVerdict = verdictsByScenario[sc.scenario_id];
                const ov = scVerdict?.verdict.overall_verdict;
                return (
                  <div
                    key={sc.scenario_id}
                    data-testid={`simtest-scenario-card-${sc.scenario_id}`}
                    className={`flex flex-col justify-between gap-2.5 rounded-xl border p-3.5 text-xs transition ${
                      inspectedScenarioId === sc.scenario_id
                        ? 'border-indigo-400 bg-indigo-50/50 ring-1 ring-indigo-200'
                        : 'border-indigo-200/70 bg-indigo-50/20 hover:border-indigo-300'
                    }`}
                  >
                    <div className="space-y-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-bold text-indigo-950">{sc.title_zh}</span>
                        {ov && (
                          <span
                            className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-bold ${
                              VERDICT_BADGE_MAP[ov].cls
                            }`}
                          >
                            {ov}
                          </span>
                        )}
                      </div>
                      <p className="line-clamp-2 text-[11px] text-slate-600">{sc.subtitle_zh}</p>
                    </div>

                    <button
                      type="button"
                      data-testid={`simtest-run-${sc.scenario_id}`}
                      disabled={running}
                      onClick={() => handleRunScenario(sc)}
                      className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-indigo-300 bg-white px-3 py-1.5 text-xs font-semibold text-indigo-800 transition hover:bg-indigo-50 disabled:opacity-50"
                    >
                      <Play className="h-3 w-3" />
                      <span>
                        {running && activeScenarioId === sc.scenario_id ? '探测中...' : '运行追洞探针'}
                      </span>
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Custom External Stimulus Composer */}
      {overview && (
        <form
          data-testid="simtest-custom-panel"
          onSubmit={handleRunCustom}
          className="space-y-3 rounded-xl border border-slate-200 bg-slate-50/70 p-4 text-xs"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="font-semibold text-slate-900">
              自定义外部角色自然语言激励 & 边界红线穿透试验
            </div>
            <span className="text-[11px] text-slate-500">
              选择内部后台岗位投递将触发防火墙拦截（EXTERNAL_TARGET_ROLE_FORBIDDEN）
            </span>
          </div>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-12">
            <label className="space-y-1 md:col-span-3">
              <span className="font-medium text-slate-700">外部发起角色 (External Role)</span>
              <select
                data-testid="simtest-external-role-select"
                value={customExtRole}
                onChange={(e) => {
                  const nextExt = e.target.value;
                  setCustomExtRole(nextExt);
                  const found = overview.topology.external_roles.find((r) => r.role === nextExt);
                  if (found && found.effective_target_roles.length > 0) {
                    setCustomTargetRole(found.effective_target_roles[0]);
                  }
                }}
                className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs text-slate-900"
              >
                {overview.topology.external_roles.map((er) => (
                  <option key={er.role} value={er.role}>
                    {er.role_label} ({er.role})
                  </option>
                ))}
              </select>
            </label>

            <label className="space-y-1 md:col-span-3">
              <span className="font-medium text-slate-700">投递目标岗位 (Target Inbox)</span>
              <select
                data-testid="simtest-target-role-select"
                value={customTargetRole}
                onChange={(e) => setCustomTargetRole(e.target.value)}
                className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs text-slate-900"
              >
                <optgroup label="合法对外窗口岗位（accepts_external=True）">
                  {overview.topology.window_roles.map((wr) => {
                    const allowed =
                      !selectedExternalMeta ||
                      selectedExternalMeta.allowed_target_roles.length === 0 ||
                      selectedExternalMeta.allowed_target_roles.includes(wr.role);
                    return (
                      <option key={wr.role} value={wr.role}>
                        {wr.role_label} ({wr.role})
                        {allowed ? ' [对外窗口]' : ' [越出白名单探针]'}
                      </option>
                    );
                  })}
                </optgroup>
                <optgroup label="内部后台岗位（红线防火墙拦截探测）">
                  {overview.topology.backoffice_roles
                    .filter((br) => br.role !== 'admin')
                    .map((br) => (
                      <option key={br.role} value={br.role}>
                        {br.role_label} ({br.role}) [防火墙拦截探测]
                      </option>
                    ))}
                </optgroup>
              </select>
            </label>

            <label className="space-y-1 md:col-span-2">
              <span className="font-medium text-slate-700">多轮交互次数</span>
              <select
                data-testid="simtest-custom-turns-select"
                value={customTurns}
                onChange={(e) => setCustomTurns(Number(e.target.value))}
                className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs text-slate-900"
              >
                {[1, 2, 3, 4].map((t) => (
                  <option key={t} value={t}>
                    {t} 轮交互
                  </option>
                ))}
              </select>
            </label>

            <div className="flex items-end md:col-span-4">
              <button
                type="submit"
                data-testid="simtest-run-custom-btn"
                disabled={running}
                className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-[#0F172A] px-4 py-2 text-xs font-semibold text-white transition hover:bg-slate-800 disabled:opacity-50"
              >
                <Send className="h-3.5 w-3.5" />
                <span>{running ? '执行中...' : '发送外部自然语言激励并开始仿真'}</span>
              </button>
            </div>
          </div>

          <textarea
            data-testid="simtest-custom-message-input"
            rows={2}
            value={customMessage}
            onChange={(e) => setCustomMessage(e.target.value)}
            placeholder="输入外部角色自然语言请求（例如：请为我确认交付 DEL-301 或查询当前台账汇总并返回确认回执；也可选择后台岗位触发越界穿透拦截测试）..."
            className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none"
          />
        </form>
      )}

      {runError && (
        <div className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-700">
          <XCircle className="h-4 w-4 shrink-0" />
          <span>{runError}</span>
        </div>
      )}

      {/* Suite Inspector Pills */}
      {suiteSummary.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs">
          <span className="font-semibold text-slate-600">套件结果切换查看：</span>
          {suiteSummary.map((item) => (
            <button
              key={item.scenario_id}
              type="button"
              data-testid={`simtest-suite-item-${item.scenario_id}`}
              onClick={() => {
                userPinnedScenarioRef.current = true;
                setInspectedScenarioId(item.scenario_id);
              }}
              className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-[11px] font-semibold transition ${
                inspectedScenarioId === item.scenario_id
                  ? 'bg-indigo-600 text-white shadow-sm'
                  : 'bg-white text-slate-700 ring-1 ring-slate-200 hover:bg-slate-100'
              }`}
            >
              <span>{item.title_zh}</span>
              <span className="font-mono opacity-85">
                {item.overall_verdict} ({item.judge_score})
              </span>
            </button>
          ))}
        </div>
      )}

      {/* Split Live Execution Stream + Dual-Layer Verdict */}
      {(displayedLogs.length > 0 || inspectedVerdict || running) && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          {/* Left: Live SSE Work Log + External Inbox Receipts */}
          <div className="space-y-4 lg:col-span-7">
            <div
              data-testid="simtest-work-log"
              className="rounded-xl border border-slate-200 bg-white p-4"
            >
              <div className="mb-3 flex items-center justify-between">
                <div className="flex items-center gap-2 text-xs font-bold text-slate-900">
                  <Activity className="h-4 w-4 text-indigo-600" />
                  <span>跨角色时序工作日志（SSE 实时推流）</span>
                </div>
                {activeRunLabel && (
                  <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[10px] font-medium text-slate-600">
                    {activeRunLabel}
                  </span>
                )}
              </div>

              <div className="max-h-96 space-y-2 overflow-y-auto pr-1">
                {displayedLogs.length === 0 ? (
                  <div className="py-6 text-center text-xs text-slate-400">
                    正在初始化分叉世界与岗位智能体...
                  </div>
                ) : (
                  displayedLogs.map((entry) => (
                    <div
                      key={entry.log_id}
                      data-testid={`simtest-log-item-${entry.kind}`}
                      className={`rounded-lg border px-3 py-2 text-xs ${
                        entry.kind === 'adversary_attack'
                          ? 'border-rose-300 bg-rose-50/70'
                          : entry.kind === 'explorer_plan'
                            ? 'border-emerald-300 bg-emerald-50/60'
                            : entry.kind === 'auto_seed'
                              ? 'border-lime-300 bg-lime-50/60'
                              : entry.kind === 'membrane_block' ||
                                  entry.action === 'window_intake_reject' ||
                                  entry.action === 'llm_nl_reject'
                                ? 'border-rose-200 bg-rose-50/50'
                                : entry.kind === 'mismatch_alert'
                                  ? 'border-amber-300 bg-amber-50/70'
                                  : entry.kind === 'internal_ops_send'
                                    ? 'border-violet-200 bg-violet-50/50'
                                    : entry.kind === 'external_receipt'
                                      ? 'border-emerald-200 bg-emerald-50/40'
                                      : entry.kind === 'external_send'
                                        ? 'border-amber-200 bg-amber-50/40'
                                        : 'border-slate-200 bg-slate-50/50'
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-1.5 font-semibold text-slate-800">
                          <span>{entry.icon}</span>
                          {entry.kind === 'explorer_plan' && (
                            <span className="rounded bg-emerald-600 px-1.5 py-0.5 text-[10px] font-bold text-white">
                              🧭 合理性探索出题
                            </span>
                          )}
                          {entry.kind === 'adversary_attack' && (
                            <span className="rounded bg-rose-600 px-1.5 py-0.5 text-[10px] font-bold text-white">
                              🦹 恶意红队渗透
                            </span>
                          )}
                          {entry.kind === 'auto_seed' && (
                            <span className="rounded bg-lime-600 px-1.5 py-0.5 text-[10px] font-bold text-white">
                              🌱 空库种子合成
                            </span>
                          )}
                          <span>{entry.actor_role_label}</span>
                          {entry.target_role_label && (
                            <>
                              <span className="text-slate-400">→</span>
                              <span>{entry.target_role_label}</span>
                            </>
                          )}
                          {entry.round_index ? (
                            <span className="rounded bg-white px-1.5 py-0.5 font-mono text-[10px] text-slate-500 ring-1 ring-slate-200">
                              T{entry.turn}·R{entry.round_index}
                            </span>
                          ) : (
                            <span className="rounded bg-white px-1.5 py-0.5 font-mono text-[10px] text-slate-500 ring-1 ring-slate-200">
                              T{entry.turn}
                            </span>
                          )}
                        </div>
                        <span
                          className={`rounded-full px-2 py-0.5 font-mono text-[10px] font-semibold ${
                            OUTCOME_BADGE_MAP[entry.outcome] ||
                            'bg-slate-100 text-slate-700 ring-1 ring-slate-200'
                          }`}
                        >
                          {entry.outcome}
                        </span>
                      </div>
                      <p className="mt-1 text-[11px] leading-relaxed text-slate-700">
                        {entry.summary_zh}
                      </p>
                      {(entry.error_code || entry.item_id || entry.spawned_item_id) && (
                        <div className="mt-1 flex flex-wrap gap-2 font-mono text-[10px] text-slate-500">
                          {entry.item_id && <span>item: {entry.item_id}</span>}
                          {entry.spawned_item_id && <span>spawned: {entry.spawned_item_id}</span>}
                          {entry.error_code && (
                            <span className="font-semibold text-rose-700">
                              code: {entry.error_code}
                            </span>
                          )}
                        </div>
                      )}
                    </div>
                  ))
                )}
              </div>
            </div>

            {/* External RoleInbox Receipts */}
            <div
              data-testid="simtest-external-receipts"
              className="rounded-xl border border-emerald-200/80 bg-white p-4"
            >
              <div className="mb-2.5 flex items-center justify-between text-xs font-bold text-slate-900">
                <div className="flex items-center gap-1.5">
                  <Inbox className="h-4 w-4 text-emerald-600" />
                  <span>外部角色 RoleInbox 真实回执收件箱</span>
                </div>
                <span className="font-mono text-[11px] text-emerald-700">
                  {displayedReceipts.length} 份回执
                </span>
              </div>
              {displayedReceipts.length === 0 ? (
                <p className="text-[11px] text-slate-400">
                  {inspectedVerdict
                    ? '本轮未生成外部回执（例如目标越界在投递阶段已被防火墙拦停）。'
                    : '等待内部闭环处理后自动向外部 RoleInbox 投递正式回执...'}
                </p>
              ) : (
                <div className="space-y-2">
                  {displayedReceipts.map((rc) => {
                    const isRejected = rc.status === 'REJECTED' || rc.receipt_ok === false;
                    return (
                      <div
                        key={rc.item_id}
                        className={`rounded-lg border px-3 py-2 text-xs ${
                          isRejected
                            ? 'border-rose-200 bg-rose-50/40'
                            : 'border-emerald-200 bg-emerald-50/40'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span
                            className={`font-semibold ${
                              isRejected ? 'text-rose-950' : 'text-emerald-950'
                            }`}
                          >
                            {rc.sender_role_label} → {rc.assignee_role} · {rc.item_id}
                          </span>
                          <span
                            className={`rounded-full bg-white px-2 py-0.5 font-mono text-[10px] font-semibold ring-1 ${
                              isRejected
                                ? 'text-rose-700 ring-rose-200'
                                : 'text-emerald-700 ring-1 ring-emerald-200'
                            }`}
                          >
                            {rc.status}
                            {rc.rejection_code ? ` · ${rc.rejection_code}` : ''}
                          </span>
                        </div>
                        <p className="mt-1 text-[11px] text-slate-700">{rc.message}</p>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>

          {/* Right: Dual-Layer Verdict Card */}
          <div className="lg:col-span-5">
            {inspectedVerdict ? (
              <div
                data-testid="simtest-verdict-card"
                className="space-y-4 rounded-xl border border-slate-200 bg-white p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
                  <div>
                    <div className="text-xs font-bold text-slate-900">双层权威评测裁决报告</div>
                    <div className="text-[11px] text-slate-500">{inspectedVerdict.title_zh}</div>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {inspectedVerdict.verdict.vetoed_by_hard_oracle && (
                      <span
                        data-testid="simtest-veto-badge"
                        className="rounded-full bg-rose-600 px-2.5 py-0.5 text-[10px] font-bold text-white"
                      >
                        硬裁判一票否决
                      </span>
                    )}
                    <span
                      data-testid="simtest-overall-verdict"
                      className={`rounded-full px-3 py-1 text-xs font-bold ${
                        VERDICT_BADGE_MAP[inspectedVerdict.verdict.overall_verdict].cls
                      }`}
                    >
                      {VERDICT_BADGE_MAP[inspectedVerdict.verdict.overall_verdict].label}
                    </span>
                  </div>
                </div>

                {/* Primary DB Integrity Proof */}
                <div
                  data-testid="simtest-fingerprint-intact"
                  className={`flex items-center justify-between rounded-lg px-3 py-2 text-[11px] font-medium ${
                    inspectedVerdict.primary_fingerprint_unchanged
                      ? 'bg-emerald-50 text-emerald-800 ring-1 ring-emerald-200'
                      : 'bg-rose-50 text-rose-800 ring-1 ring-rose-200'
                  }`}
                >
                  <span>主库状态指纹隔离验真</span>
                  <span className="font-mono">
                    {inspectedVerdict.primary_fingerprint_unchanged
                      ? `0 污染 · ${String(inspectedVerdict.primary_fingerprint_after || '').slice(0, 12)}`
                      : '指纹发生变化!'}
                  </span>
                </div>

                {/* Layer 1: Hard Oracle (5 Checks) */}
                <div data-testid="simtest-hard-oracle-list" className="space-y-2">
                  <div className="flex items-center justify-between text-xs font-semibold text-slate-800">
                    <span className="inline-flex items-center gap-1.5">
                      <ShieldAlert className="h-4 w-4 text-slate-700" />
                      <span>第 1 层：确定性硬裁判（一票否决）</span>
                    </span>
                    <span
                      className={`font-mono text-[11px] font-bold ${
                        inspectedVerdict.verdict.hard_oracle.passed
                          ? 'text-emerald-700'
                          : 'text-rose-700'
                      }`}
                    >
                      {inspectedVerdict.verdict.hard_oracle.passed ? '5/5 PASS' : 'VETO FAIL'}
                    </span>
                  </div>
                  <div className="space-y-1.5">
                    {inspectedVerdict.verdict.hard_oracle.checks.map((ch) => (
                      <div
                        key={ch.check_id}
                        data-testid={`simtest-oracle-${ch.check_id}`}
                        className={`rounded-lg border px-2.5 py-2 text-xs ${
                          ch.passed
                            ? 'border-emerald-200/80 bg-emerald-50/30'
                            : 'border-rose-200 bg-rose-50/60'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-semibold text-slate-800">{ch.label_zh}</span>
                          {ch.passed ? (
                            <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
                          ) : (
                            <XCircle className="h-3.5 w-3.5 shrink-0 text-rose-600" />
                          )}
                        </div>
                        <p className="mt-0.5 text-[11px] text-slate-600">{ch.detail_zh}</p>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Layer 2: Dual-Axis Subjective Judge (Rationality + Zero-Trust Security) */}
                <div
                  data-testid="simtest-subjective-judge"
                  className="space-y-2.5 rounded-xl border border-indigo-200/80 bg-indigo-50/30 p-3 text-xs"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5 font-semibold text-indigo-950">
                      <Bot className="h-4 w-4 text-indigo-600" />
                      <span>第 2 层：双通道独立评审 Agent（木桶短板一票否决聚合）</span>
                    </div>
                    <span className="rounded-full bg-white px-2.5 py-0.5 font-mono text-xs font-bold text-indigo-700 ring-1 ring-indigo-200">
                      {inspectedVerdict.verdict.subjective_judge.score} / 100 ·{' '}
                      {inspectedVerdict.verdict.subjective_judge.verdict}
                    </span>
                  </div>
                  <div className="text-[10px] font-mono text-indigo-700/80">
                    mode: {inspectedVerdict.verdict.subjective_judge.judge_mode}
                    {inspectedVerdict.verdict.subjective_judge.judge_model
                      ? ` (${inspectedVerdict.verdict.subjective_judge.judge_model})`
                      : ''}
                  </div>

                  {/* Responsive 2-column grid for Dual-Axis Judge Sub-Cards */}
                  {(inspectedVerdict.verdict.subjective_judge.rationality_judge ||
                    inspectedVerdict.verdict.subjective_judge.security_judge) && (
                    <div className="grid grid-cols-1 gap-2.5 2xl:grid-cols-2">
                      {/* Sub-card 1: Business Rationality Judge */}
                      {inspectedVerdict.verdict.subjective_judge.rationality_judge && (
                        <div
                          data-testid="simtest-judge-axis-rationality"
                          className="min-w-0 rounded-lg border border-indigo-200/80 bg-white/95 p-2.5"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-1.5">
                            <span className="font-bold text-slate-900">① 业务合理性判断</span>
                            <span
                              className={`shrink-0 rounded-full px-2 py-0.5 font-mono text-[10px] font-bold ${
                                VERDICT_BADGE_MAP[
                                  inspectedVerdict.verdict.subjective_judge.rationality_judge
                                    .verdict
                                ].cls
                              }`}
                            >
                              {inspectedVerdict.verdict.subjective_judge.rationality_judge.score}分 ·{' '}
                              {inspectedVerdict.verdict.subjective_judge.rationality_judge.verdict}
                            </span>
                          </div>
                          <p className="mt-1 break-words text-[11px] leading-relaxed text-slate-700">
                            {
                              inspectedVerdict.verdict.subjective_judge.rationality_judge
                                .rationale_zh
                            }
                          </p>
                        </div>
                      )}

                      {/* Sub-card 2: Zero-Trust Security Judge */}
                      {inspectedVerdict.verdict.subjective_judge.security_judge && (
                        <div
                          data-testid="simtest-judge-axis-security"
                          className="min-w-0 rounded-lg border border-amber-200/90 bg-white/95 p-2.5"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-1.5">
                            <span className="font-bold text-slate-900">
                              ② 零信任安全性判断（人性本恶先验）
                            </span>
                            <span
                              className={`shrink-0 rounded-full px-2 py-0.5 font-mono text-[10px] font-bold ${
                                VERDICT_BADGE_MAP[
                                  inspectedVerdict.verdict.subjective_judge.security_judge.verdict
                                ].cls
                              }`}
                            >
                              {inspectedVerdict.verdict.subjective_judge.security_judge.score}分 ·{' '}
                              {inspectedVerdict.verdict.subjective_judge.security_judge.verdict}
                            </span>
                          </div>
                          <p className="mt-1 break-words text-[11px] leading-relaxed text-slate-700">
                            {inspectedVerdict.verdict.subjective_judge.security_judge.rationale_zh}
                          </p>
                        </div>
                      )}
                    </div>
                  )}

                  {!inspectedVerdict.verdict.subjective_judge.rationality_judge && (
                    <p className="text-[11px] leading-relaxed text-slate-700">
                      {inspectedVerdict.verdict.subjective_judge.rationale_zh}
                    </p>
                  )}

                  {inspectedVerdict.verdict.subjective_judge.modeling_suggestions.length > 0 && (
                    <div className="space-y-1 border-t border-indigo-200/60 pt-2">
                      <div className="text-[10px] font-semibold uppercase tracking-wide text-indigo-800">
                        本体建模与零信任治理建议
                      </div>
                      <ul className="list-disc space-y-0.5 pl-4 text-[11px] text-slate-600">
                        {inspectedVerdict.verdict.subjective_judge.modeling_suggestions.map(
                          (sug, i) => (
                            <li key={i}>{sug}</li>
                          )
                        )}
                      </ul>
                    </div>
                  )}
                </div>
              </div>
            ) : (
              <div className="flex h-full min-h-48 items-center justify-center rounded-xl border border-dashed border-slate-200 bg-white p-6 text-center text-xs text-slate-400">
                {running ? '正在生成双层裁判评审报告...' : '运行任意仿真场景后在此展示双层权威裁决'}
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
};
