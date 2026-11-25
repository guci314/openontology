import React, { useCallback, useEffect, useState } from 'react';
import { Link, Navigate, NavLink, Route, Routes, useLocation } from 'react-router-dom';
import {
  Activity,
  Archive,
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  FlaskConical,
  Layers,
  MessageSquarePlus,
  Network,
  Sparkles,
  UserCheck,
  Wrench,
} from 'lucide-react';
import type {
  BuilderFeedbackResponse,
  ConsoleMeta,
  GradientTriageStatus,
  SchemaCatalog,
  SurfaceId,
} from '../api/client';
import { consoleApi } from '../api/client';
import { AutoDiffCard } from '../primitives/AutoDiffCard';
import { formatLocalTime } from '../shell/i18nErrorMap';
import type { DomainViewPack } from '../shell/packRegistry';
import { BlueprintPage } from '../shell/pages/BlueprintPage';
import { SandboxPage } from '../shell/pages/SandboxPage';
import { SimulationTestBench } from './builder/SimulationTestBench';

const TRIAGE_STATUS_META: Record<
  GradientTriageStatus,
  { label: string; cls: string }
> = {
  OPEN: { label: '待分诊 · OPEN', cls: 'bg-amber-50 text-amber-800 ring-1 ring-amber-200' },
  ADOPTED_FOR_M1: {
    label: '已采纳进M1 · ADOPTED_FOR_M1',
    cls: 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200',
  },
  KEPT_AS_OVERLAY: {
    label: '保留为Overlay · KEPT_AS_OVERLAY',
    cls: 'bg-blue-50 text-blue-700 ring-1 ring-blue-200',
  },
  DISMISSED: { label: '已归档 · DISMISSED', cls: 'bg-slate-100 text-slate-600 ring-1 ring-slate-200' },
};

const BuilderFeedbackView: React.FC<{
  meta: ConsoleMeta;
  schema: SchemaCatalog;
  refreshTick: number;
  onInspectObject: (entityType: string, recordId: string) => void;
}> = ({ meta, schema, refreshTick, onInspectObject }) => {
  const [data, setData] = useState<BuilderFeedbackResponse | null>(null);
  const [statusFilter, setStatusFilter] = useState<string>('');
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [busyId, setBusyId] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const loadFeedback = useCallback(async () => {
    try {
      const res = await consoleApi.getBuilderFeedback(
        statusFilter ? { status: statusFilter } : undefined
      );
      setData(res);
      setErrMsg(null);
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : '加载梯度反馈账本失败');
    }
  }, [statusFilter]);

  useEffect(() => {
    loadFeedback();
  }, [loadFeedback, meta.actor.actor_id, refreshTick]);

  const handleTriage = async (entryId: string, status: GradientTriageStatus) => {
    setBusyId(entryId);
    setErrMsg(null);
    try {
      await consoleApi.triageBuilderFeedback(entryId, status, notes[entryId] || '');
      await loadFeedback();
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : '反馈分诊提交失败');
    } finally {
      setBusyId(null);
    }
  };

  const summary = data?.summary || {
    total_count: 0,
    open_count: 0,
    adopted_count: 0,
    overlay_count: 0,
    dismissed_count: 0,
  };
  const items = data?.items || [];

  return (
    <div className="space-y-5" data-testid="builder-feedback-page">
      <div className="rounded-xl border border-slate-200/80 bg-white p-6 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-slate-900">
              模型反馈与梯度演进工作台（GradientLedger）
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              自动汇总来自客户运行面（/app）一线驳回原因与偏离梯度，由架构师分诊采纳进核心 M1 规则或保留为租户 Overlay 扩展。
            </p>
          </div>
          <div className="flex flex-wrap gap-1.5 text-xs">
            {[
              { id: '', label: `全部 (${summary.total_count})` },
              { id: 'OPEN', label: `待分诊 (${summary.open_count})` },
              { id: 'ADOPTED_FOR_M1', label: `已采纳 (${summary.adopted_count})` },
              { id: 'KEPT_AS_OVERLAY', label: `Overlay (${summary.overlay_count})` },
              { id: 'DISMISSED', label: `已归档 (${summary.dismissed_count})` },
            ].map((tab) => (
              <button
                key={tab.id || 'all'}
                type="button"
                data-testid={`feedback-filter-${tab.id || 'ALL'}`}
                onClick={() => setStatusFilter(tab.id)}
                className={`rounded-lg px-2.5 py-1 font-medium transition ${
                  statusFilter === tab.id
                    ? 'bg-[#0F172A] text-white'
                    : 'border border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>

        <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-5">
          <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3 text-xs">
            <div className="text-slate-500">梯度总信号</div>
            <div className="mt-1 font-mono text-lg font-bold text-slate-900">
              {summary.total_count} 条
            </div>
          </div>
          <div className="rounded-lg border border-amber-200 bg-amber-50/60 p-3 text-xs">
            <div className="text-amber-700">待架构分诊</div>
            <div className="mt-1 font-mono text-lg font-bold text-amber-800">
              {summary.open_count} 条
            </div>
          </div>
          <div className="rounded-lg border border-emerald-200 bg-emerald-50/60 p-3 text-xs">
            <div className="text-emerald-700">采纳进 M1 核心</div>
            <div className="mt-1 font-mono text-lg font-bold text-emerald-800">
              {summary.adopted_count} 条
            </div>
          </div>
          <div className="rounded-lg border border-blue-200 bg-blue-50/60 p-3 text-xs">
            <div className="text-blue-700">租户 Overlay</div>
            <div className="mt-1 font-mono text-lg font-bold text-blue-800">
              {summary.overlay_count} 条
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3 text-xs">
            <div className="text-slate-500">当前契约规模</div>
            <div className="mt-1 font-mono text-lg font-bold text-slate-900">
              {schema.object_types.length} 类 / {schema.invariants.length} 红线
            </div>
          </div>
        </div>
      </div>

      {errMsg && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-800">
          {errMsg}
        </div>
      )}

      {items.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-200 bg-white px-6 py-12 text-center text-xs text-slate-500">
          当前筛选下暂无待分诊反馈信号。当业务端（/app/inbox）驳回事项或产生偏离信号时，将自动同步至此。
        </div>
      ) : (
        <div className="space-y-4">
          {items.map((item) => {
            const stMeta = TRIAGE_STATUS_META[item.triage_status] || TRIAGE_STATUS_META.OPEN;
            return (
              <div
                key={item.entry_id}
                data-testid={`feedback-entry-${item.entry_id}`}
                className="rounded-xl border border-slate-200/80 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <span className="font-mono font-bold text-slate-800">{item.entry_id}</span>
                    <span className="rounded bg-slate-100 px-2 py-0.5 font-medium text-slate-700">
                      {item.actor_role_label} ({item.actor_id})
                    </span>
                    <span className="text-slate-500">
                      动作：{item.action_label}
                      {item.target_object_id ? ` · ${item.target_object_label} (${item.target_object_id})` : ''}
                    </span>
                    {item.item_id && (
                      <span className="font-mono text-[11px] text-slate-400">
                        工单 {item.item_id}
                      </span>
                    )}
                  </div>
                  <span
                    data-testid={`feedback-status-${item.entry_id}`}
                    className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${stMeta.cls}`}
                  >
                    {stMeta.label}
                  </span>
                </div>

                <div className="mt-3 rounded-lg border border-rose-200/70 bg-rose-50/60 px-3.5 py-2.5 text-xs text-rose-950">
                  <span className="font-semibold">一线驳回原因：</span>
                  <span>{item.reason || '（无详细原因）'}</span>
                </div>

                {item.diff_summary && item.diff_summary.length > 0 && (
                  <div className="mt-3">
                    <AutoDiffCard
                      meta={meta}
                      changes={item.diff_summary}
                      compact
                      title="驳回前动作预演快照"
                      onInspectObject={onInspectObject}
                    />
                  </div>
                )}

                {item.triage_status !== 'OPEN' && (
                  <div
                    data-testid={`feedback-triage-summary-${item.entry_id}`}
                    className="mt-3 rounded-lg border border-emerald-200/80 bg-emerald-50/60 px-3.5 py-2 text-xs text-emerald-950"
                  >
                    <span className="font-semibold">
                      架构分诊结论（{item.triaged_by || 'architect'} ·{' '}
                      {formatLocalTime(item.triaged_at)}）：
                    </span>
                    <span>{item.triage_note || '已确认分诊结论'}</span>
                  </div>
                )}

                <div className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3">
                  <input
                    type="text"
                    data-testid={`triage-note-${item.entry_id}`}
                    value={notes[item.entry_id] ?? item.triage_note ?? ''}
                    onChange={(e) =>
                      setNotes((prev) => ({ ...prev, [item.entry_id]: e.target.value }))
                    }
                    placeholder="填写架构分诊备注（例如新增不变量校验条款或 Overlay 补丁思路）..."
                    className="min-w-[260px] flex-1 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-700 focus:border-violet-500 focus:bg-white focus:outline-none"
                  />
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      data-testid={`triage-adopt-${item.entry_id}`}
                      disabled={busyId === item.entry_id}
                      onClick={() => handleTriage(item.entry_id, 'ADOPTED_FOR_M1')}
                      className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-emerald-700 disabled:opacity-50"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      <span>采纳进核心模型</span>
                    </button>
                    <button
                      type="button"
                      data-testid={`triage-overlay-${item.entry_id}`}
                      disabled={busyId === item.entry_id}
                      onClick={() => handleTriage(item.entry_id, 'KEPT_AS_OVERLAY')}
                      className="inline-flex items-center gap-1 rounded-lg border border-blue-200 bg-blue-50 px-3 py-1.5 text-xs font-semibold text-blue-700 transition hover:bg-blue-100 disabled:opacity-50"
                    >
                      <Layers className="h-3.5 w-3.5" />
                      <span>保留为租户扩展</span>
                    </button>
                    <button
                      type="button"
                      data-testid={`triage-dismiss-${item.entry_id}`}
                      disabled={busyId === item.entry_id}
                      onClick={() => handleTriage(item.entry_id, 'DISMISSED')}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-600 transition hover:bg-slate-50 disabled:opacity-50"
                    >
                      <Archive className="h-3.5 w-3.5" />
                      <span>忽略归档</span>
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};

export interface BuilderShellProps {
  meta: ConsoleMeta;
  schema: SchemaCatalog;
  pack: DomainViewPack | null;
  enabledSurfaces: SurfaceId[];
  refreshTick: number;
  activeSandboxId: string | null;
  sandboxSyncTick: number;
  pendingPresetId: string | null;
  pendingSandboxId: string | null;
  onActiveSandboxChange: (sid: string | null) => void;
  onConsumePendingPreset: () => void;
  onConsumePendingSandbox: () => void;
  onPromotedToPrimary: () => void;
  onModelMutated?: () => void;
  onSwitchActor: (actorId: string) => Promise<void>;
  onOpenOntologyExpert: () => void;
  onOpenAssistant: () => void;
  onInspectObject: (entityType: string, recordId: string) => void;
}

export const BuilderShell: React.FC<BuilderShellProps> = ({
  meta,
  schema,
  pack,
  enabledSurfaces,
  refreshTick,
  activeSandboxId,
  sandboxSyncTick,
  pendingPresetId,
  pendingSandboxId,
  onActiveSandboxChange,
  onConsumePendingPreset,
  onConsumePendingSandbox,
  onPromotedToPrimary,
  onModelMutated,
  onSwitchActor,
  onOpenOntologyExpert,
  onOpenAssistant,
  onInspectObject,
}) => {
  const location = useLocation();
  const isModelRoute = location.pathname.startsWith('/builder/model');
  const hasApp = enabledSurfaces.includes('app');
  const hasFde = enabledSurfaces.includes('fde');
  const [thoughtLabTab, setThoughtLabTab] = useState<'all' | 'simtest' | 'sandbox'>('all');

  const navCls = ({ isActive }: { isActive: boolean }) =>
    `inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg px-2.5 xl:px-3 py-1.5 text-xs xl:text-sm font-medium transition ${
      isActive
        ? 'bg-[#0F172A] text-white shadow-sm'
        : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
    }`;

  return (
    <div className="min-h-screen bg-[#F6F8FB] text-slate-900" data-testid="builder-shell">
      <header className="sticky top-0 z-30 border-b border-slate-200/80 bg-white/95 backdrop-blur-md">
        <div className="mx-auto flex max-w-[1440px] flex-nowrap items-center justify-between gap-2 px-4 py-2.5 lg:px-6">
          <div className="flex min-w-0 items-center gap-2.5">
            <Link
              to="/"
              title="返回三界面入口"
              data-testid="builder-portal-home-link"
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-violet-700 text-white shadow-sm transition hover:bg-violet-800"
            >
              <Activity className="h-4 w-4" />
            </Link>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h1 className="max-w-[190px] truncate text-sm font-bold tracking-tight text-slate-900 min-[1400px]:max-w-none">
                  Builder · 语义建模工作台
                </h1>
                <span className="hidden whitespace-nowrap rounded-full bg-violet-50 px-2 py-0.5 text-[11px] font-medium text-violet-700 ring-1 ring-violet-200 min-[1400px]:inline-flex">
                  MDA · Code-First
                </span>
              </div>
              <p className="max-w-[190px] truncate text-[11px] text-slate-500 min-[1400px]:max-w-none">
                {meta.app_title}
              </p>
            </div>
          </div>

          <nav className="flex shrink-0 items-center gap-1 rounded-xl bg-slate-100/80 p-1">
            <NavLink to="/builder/model" className={navCls} data-testid="builder-nav-model">
              <Network className="h-3.5 w-3.5 shrink-0 xl:h-4 xl:w-4" />
              <span>模型透视</span>
            </NavLink>
            <NavLink
              to="/builder/thought-lab"
              className={navCls}
              data-testid="builder-nav-thought-lab"
            >
              <FlaskConical className="h-3.5 w-3.5 shrink-0 xl:h-4 xl:w-4" />
              <span>思想实验沙盘</span>
            </NavLink>
            <NavLink to="/builder/feedback" className={navCls} data-testid="builder-nav-feedback">
              <MessageSquarePlus className="h-3.5 w-3.5 shrink-0 xl:h-4 xl:w-4" />
              <span>反馈演进</span>
            </NavLink>
          </nav>

          <div className="flex shrink-0 items-center gap-1.5 xl:gap-2">
            {hasApp && (
              <Link
                to="/app/inbox"
                data-testid="builder-launch-app-btn"
                className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-xl bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white shadow-sm transition hover:bg-emerald-700"
              >
                <span>直接运行为业务软件</span>
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            )}

            {hasFde && (
              <Link
                to="/fde/org"
                data-testid="builder-switch-fde-btn"
                className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50"
              >
                <Wrench className="h-3.5 w-3.5 text-slate-500" />
                <span>FDE 台</span>
              </Link>
            )}

            {isModelRoute ? (
              <button
                type="button"
                data-testid="open-ontology-expert-btn"
                onClick={onOpenOntologyExpert}
                className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-xl border border-violet-200 bg-violet-50/80 px-2.5 py-1.5 text-xs font-semibold text-violet-800 transition hover:bg-violet-100"
              >
                <Sparkles className="h-4 w-4 shrink-0" />
                <span>AI 建模顾问</span>
              </button>
            ) : (
              <button
                type="button"
                data-testid="open-assistant-btn"
                onClick={onOpenAssistant}
                className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-xl border border-violet-200 bg-violet-50/80 px-2.5 py-1.5 text-xs font-semibold text-violet-800 transition hover:bg-violet-100"
              >
                <Sparkles className="h-4 w-4 shrink-0" />
                <span>AI 建模顾问</span>
              </button>
            )}

            {meta.demo_actor_switch && meta.demo_actors.length > 0 && (
              <div className="relative flex items-center rounded-xl border border-slate-200 bg-white px-2.5 py-1 shadow-sm">
                <UserCheck className="mr-1.5 h-4 w-4 shrink-0 text-slate-500" />
                <select
                  aria-label="切换视角角色"
                  data-testid="actor-switcher"
                  value={meta.actor.actor_id}
                  onChange={(e) => onSwitchActor(e.target.value)}
                  className="max-w-[150px] truncate appearance-none bg-transparent pr-5 text-xs font-semibold text-slate-900 focus:outline-none min-[1400px]:max-w-[210px]"
                >
                  {meta.demo_actors.map((prof) => (
                    <option key={prof.actor_id} value={prof.actor_id}>
                      {prof.display_name} · {prof.title}
                    </option>
                  ))}
                </select>
                <ChevronDown className="pointer-events-none absolute right-2 h-3.5 w-3.5 text-slate-400" />
              </div>
            )}
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-[1440px] px-6 py-6">
        <Routes>
          <Route
            path="model"
            element={
              <BlueprintPage
                key={`builder-model-${meta.actor.actor_id}`}
                meta={meta}
                pack={pack}
                refreshTick={refreshTick}
                onModelMutated={onModelMutated || onPromotedToPrimary}
              />
            }
          />
          <Route
            path="thought-lab"
            element={
              <div className="space-y-6" data-testid="builder-thought-lab-page">
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200/80 bg-white px-4 py-2.5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                  <div className="flex items-center gap-2 text-xs font-semibold text-slate-800">
                    <FlaskConical className="h-4 w-4 text-indigo-600" />
                    <span>Builder 思想实验与全模型仿真实验室</span>
                  </div>
                  <div className="flex flex-wrap items-center gap-1 rounded-xl bg-slate-100/80 p-1 text-xs">
                    {(
                      [
                        ['all', '全视图（仿真测试台 + 反事实推演）'],
                        ['simtest', '仅 M2 全模型闭环仿真'],
                        ['sandbox', '仅单步沙盘与方案比对'],
                      ] as const
                    ).map(([key, label]) => (
                      <button
                        key={key}
                        type="button"
                        data-testid={`thought-lab-tab-${key}`}
                        onClick={() => setThoughtLabTab(key)}
                        className={`rounded-lg px-3 py-1 font-medium transition ${
                          thoughtLabTab === key
                            ? 'bg-[#0F172A] text-white shadow-sm'
                            : 'text-slate-600 hover:text-slate-900'
                        }`}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                </div>

                {(thoughtLabTab === 'all' || thoughtLabTab === 'simtest') && (
                  <SimulationTestBench refreshTick={refreshTick} />
                )}

                {(thoughtLabTab === 'all' || thoughtLabTab === 'sandbox') && (
                  <SandboxPage
                    key={`builder-sandbox-${meta.actor.actor_id}`}
                    meta={meta}
                    schema={schema}
                    pack={pack}
                    activeSandboxId={activeSandboxId}
                    sandboxSyncTick={sandboxSyncTick}
                    onActiveSandboxChange={onActiveSandboxChange}
                    pendingPresetId={pendingPresetId}
                    onConsumePendingPreset={onConsumePendingPreset}
                    pendingSandboxId={pendingSandboxId}
                    onConsumePendingSandbox={onConsumePendingSandbox}
                    onPromotedToPrimary={onPromotedToPrimary}
                  />
                )}
              </div>
            }
          />
          <Route
            path="feedback"
            element={
              <BuilderFeedbackView
                meta={meta}
                schema={schema}
                refreshTick={refreshTick}
                onInspectObject={onInspectObject}
              />
            }
          />
          <Route path="*" element={<Navigate to="/builder/model" replace />} />
        </Routes>
      </main>
    </div>
  );
};
