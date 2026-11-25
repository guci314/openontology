import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Navigate, NavLink, Route, Routes } from 'react-router-dom';
import {
  Activity,
  BarChart3,
  Bot,
  ChevronDown,
  ClipboardCheck,
  FileSearch,
  Sparkles,
  UserCheck,
  Users,
} from 'lucide-react';
import type {
  ActionSubmitResponse,
  ConsoleMeta,
  ObjectDeltaSummary,
  RecordInstance,
  SchemaCatalog,
  SurfaceId,
} from '../api/client';
import { consoleApi } from '../api/client';
import { AutoActionForm } from '../primitives/AutoActionForm';
import { AutoDiffCard } from '../primitives/AutoDiffCard';
import { AutoObjectView } from '../primitives/AutoObjectView';
import { displayEntityName } from '../shell/i18nErrorMap';
import type { DomainViewPack } from '../shell/packRegistry';
import { AuditPage } from '../shell/pages/AuditPage';
import { CockpitPage } from '../shell/pages/CockpitPage';
import { CustomerRoiView } from './customer/CustomerRoiView';
import { CustomerWorkforceView } from './customer/CustomerWorkforceView';
import { RoleAgentChatDrawer } from './customer/RoleAgentChatDrawer';
import { WorkQueueDiffPreview } from './customer/WorkQueueDiffPreview';

export interface CustomerShellProps {
  meta: ConsoleMeta;
  schema: SchemaCatalog;
  pack: DomainViewPack | null;
  brandTitle: string;
  brandSubtitle: string;
  enabledSurfaces: SurfaceId[];
  refreshTick: number;
  onRefresh: () => void;
  onSwitchActor: (actorId: string) => Promise<void>;
  onOpenAssistant: () => void;
  onInspectObject: (entityType: string, recordId: string) => void;
}

const AppLedgerView: React.FC<{
  meta: ConsoleMeta;
  schema: SchemaCatalog;
  pack: DomainViewPack | null;
  refreshTick: number;
}> = ({ meta, schema, pack, refreshTick }) => {
  const populatedTypes = useMemo(() => {
    const preferred = pack?.preferredTypes || [];
    const prefRank = new Map(preferred.map((n, i) => [n, i]));
    return schema.object_types
      .filter((t) => t.visible_count > 0)
      .sort((a, b) => {
        const ra = prefRank.get(a.name) ?? 999;
        const rb = prefRank.get(b.name) ?? 999;
        if (ra !== rb) return ra - rb;
        const aIsTx = a.fields.some((f) => f.name === 'status' || f.name === 'stage') ? 0 : 1;
        const bIsTx = b.fields.some((f) => f.name === 'status' || f.name === 'stage') ? 0 : 1;
        if (aIsTx !== bIsTx) return aIsTx - bIsTx;
        return b.visible_count - a.visible_count;
      });
  }, [schema, pack]);
  const [selectedType, setSelectedType] = useState<string>(populatedTypes[0]?.name || '');
  const [records, setRecords] = useState<RecordInstance[]>([]);
  const [selectedRecordId, setSelectedRecordId] = useState<string>('');

  useEffect(() => {
    if (!populatedTypes.some((t) => t.name === selectedType)) {
      setSelectedType(populatedTypes[0]?.name || '');
    }
  }, [populatedTypes, selectedType]);

  useEffect(() => {
    if (!selectedType) return;
    let active = true;
    consoleApi
      .listObjects(selectedType)
      .then((res) => {
        if (!active) return;
        const list = res.items || [];
        setRecords(list);
        if (list.length > 0 && !list.some((r) => r.object_id === selectedRecordId)) {
          setSelectedRecordId(list[0].object_id);
        }
      })
      .catch(() => {
        if (active) setRecords([]);
      });
    return () => {
      active = false;
    };
  }, [selectedType, meta.actor.actor_id, refreshTick, selectedRecordId]);

  const activeRecord = useMemo(
    () => records.find((r) => r.object_id === selectedRecordId) || null,
    [records, selectedRecordId]
  );

  return (
    <div className="space-y-5" data-testid="app-ledger-page">
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div className="lg:col-span-7">
          <AuditPage
            key={`ledger-audit-${meta.actor.actor_id}`}
            meta={meta}
            pack={pack}
            refreshTick={refreshTick}
            onInspectObject={(et, rid) => {
              setSelectedType(et);
              setSelectedRecordId(rid);
            }}
          />
        </div>

        <div className="space-y-4 lg:col-span-5">
          <div className="rounded-xl border border-slate-200/80 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-semibold text-slate-900">业务单据与关联凭证透视</span>
              <div className="flex flex-wrap gap-2">
                <select
                  aria-label="选择单据分类"
                  value={selectedType}
                  onChange={(e) => {
                    setSelectedType(e.target.value);
                    setSelectedRecordId('');
                  }}
                  className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-800"
                >
                  {populatedTypes.map((et) => (
                    <option key={et.name} value={et.name}>
                      {displayEntityName(et.name, meta.display)} ({et.visible_count})
                    </option>
                  ))}
                </select>
                {records.length > 0 && (
                  <select
                    aria-label="选择具体单据编号"
                    value={selectedRecordId}
                    onChange={(e) => setSelectedRecordId(e.target.value)}
                    className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 font-mono text-xs text-slate-800"
                  >
                    {records.slice(0, 30).map((r) => (
                      <option key={r.object_id} value={r.object_id}>
                        {r.object_id}
                      </option>
                    ))}
                  </select>
                )}
              </div>
            </div>

            {selectedType && selectedRecordId ? (
              <AutoObjectView
                meta={meta}
                schema={schema}
                entityType={selectedType}
                recordId={selectedRecordId}
                initialRecord={activeRecord}
                variant="card"
                onSelectObject={(et, rid) => {
                  setSelectedType(et);
                  setSelectedRecordId(rid);
                }}
              />
            ) : (
              <div className="py-8 text-center text-xs text-slate-400">
                当前权限下暂无可检视的业务单据记录
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

export const CustomerShell: React.FC<CustomerShellProps> = ({
  meta,
  schema,
  pack,
  brandTitle,
  brandSubtitle,
  refreshTick,
  onRefresh,
  onSwitchActor,
  onOpenAssistant,
  onInspectObject,
}) => {
  const [recentChanges, setRecentChanges] = useState<ObjectDeltaSummary[]>([]);
  const [actionOpen, setActionOpen] = useState(false);
  const [liveSyncTick, setLiveSyncTick] = useState(0);
  const [agentChatOpen, setAgentChatOpen] = useState(false);
  const [agentChatActorId, setAgentChatActorId] = useState<string>('');
  const [agentChatFocusId, setAgentChatFocusId] = useState<string>('');
  const [agentChatAutoAsk, setAgentChatAutoAsk] = useState<boolean>(false);
  const [agentChatTriggerSeq, setAgentChatTriggerSeq] = useState<number>(0);
  const [autopilotRunning, setAutopilotRunning] = useState<boolean>(
    Boolean(meta.autopilot?.running)
  );
  const lastWorkerSigRef = useRef<string>('');
  const prevCallerIdRef = useRef<string>(meta.actor.actor_id);

  useEffect(() => {
    if (prevCallerIdRef.current !== meta.actor.actor_id) {
      prevCallerIdRef.current = meta.actor.actor_id;
      setAgentChatOpen(false);
      setAgentChatActorId('');
      setAgentChatFocusId('');
      setAgentChatAutoAsk(false);
      setRecentChanges([]);
    }
  }, [meta.actor.actor_id]);

  const openAgentChat = (
    actorId: string,
    opts?: { focusItemId?: string; autoAsk?: boolean }
  ) => {
    setAgentChatActorId(actorId);
    setAgentChatFocusId(opts?.focusItemId || '');
    setAgentChatAutoAsk(Boolean(opts?.autoAsk));
    setAgentChatTriggerSeq((s) => s + 1);
    setAgentChatOpen(true);
  };

  useEffect(() => {
    setAutopilotRunning(Boolean(meta.autopilot?.running));
  }, [meta.autopilot?.running]);

  useEffect(() => {
    let active = true;
    const syncOnce = async (recordInitial: boolean) => {
      if (document.visibilityState === 'hidden') return;
      try {
        const res = await consoleApi.getAppWorkers();
        if (!active) return;
        const nextRunning = Boolean(res.enabled && res.autopilot?.running);
        setAutopilotRunning(nextRunning);
        const sig = [
          String(nextRunning),
          String(res.autopilot?.total_auto_rounds || 0),
          String(res.emergency_halt),
          String(res.recent_runs?.[0]?.step_id || ''),
          ...res.workers.map(
            (w) =>
              `${w.worker_id}:${w.pending_count}:${w.active_item_count ?? 0}:${
                w.completed_item_count ?? 0
              }:${w.status || ''}`
          ),
        ].join('|');
        if (lastWorkerSigRef.current && lastWorkerSigRef.current !== sig) {
          setLiveSyncTick((t) => t + 1);
        } else if (recordInitial && !lastWorkerSigRef.current) {
          lastWorkerSigRef.current = sig;
          return;
        }
        lastWorkerSigRef.current = sig;
      } catch {
        // silent background sync ignores transient errors
      }
    };

    if (!autopilotRunning) {
      if (meta.autopilot === undefined) {
        syncOnce(true);
      }
      return () => {
        active = false;
      };
    }

    syncOnce(true);
    const intervalId = window.setInterval(() => {
      syncOnce(false);
    }, 2500);
    return () => {
      active = false;
      window.clearInterval(intervalId);
    };
  }, [autopilotRunning, meta.autopilot, refreshTick]);

  const effectiveTick = refreshTick + liveSyncTick;

  const navCls = ({ isActive }: { isActive: boolean }) =>
    `inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg px-3 py-1.5 text-xs xl:text-sm font-medium transition ${
      isActive
        ? 'bg-[#0F172A] text-white shadow-sm'
        : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
    }`;

  return (
    <div className="min-h-screen bg-[#F6F8FB] text-slate-900" data-testid="customer-shell">
      <header className="sticky top-0 z-30 border-b border-slate-200/80 bg-white/95 backdrop-blur-md">
        <div className="mx-auto flex max-w-[1440px] flex-nowrap items-center justify-between gap-3 px-4 py-2.5 lg:px-6">
          <div className="flex min-w-0 items-center gap-2.5">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-[#0F172A] text-white shadow-sm">
              <Activity className="h-4 w-4" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h1 className="max-w-[220px] truncate text-sm font-bold tracking-tight text-slate-900 min-[1400px]:max-w-none">
                  {brandTitle}
                </h1>
                <span
                  data-testid="customer-status-badge"
                  className="inline-flex whitespace-nowrap rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700 ring-1 ring-emerald-200"
                >
                  在线运行中
                </span>
              </div>
              <p className="max-w-[220px] truncate text-[11px] text-slate-500 min-[1400px]:max-w-none">
                {brandSubtitle}
              </p>
            </div>
          </div>

          <nav className="flex shrink-0 items-center gap-1 rounded-xl bg-slate-100/80 p-1">
            <NavLink to="/app/inbox" className={navCls} data-testid="app-nav-inbox">
              <ClipboardCheck className="h-3.5 w-3.5 shrink-0 xl:h-4 xl:w-4" />
              <span>例外裁决</span>
            </NavLink>
            <NavLink to="/app/workforce" className={navCls} data-testid="app-nav-workforce">
              <Users className="h-3.5 w-3.5 shrink-0 xl:h-4 xl:w-4" />
              <span>数字员工</span>
            </NavLink>
            <NavLink to="/app/ledger" className={navCls} data-testid="app-nav-ledger">
              <FileSearch className="h-3.5 w-3.5 shrink-0 xl:h-4 xl:w-4" />
              <span>查账凭证</span>
            </NavLink>
            <NavLink to="/app/roi" className={navCls} data-testid="app-nav-roi">
              <BarChart3 className="h-3.5 w-3.5 shrink-0 xl:h-4 xl:w-4" />
              <span>经营战报</span>
            </NavLink>
          </nav>

          <div className="flex shrink-0 items-center gap-2">
            <button
              type="button"
              data-testid="app-open-assistant-btn"
              onClick={onOpenAssistant}
              className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-xl border border-blue-200 bg-blue-50/70 px-3 py-1.5 text-xs font-semibold text-blue-800 transition hover:bg-blue-100"
            >
              <Bot className="h-4 w-4 shrink-0" />
              <span>AI 业务助手</span>
            </button>

            {meta.demo_actor_switch && meta.demo_actors.length > 0 ? (
              <div className="relative flex items-center rounded-xl border border-slate-200 bg-white px-2.5 py-1 shadow-sm">
                <UserCheck className="mr-1.5 h-4 w-4 shrink-0 text-slate-500" />
                <select
                  aria-label="切换登录岗位账号"
                  data-testid="actor-switcher"
                  value={meta.actor.actor_id}
                  onChange={(e) => onSwitchActor(e.target.value)}
                  className="max-w-[160px] truncate appearance-none bg-transparent pr-5 text-xs font-semibold text-slate-900 focus:outline-none min-[1400px]:max-w-[230px]"
                >
                  {meta.demo_actors.map((prof) => (
                    <option key={prof.actor_id} value={prof.actor_id}>
                      {prof.display_name} · {prof.title}
                    </option>
                  ))}
                </select>
                <ChevronDown className="pointer-events-none absolute right-2 h-3.5 w-3.5 text-slate-400" />
              </div>
            ) : (
              <div className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700">
                <UserCheck className="h-3.5 w-3.5 text-emerald-600" />
                <span>{meta.actor.display_name}</span>
              </div>
            )}
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-[1440px] px-6 py-6">
        <Routes>
          <Route
            path="inbox"
            element={
              <div className="space-y-5" data-testid="app-inbox-page">
                <CockpitPage
                  key={`app-inbox-${meta.actor.actor_id}`}
                  meta={meta}
                  schema={schema}
                  pack={pack}
                  refreshTick={effectiveTick}
                  requireRejectReason
                  renderItemPreview={(item) => (
                    <WorkQueueDiffPreview
                      meta={meta}
                      itemId={item.object_id}
                      refreshTick={effectiveTick}
                      onInspectObject={onInspectObject}
                    />
                  )}
                  onRefresh={onRefresh}
                  onInspectObject={onInspectObject}
                  onOpenAgentChat={openAgentChat}
                />

                <div className="rounded-xl border border-slate-200/80 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-xs font-semibold text-slate-800">
                      <Sparkles className="h-4 w-4 text-blue-700" />
                      <span>快速发起受控业务办理（支持写前影响预演）</span>
                    </div>
                    <button
                      type="button"
                      data-testid="app-toggle-quick-action"
                      onClick={() => setActionOpen((v) => !v)}
                      className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100"
                    >
                      {actionOpen ? '收起办理表单' : '展开办理表单'}
                    </button>
                  </div>

                  {actionOpen && (
                    <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-12">
                      <div className="lg:col-span-6">
                        <AutoActionForm
                          meta={meta}
                          schema={schema}
                          allowActionSwitch
                          mode="live"
                          onInspectObject={onInspectObject}
                          onExecuted={(res) => {
                            const submitRes = res as ActionSubmitResponse;
                            if (submitRes.changes) {
                              setRecentChanges(submitRes.changes);
                            }
                            onRefresh();
                          }}
                        />
                      </div>
                      <div className="lg:col-span-6">
                        <AutoDiffCard
                          meta={meta}
                          changes={recentChanges}
                          title="最近一次办理影响回执"
                          emptyText="在左侧完成预演并提交业务后，此处将保留最近一次影响明细。"
                          onInspectObject={onInspectObject}
                        />
                      </div>
                    </div>
                  )}
                </div>
              </div>
            }
          />
          <Route
            path="workforce"
            element={
              <CustomerWorkforceView
                meta={meta}
                schema={schema}
                refreshTick={effectiveTick}
                onExecuted={onRefresh}
                onInspectObject={onInspectObject}
                onOpenAgentChat={openAgentChat}
              />
            }
          />
          <Route
            path="ledger"
            element={
              <AppLedgerView
                meta={meta}
                schema={schema}
                pack={pack}
                refreshTick={effectiveTick}
              />
            }
          />
          <Route
            path="roi"
            element={
              <CustomerRoiView
                meta={meta}
                schema={schema}
                pack={pack}
                refreshTick={refreshTick}
                onInspectObject={onInspectObject}
              />
            }
          />
          <Route path="*" element={<Navigate to="/app/inbox" replace />} />
        </Routes>
      </main>

      <RoleAgentChatDrawer
        key={meta.actor.actor_id}
        open={agentChatOpen}
        meta={meta}
        initialActorId={agentChatActorId}
        focusItemId={agentChatFocusId}
        autoAsk={agentChatAutoAsk}
        triggerSeq={agentChatTriggerSeq}
        onClose={() => setAgentChatOpen(false)}
      />
    </div>
  );
};
