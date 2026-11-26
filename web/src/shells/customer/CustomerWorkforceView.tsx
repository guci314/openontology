import React, { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  AlertTriangle,
  ArrowRight,
  Bot,
  MessageSquare,
  PauseCircle,
  PlayCircle,
  RefreshCw,
  Send,
  ShieldAlert,
  ShieldCheck,
  Zap,
} from 'lucide-react';
import type {
  AppWorkersResponse,
  AppWorkforceResponse,
  AutonomyModeName,
  ConsoleMeta,
  RoleQueueEntrySummary,
  SchemaCatalog,
  WorkerStepReportItem,
  WorkforcePolicyUpdatePayload,
} from '../../api/client';
import { consoleApi } from '../../api/client';
import { AutoActionForm } from '../../primitives/AutoActionForm';
import { ActorBadge } from '../../shell/components/ActorBadge';
import { displayActionName } from '../../shell/i18nErrorMap';

const MODE_OPTIONS: Array<{ mode: AutonomyModeName; label: string; hint: string }> = [
  { mode: 'SHADOW', label: '实习观望', hint: '仅记录预演轨迹，不直接落库' },
  { mode: 'AUTO_UNDER_CEILING', label: '限额自动', hint: '低于授权限额自动办理，超限转审' },
  { mode: 'COPILOT_ESCALATE', label: '人工复核', hint: '全部转为待批协同事项人工拍板' },
];

const OUTCOME_BADGE: Record<
  WorkerStepReportItem['outcome'],
  { label: string; cls: string }
> = {
  COMPLETED: { label: '自动完单', cls: 'bg-emerald-100 text-emerald-800' },
  DELEGATED_SUBTASK: { label: '跨岗派单', cls: 'bg-indigo-100 text-indigo-800' },
  ESCALATED_TO_HUMAN: { label: '转人工审批', cls: 'bg-amber-100 text-amber-800' },
  WAITING_SUBTASK: { label: '等待前置', cls: 'bg-sky-100 text-sky-800' },
  OCC_CONFLICT_RETRY: { label: 'OCC 冲突重试', cls: 'bg-amber-100 text-amber-800' },
  EMERGENCY_HALTED: { label: '急停熔断', cls: 'bg-rose-100 text-rose-800' },
  SHADOW_RECORDED: { label: '观望记录', cls: 'bg-slate-100 text-slate-700' },
  BLOCKED: { label: '护栏拦停', cls: 'bg-rose-100 text-rose-700' },
  IDLE: { label: '在岗待命', cls: 'bg-slate-100 text-slate-600' },
};

export interface CustomerWorkforceViewProps {
  meta: ConsoleMeta;
  schema: SchemaCatalog;
  refreshTick: number;
  onExecuted: () => void;
  onInspectObject: (entityType: string, recordId: string) => void;
  onOpenAgentChat?: (actorId: string, opts?: { focusItemId?: string; autoAsk?: boolean }) => void;
}

export const CustomerWorkforceView: React.FC<CustomerWorkforceViewProps> = ({
  meta,
  schema,
  refreshTick,
  onExecuted,
  onInspectObject,
  onOpenAgentChat,
}) => {
  const navigate = useNavigate();
  const [workforce, setWorkforce] = useState<AppWorkforceResponse | null>(null);
  const [workersData, setWorkersData] = useState<AppWorkersResponse | null>(null);
  const [latestSteps, setLatestSteps] = useState<WorkerStepReportItem[]>([]);
  const [dispatchNotice, setDispatchNotice] = useState<string | null>(null);
  const [selectedAction, setSelectedAction] = useState<string>(schema.actions[0]?.name || '');
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const loadWorkforce = useCallback(async () => {
    try {
      const [wfRes, wkRes] = await Promise.all([
        consoleApi.getAppWorkforce(),
        consoleApi.getAppWorkers(),
      ]);
      setWorkforce(wfRes);
      setWorkersData(wkRes);
      setErrMsg(null);
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : '加载数字员工编队状态失败');
    }
  }, []);

  useEffect(() => {
    loadWorkforce();
  }, [loadWorkforce, meta.actor.actor_id, refreshTick]);

  const applyUpdate = async (key: string, payload: WorkforcePolicyUpdatePayload) => {
    setBusyKey(key);
    setErrMsg(null);
    try {
      const updated = await consoleApi.updateAppWorkforcePolicy(payload);
      setWorkforce(updated);
      const wkRes = await consoleApi.getAppWorkers();
      setWorkersData(wkRes);
      onExecuted();
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : '策略更新未通过权限校验');
    } finally {
      setBusyKey(null);
    }
  };

  const handleDispatchQuickOrder = async (presetId: string) => {
    setBusyKey(`dispatch-${presetId}`);
    setErrMsg(null);
    setDispatchNotice(null);
    try {
      const res = await consoleApi.dispatchQuickOrder({ preset_id: presetId });
      setWorkersData(res);
      setDispatchNotice(res.message);
      await loadWorkforce();
      onExecuted();
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : '下达演示指令失败');
    } finally {
      setBusyKey(null);
    }
  };

  const handleTickWorkers = async (maxRounds: number) => {
    setBusyKey(`tick-${maxRounds}`);
    setErrMsg(null);
    try {
      const res = await consoleApi.tickAppWorkers({ max_rounds: maxRounds });
      setWorkersData(res);
      setLatestSteps(res.steps || []);
      await loadWorkforce();
      onExecuted();
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : '唤醒岗位执行失败');
    } finally {
      setBusyKey(null);
    }
  };

  const handleToggleAutopilot = async () => {
    const nextRunning = !Boolean(workersData?.autopilot?.running);
    setBusyKey('autopilot-toggle');
    setErrMsg(null);
    try {
      const res = await consoleApi.setAppWorkersAutopilot({ running: nextRunning });
      setWorkersData(res);
      await loadWorkforce();
      onExecuted();
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : '切换后台值守状态失败');
    } finally {
      setBusyKey(null);
    }
  };

  const relationLabel = (rel: RoleQueueEntrySummary['relation']): string => {
    if (rel === 'claimed') return '正在办理';
    if (rel === 'delegated_by_me') return '跨岗委派';
    if (rel === 'completed_by_me') return '已办结';
    return '待接单';
  };

  const roles = workforce?.roles || [];
  const canManage = Boolean(workforce?.can_manage);
  const emergencyHalt = Boolean(workforce?.emergency_halt);
  const valueUnitPrefix = meta.value_unit_label ?? '¥';
  const workersEnabled = Boolean(workersData?.enabled && workersData.workers.length > 0);
  const feedSteps =
    latestSteps.length > 0 ? latestSteps : workersData?.recent_runs || [];

  return (
    <div className="space-y-5" data-testid="app-workforce-page">
      {/* Global Circuit Breaker Banner */}
      <div
        data-testid="emergency-halt-banner"
        className={`flex flex-wrap items-center justify-between gap-4 rounded-xl border px-5 py-4 shadow-sm transition ${
          emergencyHalt
            ? 'border-rose-300 bg-rose-50 text-rose-950'
            : 'border-slate-200/80 bg-white text-slate-900'
        }`}
      >
        <div className="flex items-start gap-3">
          <div
            className={`mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl ${
              emergencyHalt ? 'bg-rose-600 text-white' : 'bg-emerald-50 text-emerald-700'
            }`}
          >
            {emergencyHalt ? (
              <ShieldAlert className="h-5 w-5" />
            ) : (
              <ShieldCheck className="h-5 w-5" />
            )}
          </div>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base font-bold">
                {emergencyHalt ? '已触发全局急停熔断' : '岗位数字员工协同编队'}
              </h2>
              <span
                className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                  emergencyHalt
                    ? 'bg-rose-600 text-white'
                    : 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200'
                }`}
              >
                {emergencyHalt ? '全员写入已安全暂停' : '全岗位规则护栏生效中'}
              </span>
            </div>
            <p className="mt-1 text-xs opacity-80">
              {emergencyHalt
                ? workforce?.halt_reason || '急停开关已激活，所有自动业务写入均保持零写入冻结状态。'
                : '可针对每个业务岗位独立调节自主度等级或随时拉下全局急停闸门。'}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-3">
          {!canManage && (
            <span className="text-[11px] font-medium text-slate-500">
              切换管理权限账号后可调节旋钮
            </span>
          )}
          <button
            type="button"
            data-testid="emergency-halt-toggle-btn"
            disabled={!canManage || busyKey === 'global-halt'}
            onClick={() =>
              applyUpdate('global-halt', {
                emergency_halt: !emergencyHalt,
                halt_reason: !emergencyHalt ? '管理层手动触发全局急停' : '',
              })
            }
            className={`inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs font-bold shadow-sm transition disabled:opacity-50 ${
              emergencyHalt
                ? 'bg-emerald-600 text-white hover:bg-emerald-700'
                : 'bg-rose-600 text-white hover:bg-rose-700'
            }`}
          >
            {emergencyHalt ? (
              <>
                <PlayCircle className="h-4 w-4" />
                <span>解除急停恢复运行</span>
              </>
            ) : (
              <>
                <AlertTriangle className="h-4 w-4" />
                <span>一键急停（全局熔断）</span>
              </>
            )}
          </button>
        </div>
      </div>

      {errMsg && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-800">
          {errMsg}
        </div>
      )}

      {workersEnabled && workersData && (
        <div
          data-testid="role-agent-workbench"
          className="space-y-4 rounded-xl border border-indigo-200/80 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]"
        >
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
            <div className="flex items-center gap-2.5">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-50 text-indigo-700 ring-1 ring-indigo-200">
                <Bot className="h-4 w-4" />
              </div>
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-sm font-bold text-slate-900">
                    自主接单岗位数字员工运行台
                  </h3>
                  <span
                    data-testid="role-agent-autopilot-badge"
                    className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ring-1 ${
                      workersData.autopilot?.running
                        ? 'bg-emerald-50 text-emerald-700 ring-emerald-200'
                        : 'bg-slate-100 text-slate-600 ring-slate-200'
                    }`}
                  >
                    <span
                      className={`h-1.5 w-1.5 rounded-full ${
                        workersData.autopilot?.running ? 'animate-pulse bg-emerald-500' : 'bg-slate-400'
                      }`}
                    />
                    <span>
                      {workersData.autopilot?.running
                        ? `后台值守运行中${
                            (workersData.autopilot.total_auto_rounds || 0) > 0
                              ? ` · 已巡检 ${workersData.autopilot.total_auto_rounds} 轮`
                              : ''
                          }`
                        : '手动巡检模式'}
                    </span>
                  </span>
                </div>
                <p className="text-[11px] text-slate-500">
                  各岗位按授权视图监听收件箱事件、自动安全预演、跨岗派单接力并在超限或急停时立即止步
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {canManage && (
                <button
                  type="button"
                  data-testid="role-agent-autopilot-toggle"
                  disabled={busyKey !== null}
                  onClick={handleToggleAutopilot}
                  className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold transition disabled:opacity-50 ${
                    workersData.autopilot?.running
                      ? 'border-amber-200 bg-amber-50 text-amber-800 hover:bg-amber-100'
                      : 'border-emerald-200 bg-emerald-50 text-emerald-700 hover:bg-emerald-100'
                  }`}
                >
                  {workersData.autopilot?.running ? (
                    <>
                      <PauseCircle className="h-3.5 w-3.5" />
                      <span>暂停后台值守</span>
                    </>
                  ) : (
                    <>
                      <PlayCircle className="h-3.5 w-3.5" />
                      <span>开启后台自动接单</span>
                    </>
                  )}
                </button>
              )}
              <button
                type="button"
                data-testid="role-agent-tick-once-btn"
                disabled={busyKey !== null}
                onClick={() => handleTickWorkers(1)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-800 transition hover:bg-slate-100 disabled:opacity-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${busyKey === 'tick-1' ? 'animate-spin' : ''}`} />
                <span>{busyKey === 'tick-1' ? '巡检中...' : '执行单轮巡检'}</span>
              </button>
              <button
                type="button"
                data-testid="role-agent-tick-relay-btn"
                disabled={busyKey !== null}
                onClick={() => handleTickWorkers(3)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm transition hover:bg-indigo-700 disabled:opacity-50"
              >
                <Zap className="h-3.5 w-3.5" />
                <span>
                  {busyKey === 'tick-3' ? '接力执行中...' : '唤醒岗位数字员工接力'}
                </span>
              </button>
            </div>
          </div>

          {workersData.quick_orders.length > 0 && (
            <div className="space-y-2 rounded-xl border border-slate-100 bg-slate-50/70 p-3">
              <div className="flex items-center justify-between text-[11px] font-semibold text-slate-600">
                <span className="inline-flex items-center gap-1.5">
                  <Send className="h-3 w-3 text-indigo-600" />
                  一键下达协同指令
                </span>
                {dispatchNotice && (
                  <span
                    data-testid="quick-order-notice"
                    className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-[11px] font-medium text-emerald-700 ring-1 ring-emerald-200"
                  >
                    {dispatchNotice}
                  </span>
                )}
              </div>
              <div className="grid grid-cols-1 gap-2 md:grid-cols-3">
                {workersData.quick_orders.map((q) => (
                  <button
                    key={q.preset_id}
                    type="button"
                    data-testid={`quick-order-${q.preset_id}`}
                    disabled={busyKey !== null}
                    onClick={() => handleDispatchQuickOrder(q.preset_id)}
                    className="flex flex-col items-start justify-between rounded-lg border border-slate-200 bg-white p-3 text-left transition hover:border-indigo-300 hover:bg-indigo-50/40 disabled:opacity-50"
                  >
                    <div className="flex w-full items-center justify-between gap-2">
                      <span className="text-xs font-bold text-slate-900">{q.title}</span>
                      {q.badge && (
                        <span className="shrink-0 rounded bg-indigo-50 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-700">
                          {q.badge}
                        </span>
                      )}
                    </div>
                    <span className="mt-1 text-[11px] leading-snug text-slate-500">
                      {q.subtitle}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}

          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {workersData.workers.map((w) => {
              const queueItems = w.work_items || [];
              const activeQueueCount = w.active_item_count ?? w.pending_count;
              const completedQueueCount = w.completed_item_count ?? 0;
              return (
                <div
                  key={w.worker_id}
                  data-testid={`role-worker-card-${w.worker_id}`}
                  className={`flex flex-col justify-between gap-2.5 rounded-xl border p-3.5 text-xs ${
                    w.halted
                      ? 'border-rose-200 bg-rose-50/40'
                      : 'border-slate-200/80 bg-slate-50/40'
                  }`}
                >
                  <div>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <ActorBadge meta={meta} actorId={w.actor_id} showStatus />
                        <code
                          data-testid={`role-worker-actor-id-${w.worker_id}`}
                          className="rounded border border-slate-200 bg-white px-1.5 py-0.5 font-mono text-[10px] text-slate-600"
                        >
                          {w.actor_id}
                        </code>
                        <span className="rounded bg-slate-200/70 px-1.5 py-0.5 text-[10px] font-semibold text-slate-700">
                          {w.role_label}
                        </span>
                      </div>
                      <div className="flex items-center gap-1.5">
                        <span className="rounded-full bg-indigo-50 px-2 py-0.5 font-mono text-[10px] font-semibold text-indigo-700 ring-1 ring-indigo-200">
                          在办 {activeQueueCount} · 完结 {completedQueueCount}
                        </span>
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                            w.halted
                              ? 'bg-rose-100 text-rose-700'
                              : 'bg-emerald-100 text-emerald-700'
                          }`}
                        >
                          {w.halted ? '已熔断暂停' : w.autonomy_mode}
                        </span>
                      </div>
                    </div>
                    <p className="mt-1.5 text-[11px] text-slate-500">{w.description}</p>
                  </div>

                  {/* Per-worker inbox penetration */}
                  <div
                    data-testid={`worker-queue-${w.worker_id}`}
                    className="space-y-1.5 rounded-lg border border-slate-200/70 bg-white/90 p-2.5"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[11px] font-semibold text-slate-700">
                        关联协同清单 ({queueItems.length})
                      </span>
                      <div className="flex items-center gap-2">
                        {onOpenAgentChat && (
                          <button
                            type="button"
                            data-testid={`worker-chat-btn-${w.worker_id}`}
                            onClick={() => onOpenAgentChat(w.actor_id, { autoAsk: true })}
                            className="inline-flex items-center gap-1 rounded-md bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-700 ring-1 ring-indigo-200 hover:bg-indigo-100"
                          >
                            <MessageSquare className="h-3 w-3" />
                            <span>对话问询</span>
                          </button>
                        )}
                        <button
                          type="button"
                          data-testid={`worker-open-inbox-${w.worker_id}`}
                          onClick={() =>
                            navigate(`/app/inbox?role=${encodeURIComponent(w.role)}`)
                          }
                          className="inline-flex items-center gap-1 text-[11px] font-semibold text-indigo-700 hover:text-indigo-900"
                        >
                          <span>进入该岗位收件箱</span>
                          <ArrowRight className="h-3 w-3" />
                        </button>
                      </div>
                    </div>
                    {queueItems.length === 0 ? (
                      <div className="py-1 text-[11px] text-slate-400">
                        当前无挂起协同事项
                      </div>
                    ) : (
                      <div className="space-y-1">
                        {queueItems.slice(0, 4).map((entry) => (
                          <button
                            key={entry.item_id}
                            type="button"
                            onClick={() =>
                              navigate(
                                `/app/inbox?role=${encodeURIComponent(
                                  entry.assignee_role || w.role
                                )}&focus=${encodeURIComponent(entry.item_id)}`
                              )
                            }
                            className="flex w-full items-center justify-between gap-2 rounded-md border border-slate-100 bg-slate-50/80 px-2 py-1 text-left transition hover:border-indigo-200 hover:bg-indigo-50/40"
                          >
                            <div className="flex min-w-0 items-center gap-1.5">
                              <span
                                className={`shrink-0 rounded px-1.5 py-0 text-[10px] font-medium ${
                                  entry.is_active
                                    ? 'bg-amber-100 text-amber-800'
                                    : 'bg-slate-200 text-slate-700'
                                }`}
                              >
                                {entry.status_label || entry.status}
                              </span>
                              <span className="shrink-0 text-[10px] text-indigo-700">
                                [{relationLabel(entry.relation)}]
                              </span>
                              <span className="truncate font-medium text-slate-800">
                                {entry.title}
                              </span>
                            </div>
                            <span className="shrink-0 font-mono text-[10px] text-slate-400">
                              {entry.item_id}
                            </span>
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
          </div>

          {feedSteps.length > 0 && (
            <div className="space-y-2">
              <div className="text-[11px] font-semibold text-slate-500">
                协同接单战报（最近 {feedSteps.length} 步）
              </div>
              <div
                data-testid="role-agent-run-feed"
                className="max-h-64 space-y-1.5 overflow-y-auto rounded-xl border border-slate-100 bg-slate-50/60 p-3"
              >
                {feedSteps.map((step) => {
                  const badge = OUTCOME_BADGE[step.outcome] || {
                    label: step.outcome,
                    cls: 'bg-slate-100 text-slate-700',
                  };
                  return (
                    <div
                      key={step.step_id}
                      data-testid={`role-step-${step.outcome}`}
                      className="flex flex-wrap items-start justify-between gap-2 rounded-lg border border-slate-200/70 bg-white px-3 py-2 text-xs"
                    >
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-slate-600">
                            第 {step.round_index} 轮
                          </span>
                          <ActorBadge
                            meta={meta}
                            actorId={step.actor_id}
                            compact
                          />
                          <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${badge.cls}`}>
                            {badge.label}
                          </span>
                          {step.item_id && (
                            <button
                              type="button"
                              onClick={() =>
                                navigate(
                                  `/app/inbox?role=${encodeURIComponent(
                                    step.target_assignee_role || step.actor_role
                                  )}&focus=${encodeURIComponent(step.item_id || '')}`
                                )
                              }
                              className="font-mono text-[10px] text-indigo-600 underline decoration-indigo-200 underline-offset-2 hover:text-indigo-900"
                            >
                              {step.item_id}
                            </button>
                          )}
                        </div>
                        <p className="mt-1 text-[11px] text-slate-700">{step.summary_zh}</p>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      )}

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:col-span-7">
          {roles.map((r) => {
            const firstAction = r.allowed_actions[0];
            return (
              <div
                key={r.role}
                data-testid={`workforce-role-${r.role}`}
                className={`flex flex-col justify-between rounded-xl border p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] ${
                  r.halted
                    ? 'border-rose-200 bg-rose-50/40'
                    : 'border-slate-200/80 bg-white'
                }`}
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-bold text-slate-900">{r.display_name}</span>
                    <div className="flex items-center gap-1.5">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                          emergencyHalt || r.halted
                            ? 'bg-rose-100 text-rose-700'
                            : 'bg-blue-50 text-blue-700'
                        }`}
                      >
                        {emergencyHalt ? '全局急停暂停' : r.halted ? '已单岗暂停' : '在岗值守'}
                      </span>
                      <button
                        type="button"
                        data-testid={`role-halt-toggle-${r.role}`}
                        disabled={!canManage || busyKey === `halt-${r.role}`}
                        onClick={() =>
                          applyUpdate(`halt-${r.role}`, {
                            role: r.role,
                            halted: !r.halted,
                          })
                        }
                        title={r.halted ? '恢复该岗位运行' : '暂停该岗位数字员工'}
                        className="rounded-lg border border-slate-200 bg-white p-1 text-slate-600 transition hover:bg-slate-50 disabled:opacity-40"
                      >
                        {r.halted ? (
                          <PlayCircle className="h-3.5 w-3.5 text-emerald-600" />
                        ) : (
                          <PauseCircle className="h-3.5 w-3.5 text-rose-600" />
                        )}
                      </button>
                    </div>
                  </div>

                  {/* 3-mode Autonomy Dial */}
                  <div className="mt-3 grid grid-cols-3 gap-1 rounded-lg bg-slate-100 p-1">
                    {MODE_OPTIONS.map((opt) => {
                      const active = r.mode === opt.mode;
                      return (
                        <button
                          key={opt.mode}
                          type="button"
                          title={opt.hint}
                          data-testid={`role-mode-${r.role}-${opt.mode}`}
                          disabled={!canManage || busyKey === `mode-${r.role}`}
                          onClick={() =>
                            applyUpdate(`mode-${r.role}`, {
                              role: r.role,
                              mode: opt.mode,
                              max_value: r.max_value,
                            })
                          }
                          className={`rounded-md px-2 py-1 text-[11px] font-semibold transition disabled:opacity-50 ${
                            active
                              ? 'bg-[#0F172A] text-white shadow-sm'
                              : 'text-slate-600 hover:bg-white/70 hover:text-slate-900'
                          }`}
                        >
                          {opt.label}
                        </button>
                      );
                    })}
                  </div>

                  <div className="mt-2.5 flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
                    {r.max_value != null && (
                      <span className="rounded bg-slate-50 px-1.5 py-0.5 font-mono text-slate-700 ring-1 ring-slate-200">
                        上限 {valueUnitPrefix}
                        {r.max_value.toLocaleString('zh-CN')}
                      </span>
                    )}
                    {r.masked_field_count > 0 && (
                      <span className="rounded bg-amber-50 px-1.5 py-0.5 text-amber-800">
                        {r.masked_field_count} 项敏感字段脱敏
                      </span>
                    )}
                  </div>

                  <div className="mt-2.5 grid grid-cols-3 gap-2 rounded-lg border border-slate-100 bg-slate-50/70 px-2.5 py-2 text-center text-[11px]">
                    <div>
                      <div className="text-slate-400">自动办结</div>
                      <div className="font-mono font-bold text-emerald-700">
                        {r.auto_committed_count}
                      </div>
                    </div>
                    <div>
                      <div className="text-slate-400">转交裁决</div>
                      <div className="font-mono font-bold text-amber-700">
                        {r.escalated_count}
                      </div>
                    </div>
                    <div>
                      <div className="text-slate-400">拦截保护</div>
                      <div className="font-mono font-bold text-rose-700">
                        {r.intercepted_count + r.halted_count}
                      </div>
                    </div>
                  </div>

                  <div className="mt-3 flex flex-wrap gap-1.5">
                    {r.allowed_actions.slice(0, 4).map((actName) => (
                      <button
                        key={actName}
                        type="button"
                        onClick={() => setSelectedAction(actName)}
                        className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:bg-blue-50 hover:text-blue-700"
                      >
                        {displayActionName(actName, meta.display)}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="mt-4 flex items-center justify-between border-t border-slate-100 pt-2.5 text-[11px] text-slate-500">
                  <span>授权业务：{r.allowed_action_count} 项</span>
                  {firstAction && (
                    <button
                      type="button"
                      onClick={() => setSelectedAction(firstAction)}
                      className="font-semibold text-blue-700 hover:underline"
                    >
                      快速发起办理 →
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>

        <div className="lg:col-span-5">
          <AutoActionForm
            meta={meta}
            schema={schema}
            actionName={selectedAction}
            allowActionSwitch
            mode="live"
            onExecuted={() => {
              onExecuted();
              loadWorkforce();
            }}
            onInspectObject={onInspectObject}
          />
        </div>
      </div>
    </div>
  );
};
