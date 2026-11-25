import React, { useEffect, useMemo, useState } from 'react';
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
  AuditResponse,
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
import {
  displayActionName,
  displayEntityName,
  displayRoleName,
} from '../shell/i18nErrorMap';
import type { DomainViewPack } from '../shell/packRegistry';
import { AuditPage } from '../shell/pages/AuditPage';
import { CockpitPage } from '../shell/pages/CockpitPage';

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

const AppWorkforceView: React.FC<{
  meta: ConsoleMeta;
  schema: SchemaCatalog;
  onExecuted: () => void;
  onInspectObject: (entityType: string, recordId: string) => void;
}> = ({ meta, schema, onExecuted, onInspectObject }) => {
  const [selectedAction, setSelectedAction] = useState<string>(schema.actions[0]?.name || '');

  return (
    <div className="space-y-5" data-testid="app-workforce-page">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200/80 bg-white px-5 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
        <div>
          <h2 className="text-base font-bold text-slate-900">岗位数字员工协同编队</h2>
          <p className="mt-0.5 text-xs text-slate-500">
            按企业岗位职责自动分工，小额常规业务自动办理，超限异常实时转交主管裁决
          </p>
        </div>
        <span className="rounded-full bg-emerald-50 px-3 py-1 text-xs font-semibold text-emerald-700 ring-1 ring-emerald-200">
          全岗位规则护栏生效中
        </span>
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:col-span-7">
          {schema.roles
            .filter((roleItem) => roleItem.declared && roleItem.name !== 'system')
            .map((roleItem) => {
              const label = displayRoleName(roleItem.name, meta.display);
              const firstAction = roleItem.allowed_actions[0];
              return (
                <div
                  key={roleItem.name}
                  data-testid={`workforce-role-${roleItem.name}`}
                  className="flex flex-col justify-between rounded-xl border border-slate-200/80 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]"
                >
                  <div>
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-sm font-bold text-slate-900">{label}</span>
                      <span className="rounded-full bg-blue-50 px-2 py-0.5 text-[11px] font-medium text-blue-700">
                        在岗值守
                      </span>
                    </div>
                    <p className="mt-1.5 text-xs text-slate-500">
                      按企业岗位权限自动办理授权单据
                      {roleItem.masked_fields.length > 0 ? ' · 敏感数据自动脱敏保护' : ''}
                    </p>
                  <div className="mt-3 flex flex-wrap gap-1.5">
                    {roleItem.allowed_actions.slice(0, 4).map((actName) => (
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
                  <span>授权业务：{roleItem.allowed_actions.length} 项</span>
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
            onExecuted={onExecuted}
            onInspectObject={onInspectObject}
          />
        </div>
      </div>
    </div>
  );
};

const AppRoiView: React.FC<{
  meta: ConsoleMeta;
  schema: SchemaCatalog;
  refreshTick: number;
}> = ({ meta, schema, refreshTick }) => {
  const [audit, setAudit] = useState<AuditResponse | null>(null);

  useEffect(() => {
    let active = true;
    consoleApi
      .getAudit()
      .then((res) => {
        if (active) setAudit(res);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [meta.actor.actor_id, refreshTick]);

  const totalVisible = useMemo(
    () => schema.object_types.reduce((acc, item) => acc + (item.visible_count || 0), 0),
    [schema]
  );

  const summary = audit?.summary || {
    total_runs: 0,
    committed: 0,
    rejected: 0,
    reverted: 0,
    external_dirty_writes: 0,
  };
  const autoCount = audit?.shadow_report?.auto_committed ?? summary.committed;
  const interceptCount = summary.rejected;

  return (
    <div className="space-y-5" data-testid="app-roi-page">
      <div className="rounded-xl border border-slate-200/80 bg-white px-5 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
        <h2 className="text-base font-bold text-slate-900">实时经营战报与风控成效</h2>
        <p className="mt-0.5 text-xs text-slate-500">
          汇总当前权限范围内的合规自动化办理量、风险拦截次数与业务零差错保障指标
        </p>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-200/80 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
          <div className="text-xs font-medium text-slate-500">在管业务单据规模</div>
          <div className="mt-2 font-mono text-2xl font-bold tabular-nums text-slate-900">
            {totalVisible} 条
          </div>
          <div className="mt-1 text-[11px] text-slate-400">
            覆盖 {schema.object_types.length} 类核心经营台账
          </div>
        </div>
        <div className="rounded-xl border border-slate-200/80 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
          <div className="text-xs font-medium text-slate-500">数字员工自动办结</div>
          <div className="mt-2 font-mono text-2xl font-bold tabular-nums text-emerald-700">
            {autoCount} 笔
          </div>
          <div className="mt-1 text-[11px] text-emerald-600">全流程合规放行</div>
        </div>
        <div className="rounded-xl border border-slate-200/80 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
          <div className="text-xs font-medium text-slate-500">风险拦截阻断次数</div>
          <div className="mt-2 font-mono text-2xl font-bold tabular-nums text-rose-700">
            {interceptCount} 次
          </div>
          <div className="mt-1 text-[11px] text-rose-600">异常写入全部提前止损</div>
        </div>
        <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 p-4 shadow-sm">
          <div className="text-xs font-medium text-emerald-800">核心账务零差错</div>
          <div className="mt-2 font-mono text-2xl font-bold tabular-nums text-emerald-700">
            {summary.external_dirty_writes} 笔脏写
          </div>
          <div className="mt-1 text-[11px] font-semibold text-emerald-700">
            ✓ 写前校验与原子审计闭环
          </div>
        </div>
      </div>

      <div className="rounded-xl border border-slate-200/80 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
        <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
          <BarChart3 className="h-4 w-4 text-blue-700" />
          <span>重点单据分布概览</span>
        </div>
        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {schema.object_types
            .filter((item) => item.visible_count > 0)
            .slice(0, 9)
            .map((item) => (
              <div
                key={item.name}
                className="flex items-center justify-between rounded-lg border border-slate-100 bg-slate-50/70 px-3.5 py-2.5 text-xs"
              >
                <span className="font-medium text-slate-700">
                  {displayEntityName(item.name, meta.display)}
                </span>
                <span className="font-mono font-bold tabular-nums text-slate-900">
                  {item.visible_count} 条
                </span>
              </div>
            ))}
        </div>
      </div>
    </div>
  );
};

const AppLedgerView: React.FC<{
  meta: ConsoleMeta;
  schema: SchemaCatalog;
  pack: DomainViewPack | null;
  refreshTick: number;
  onSelectObject: (entityType: string, recordId: string) => void;
}> = ({ meta, schema, pack, refreshTick, onSelectObject }) => {
  const populatedTypes = useMemo(
    () => schema.object_types.filter((t) => t.visible_count > 0),
    [schema]
  );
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
              onSelectObject(et, rid);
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
                  refreshTick={refreshTick}
                  onRefresh={onRefresh}
                  onInspectObject={onInspectObject}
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
              <AppWorkforceView
                meta={meta}
                schema={schema}
                onExecuted={onRefresh}
                onInspectObject={onInspectObject}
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
                refreshTick={refreshTick}
                onSelectObject={onInspectObject}
              />
            }
          />
          <Route
            path="roi"
            element={<AppRoiView meta={meta} schema={schema} refreshTick={refreshTick} />}
          />
          <Route path="*" element={<Navigate to="/app/inbox" replace />} />
        </Routes>
      </main>
    </div>
  );
};
