import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Bot, Cpu, Database, Eye, Play, ShieldAlert, Wrench, Zap } from 'lucide-react';
import type {
  ConsoleMeta,
  FdeAgentsResponse,
  FdeSightlineSqlResponse,
} from '../../api/client';
import { consoleApi } from '../../api/client';

export interface FdeAgentsViewProps {
  meta: ConsoleMeta;
  refreshTick: number;
}

export const FdeAgentsView: React.FC<FdeAgentsViewProps> = ({ meta, refreshTick }) => {
  const [agentsData, setAgentsData] = useState<FdeAgentsResponse | null>(null);
  const [selectedActorId, setSelectedActorId] = useState<string>(meta.actor.actor_id);
  const [sqlText, setSqlText] = useState<string>('');
  const [sqlResult, setSqlResult] = useState<FdeSightlineSqlResponse | null>(null);
  const [busy, setBusy] = useState(false);

  const loadAgents = useCallback(async () => {
    if (!meta.capabilities.is_admin_ops) return;
    try {
      const res = await consoleApi.getFdeAgents();
      setAgentsData(res);
      const firstHint = res.table_hints[0];
      if (firstHint && !sqlText) {
        setSqlText(`SELECT * FROM ${firstHint.table} LIMIT 5`);
      }
    } catch {
      // handled cleanly by empty state
    }
  }, [meta.capabilities.is_admin_ops, sqlText]);

  useEffect(() => {
    loadAgents();
  }, [loadAgents, meta.actor.actor_id, refreshTick]);

  const sampleActors = agentsData?.sample_actors || [];
  const selectedSample = useMemo(
    () => sampleActors.find((a) => a.actor_id === selectedActorId) || sampleActors[0] || null,
    [sampleActors, selectedActorId]
  );
  const actorByRole = useMemo(() => {
    const byRole = new Map<string, (typeof sampleActors)[number]>();
    for (const actor of sampleActors) {
      if (!byRole.has(actor.role)) {
        byRole.set(actor.role, actor);
      }
    }
    return byRole;
  }, [sampleActors]);

  const primaryHint = agentsData?.table_hints[0] || null;
  const maskedHint =
    agentsData?.table_hints.find((h) => h.masked_columns.length > 0) || primaryHint;

  if (!meta.capabilities.is_admin_ops) {
    return (
      <div
        data-testid="fde-agents-page"
        className="rounded-xl border border-amber-200 bg-amber-50 p-6 text-sm text-amber-900"
      >
        当前角色「{meta.actor.title}」不具备 FDE 运维权限，请切换为管理员/财务总监账号。
      </div>
    );
  }

  const executeSql = async (overrideSql?: string) => {
    const query = (overrideSql ?? sqlText).trim();
    if (!query) return;
    setBusy(true);
    try {
      const roleToUse = selectedSample?.role || meta.actor.role;
      const actorIdToUse = selectedSample?.actor_id || meta.actor.actor_id;
      const res = await consoleApi.runFdeSightlineSql({
        role: roleToUse,
        actor_id: actorIdToUse,
        sql: query,
      });
      setSqlResult(res);
    } finally {
      setBusy(false);
    }
  };

  const tickRoleWorkers = async () => {
    setBusy(true);
    try {
      await consoleApi.tickFdeWorkers({ max_rounds: 3 });
      await loadAgents();
    } finally {
      setBusy(false);
    }
  };

  const roleWorkers = agentsData?.role_workers;

  return (
    <div className="space-y-5" data-testid="fde-agents-page">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200/80 bg-white px-5 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-50 text-indigo-700 ring-1 ring-indigo-200">
            <Bot className="h-5 w-5" />
          </div>
          <div>
            <h2 className="text-base font-bold text-slate-900">
              2 · 岗位 Agent 能力边界与实时 Sightline 透视台
            </h2>
            <p className="text-xs text-slate-500">
              每个岗位 Agent 通过独立权限视图、自治档位与 MCP 只读/受控工具接入内核，支持实时 ANSI SQL 权限验真
            </p>
          </div>
        </div>
        <span className="rounded-full bg-indigo-50 px-3 py-1 text-xs font-semibold text-indigo-700 ring-1 ring-indigo-200">
          已配置 {agentsData?.agents.length ?? 0} 个岗位 Agent
        </span>
      </div>

      {roleWorkers?.enabled && roleWorkers.workers.length > 0 && (
        <div
          data-testid="fde-role-workers-panel"
          className="space-y-3 rounded-xl border border-indigo-200/80 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs">
              <Zap className="h-4 w-4 text-indigo-600" />
              <span className="font-bold text-slate-900">
                在线接单岗位 Worker 运行态
              </span>
              {roleWorkers.work_item_types && roleWorkers.work_item_types.length > 0 && (
                <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-600">
                  WorkItem: {roleWorkers.work_item_types.join(', ')}
                </span>
              )}
            </div>
            <button
              type="button"
              data-testid="fde-role-workers-tick-btn"
              disabled={busy}
              onClick={tickRoleWorkers}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              <Zap className="h-3.5 w-3.5" />
              <span>触发岗位 Agent 自动接力</span>
            </button>
          </div>
          <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
            {roleWorkers.workers.map((w) => (
              <div
                key={w.worker_id}
                className="flex items-center justify-between rounded-lg border border-slate-200/80 bg-slate-50/70 px-3 py-2 text-xs"
              >
                <div>
                  <span className="font-semibold text-slate-900">{w.display_name}</span>
                  <span className="ml-2 font-mono text-[10px] text-slate-500">
                    {w.actor_id} ({w.role})
                  </span>
                </div>
                <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-[10px] font-semibold text-indigo-700">
                  待办 {w.pending_count} · {w.halted ? '暂停' : w.autonomy_mode}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Left: Role Agent List & MCP Tooling */}
        <div className="space-y-3 lg:col-span-5">
          {(agentsData?.agents || []).map((ag) => (
            <div
              key={ag.role}
              data-testid={`fde-agent-role-${ag.role}`}
              role={actorByRole.has(ag.role) ? 'button' : undefined}
              tabIndex={actorByRole.has(ag.role) ? 0 : undefined}
              onClick={() => {
                const matched = actorByRole.get(ag.role);
                if (matched) setSelectedActorId(matched.actor_id);
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  const matched = actorByRole.get(ag.role);
                  if (matched) {
                    e.preventDefault();
                    setSelectedActorId(matched.actor_id);
                  }
                }
              }}
              className={`rounded-xl border p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] text-xs transition-colors ${
                selectedSample?.role === ag.role
                  ? 'border-indigo-400 bg-indigo-50/30 ring-1 ring-indigo-300/60'
                  : 'border-slate-200/80 bg-white'
              } ${actorByRole.has(ag.role) ? 'cursor-pointer hover:border-indigo-300' : ''}`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="text-sm font-bold text-slate-900">{ag.display_name}</span>
                  <span className="ml-2 font-mono text-[11px] text-slate-400">{ag.role}</span>
                </div>
                <div className="flex items-center gap-1.5">
                  <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-700">
                    {ag.autonomy_mode}
                  </span>
                  {ag.halted && (
                    <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-semibold text-rose-700">
                      暂停
                    </span>
                  )}
                </div>
              </div>

              <div className="mt-2 flex flex-wrap gap-2 text-[11px] text-slate-600">
                <span>可见表 {ag.visible_table_count}</span>
                <span>·</span>
                <span>可见记录 {ag.visible_record_count}</span>
                <span>·</span>
                <span>授权动作 {ag.allowed_action_count}</span>
                <span>·</span>
                <span className={ag.masked_field_count > 0 ? 'font-semibold text-amber-700' : ''}>
                  脱敏字段 {ag.masked_field_count}
                </span>
              </div>

              <div className="mt-2.5 flex flex-wrap gap-1">
                {ag.mcp_tools.map((t) => (
                  <span
                    key={t.name}
                    title={t.summary}
                    className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-mono text-[10px] ${
                      t.mode === 'governed_write'
                        ? 'bg-violet-50 text-violet-700 ring-1 ring-violet-200'
                        : t.mode === 'counterfactual'
                        ? 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200'
                        : 'bg-slate-100 text-slate-700'
                    }`}
                  >
                    <Wrench className="h-2.5 w-2.5" />
                    {t.name}
                  </span>
                ))}
              </div>
            </div>
          ))}
        </div>

        {/* Right: Real-time ANSI SQL Sightline Sandbox */}
        <div className="lg:col-span-7">
          <div className="sticky top-20 space-y-4 rounded-xl border border-slate-200/80 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
              <div className="flex items-center gap-2">
                <Eye className="h-4 w-4 text-indigo-700" />
                <div>
                  <h3 className="text-sm font-bold text-slate-900">
                    实时 Sightline 透视 · 只读 ANSI SQL 验真台
                  </h3>
                  <p className="text-[11px] text-slate-500">
                    直连内核 SQL 引擎：按目标视角实时过滤 RLS、列脱敏与防侧信道门禁
                  </p>
                </div>
              </div>

              <select
                aria-label="选择模拟视角账号"
                data-testid="fde-sightline-actor-select"
                value={selectedSample?.actor_id || selectedActorId}
                onChange={(e) => setSelectedActorId(e.target.value)}
                className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold text-slate-800"
              >
                {sampleActors.map((a) => (
                  <option key={a.actor_id} value={a.actor_id}>
                    {a.display_name} · {a.role_label} ({a.actor_id})
                  </option>
                ))}
              </select>
            </div>

            {/* Dynamic 1-click SQL Presets */}
            <div className="flex flex-wrap gap-2 text-xs">
              {primaryHint && (
                <button
                  type="button"
                  data-testid="fde-sql-preset-basic"
                  onClick={() => {
                    const q = `SELECT * FROM ${primaryHint.table} LIMIT 5`;
                    setSqlText(q);
                    executeSql(q);
                  }}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-100"
                >
                  <Database className="h-3 w-3 text-blue-600" />
                  查询 {primaryHint.display_label}
                </button>
              )}
              {maskedHint && maskedHint.masked_columns.length > 0 && (
                <>
                  <button
                    type="button"
                    data-testid="fde-sql-preset-masked"
                    onClick={() => {
                      const cols = maskedHint.sample_columns.join(', ');
                      const q = `SELECT ${cols} FROM ${maskedHint.table} LIMIT 5`;
                      setSqlText(q);
                      executeSql(q);
                    }}
                    className="inline-flex items-center gap-1 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1 font-medium text-amber-800 hover:bg-amber-100"
                  >
                    <Cpu className="h-3 w-3" />
                    查看脱敏列投影 ({maskedHint.display_label})
                  </button>
                  <button
                    type="button"
                    data-testid="fde-sql-preset-sidechannel"
                    onClick={() => {
                      const mc = maskedHint.masked_columns[0];
                      const q = `SELECT * FROM ${maskedHint.table} WHERE ${mc} IS NOT NULL LIMIT 5`;
                      setSqlText(q);
                      executeSql(q);
                    }}
                    className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1 font-medium text-rose-700 hover:bg-rose-100"
                  >
                    <ShieldAlert className="h-3 w-3" />
                    侧信道拦截演示 (WHERE {maskedHint.masked_columns[0]})
                  </button>
                </>
              )}
            </div>

            <div className="space-y-2">
              <textarea
                rows={3}
                data-testid="fde-sightline-sql-input"
                value={sqlText}
                onChange={(e) => setSqlText(e.target.value)}
                placeholder="输入只读 SELECT 语句..."
                className="w-full rounded-xl border border-slate-200 bg-slate-900 p-3 font-mono text-xs text-slate-100 focus:border-indigo-500 focus:outline-none"
              />
              <div className="flex items-center justify-between">
                <span className="text-[11px] text-slate-500">
                  当前模拟身份：
                  <span className="font-semibold text-slate-800">
                    {selectedSample?.display_name || meta.actor.display_name}
                  </span>{' '}
                  ({selectedSample?.role || meta.actor.role})
                </span>
                <button
                  type="button"
                  data-testid="fde-sightline-run-btn"
                  disabled={busy || !sqlText.trim()}
                  onClick={() => executeSql()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-[#0F172A] px-4 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
                >
                  <Play className="h-3.5 w-3.5" />
                  <span>{busy ? '执行中...' : '执行只读透视'}</span>
                </button>
              </div>
            </div>

            {sqlResult && (
              <div className="space-y-2">
                {!sqlResult.ok ? (
                  <div
                    data-testid="fde-sightline-blocked"
                    className="rounded-xl border border-rose-300 bg-rose-50 p-4 text-xs text-rose-900"
                  >
                    <div className="flex items-center gap-2 font-bold">
                      <ShieldAlert className="h-4 w-4 text-rose-600" />
                      <span>已安全阻断：{sqlResult.error_code}</span>
                    </div>
                    <p className="mt-1 font-mono text-[11px] opacity-90">{sqlResult.message}</p>
                  </div>
                ) : (
                  <div data-testid="fde-sightline-results" className="space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
                      <span>
                        返回 {sqlResult.row_count} 条可见记录
                        {sqlResult.truncated ? '（已截断）' : ''}
                      </span>
                      {sqlResult.masked_columns.length > 0 && (
                        <span className="rounded bg-amber-50 px-2 py-0.5 font-medium text-amber-800 ring-1 ring-amber-200">
                          已列级脱敏：{sqlResult.masked_columns.join(', ')}
                        </span>
                      )}
                    </div>
                    <div className="max-h-72 overflow-auto rounded-lg border border-slate-200">
                      <table className="min-w-full divide-y divide-slate-200 text-xs">
                        <thead className="bg-slate-50 font-mono text-[11px] text-slate-600">
                          <tr>
                            {sqlResult.columns.map((col) => (
                              <th key={col} className="whitespace-nowrap px-3 py-2 text-left">
                                {col}
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 font-mono text-[11px]">
                          {sqlResult.rows.length === 0 ? (
                            <tr>
                              <td
                                colSpan={Math.max(sqlResult.columns.length, 1)}
                                className="px-4 py-6 text-center font-sans text-slate-400"
                              >
                                该角色权限视角下无匹配行
                              </td>
                            </tr>
                          ) : (
                            sqlResult.rows.map((row, idx) => (
                              <tr key={idx}>
                                {sqlResult.columns.map((col) => {
                                  const raw = row[col];
                                  const isMaskedCol = sqlResult.masked_columns.some(
                                    (mc) => mc === col || mc.endsWith(`.${col}`)
                                  );
                                  const isMasked =
                                    raw === '***' || raw === '***MASKED***' || isMaskedCol;
                                  const displayVal = isMasked
                                    ? raw === '***' || raw === '***MASKED***'
                                      ? String(raw)
                                      : '***MASKED***'
                                    : raw === null || raw === undefined
                                      ? '—'
                                      : String(raw);
                                  return (
                                    <td
                                      key={col}
                                      title={
                                        isMasked
                                          ? `列级脱敏生效 (原始类型掩码值: ${String(raw)})`
                                          : undefined
                                      }
                                      className={`max-w-[200px] truncate whitespace-nowrap px-3 py-1.5 ${
                                        isMasked
                                          ? 'bg-amber-50/80 font-bold text-amber-700'
                                          : 'text-slate-700'
                                      }`}
                                    >
                                      {displayVal}
                                    </td>
                                  );
                                })}
                              </tr>
                            ))
                          )}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
