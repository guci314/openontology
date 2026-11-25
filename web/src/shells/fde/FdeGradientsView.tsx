import React, { useCallback, useEffect, useState } from 'react';
import {
  Check,
  Code2,
  Copy,
  GitCompareArrows,
  RefreshCw,
  ShieldAlert,
} from 'lucide-react';
import type {
  ConsoleMeta,
  FdeGradientsResponse,
  FdePytestFixtureResponse,
} from '../../api/client';
import { consoleApi } from '../../api/client';
import { AutoDiffCard } from '../../primitives/AutoDiffCard';
import { formatLocalTime } from '../../shell/i18nErrorMap';

export interface FdeGradientsViewProps {
  meta: ConsoleMeta;
  refreshTick: number;
}

export const FdeGradientsView: React.FC<FdeGradientsViewProps> = ({
  meta,
  refreshTick,
}) => {
  const [data, setData] = useState<FdeGradientsResponse | null>(null);
  const [fixtures, setFixtures] = useState<Record<string, FdePytestFixtureResponse>>({});
  const [expandedDiffs, setExpandedDiffs] = useState<Record<string, boolean>>({});
  const [busyId, setBusyId] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const loadGradients = useCallback(async () => {
    if (!meta.capabilities.is_admin_ops) return;
    try {
      const res = await consoleApi.getFdeGradients();
      setData(res);
      setErrMsg(null);
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : '加载偏差与梯度列表失败');
    }
  }, [meta.capabilities.is_admin_ops]);

  useEffect(() => {
    loadGradients();
  }, [loadGradients, meta.actor.actor_id, refreshTick]);

  if (!meta.capabilities.is_admin_ops) {
    return (
      <div
        data-testid="fde-gradients-page"
        className="rounded-xl border border-amber-200 bg-amber-50 p-6 text-sm text-amber-900"
      >
        当前角色「{meta.actor.title}」不具备 FDE 运维权限，请切换为管理员/财务总监账号。
      </div>
    );
  }

  const handleGenerateFixture = async (entryId: string) => {
    setBusyId(entryId);
    setErrMsg(null);
    try {
      const res = await consoleApi.getFdePytestFixture(entryId);
      setFixtures((prev) => ({ ...prev, [entryId]: res }));
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : '生成 pytest 回归夹具失败');
    } finally {
      setBusyId(null);
    }
  };

  const handleCopy = async (entryId: string, code: string) => {
    try {
      await navigator.clipboard.writeText(code);
      setCopiedId(entryId);
      window.setTimeout(() => setCopiedId((cur) => (cur === entryId ? null : cur)), 1500);
    } catch {
      // ignore clipboard restrictions in headless context
    }
  };

  const feedback = data?.feedback_entries || [];
  const deviations = data?.runtime_deviations || [];
  const summary = data?.summary || {
    total_count: 0,
    open_feedback_count: 0,
    adopted_count: 0,
    runtime_intercept_count: 0,
  };

  return (
    <div className="space-y-5" data-testid="fde-gradients-page">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200/80 bg-white px-5 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-amber-50 text-amber-700 ring-1 ring-amber-200">
            <GitCompareArrows className="h-5 w-5" />
          </div>
          <div>
            <h2 className="text-base font-bold text-slate-900">
              4 · 偏差诊断与确定性 pytest 回归夹具工坊
            </h2>
            <p className="text-xs text-slate-500">
              汇总客户侧驳回梯度与运行期拦截/急停信号，零 LLM 一键合成可通过语法校验的 pytest 回归用例
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={loadGradients}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          <span>刷新信号</span>
        </button>
      </div>

      {/* Summary Cards */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="rounded-xl border border-slate-200/80 bg-white p-4 text-xs shadow-sm">
          <div className="text-slate-500">全链路偏差与梯度总数</div>
          <div className="mt-1 font-mono text-xl font-bold text-slate-900">
            {summary.total_count} 条
          </div>
        </div>
        <div className="rounded-xl border border-amber-200 bg-amber-50/60 p-4 text-xs">
          <div className="text-amber-700">待分诊驳回信号</div>
          <div className="mt-1 font-mono text-xl font-bold text-amber-900">
            {summary.open_feedback_count} 条
          </div>
        </div>
        <div className="rounded-xl border border-emerald-200 bg-emerald-50/60 p-4 text-xs">
          <div className="text-emerald-700">已采纳进核心模型</div>
          <div className="mt-1 font-mono text-xl font-bold text-emerald-800">
            {summary.adopted_count} 条
          </div>
        </div>
        <div className="rounded-xl border border-rose-200 bg-rose-50/60 p-4 text-xs">
          <div className="text-rose-700">运行期红线 / 急停拦截</div>
          <div className="mt-1 font-mono text-xl font-bold text-rose-800">
            {summary.runtime_intercept_count} 条
          </div>
        </div>
      </div>

      {errMsg && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-800">
          {errMsg}
        </div>
      )}

      {/* Feedback Entries Section */}
      <div className="space-y-3">
        <h3 className="text-sm font-semibold text-slate-900">
          一线业务驳回与反馈梯度 ({feedback.length})
        </h3>
        {feedback.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-200 bg-white px-6 py-8 text-center text-xs text-slate-400">
            暂无来自 /app 端的一线驳回梯度信号
          </div>
        ) : (
          feedback.map((item) => {
            const fixture = fixtures[item.entry_id];
            const showDiff = Boolean(expandedDiffs[item.entry_id]);
            return (
              <div
                key={item.entry_id}
                data-testid={`fde-gradient-entry-${item.entry_id}`}
                className="rounded-xl border border-slate-200/80 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono font-bold text-slate-800">{item.entry_id}</span>
                    <span className="rounded bg-slate-100 px-2 py-0.5 font-medium text-slate-700">
                      {item.actor_role_label} ({item.actor_id})
                    </span>
                    <span className="text-slate-600">{item.action_label}</span>
                    {(() => {
                      const st = item.triage_status;
                      const badgeMap: Record<string, { label: string; cls: string }> = {
                        OPEN: {
                          label: '待分诊 · OPEN',
                          cls: 'bg-amber-50 text-amber-800 ring-1 ring-amber-200',
                        },
                        ADOPTED_FOR_M1: {
                          label: '已采纳进M1 · ADOPTED_FOR_M1',
                          cls: 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200',
                        },
                        KEPT_AS_OVERLAY: {
                          label: '保留为Overlay · KEPT_AS_OVERLAY',
                          cls: 'bg-blue-50 text-blue-700 ring-1 ring-blue-200',
                        },
                        DISMISSED: {
                          label: '已归档 · DISMISSED',
                          cls: 'bg-slate-100 text-slate-600 ring-1 ring-slate-200',
                        },
                      };
                      const b = badgeMap[st] || {
                        label: st,
                        cls: 'bg-slate-100 text-slate-700 ring-1 ring-slate-200',
                      };
                      return (
                        <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${b.cls}`}>
                          {b.label}
                        </span>
                      );
                    })()}
                  </div>
                  <div className="flex items-center gap-2">
                    {item.diff_summary.length > 0 && (
                      <button
                        type="button"
                        onClick={() =>
                          setExpandedDiffs((prev) => ({
                            ...prev,
                            [item.entry_id]: !prev[item.entry_id],
                          }))
                        }
                        className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-100"
                      >
                        {showDiff ? '收起预演快照' : '展开变更快照'}
                      </button>
                    )}
                    <button
                      type="button"
                      data-testid={`fde-gen-fixture-${item.entry_id}`}
                      disabled={busyId === item.entry_id}
                      onClick={() => handleGenerateFixture(item.entry_id)}
                      className="inline-flex items-center gap-1 rounded-lg bg-[#0F172A] px-3 py-1 font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
                    >
                      <Code2 className="h-3.5 w-3.5" />
                      <span>生成 pytest 回归夹具</span>
                    </button>
                  </div>
                </div>
                <p className="mt-2 rounded-lg bg-rose-50/60 px-3 py-2 text-rose-950">
                  驳回原因：{item.reason}
                </p>
                {showDiff && item.diff_summary.length > 0 && (
                  <div className="mt-3">
                    <AutoDiffCard meta={meta} changes={item.diff_summary} compact />
                  </div>
                )}
                {fixture && (
                  <div className="mt-3 overflow-hidden rounded-xl border border-slate-800 bg-slate-950 text-slate-100">
                    <div className="flex items-center justify-between border-b border-slate-800 px-3 py-1.5 text-[11px] text-slate-400">
                      <span className="font-mono">{fixture.filename}</span>
                      <button
                        type="button"
                        onClick={() => handleCopy(item.entry_id, fixture.code)}
                        className="inline-flex items-center gap-1 rounded bg-slate-800 px-2 py-0.5 text-slate-200 hover:bg-slate-700"
                      >
                        {copiedId === item.entry_id ? (
                          <>
                            <Check className="h-3 w-3 text-emerald-400" />
                            <span>已复制</span>
                          </>
                        ) : (
                          <>
                            <Copy className="h-3 w-3" />
                            <span>复制代码</span>
                          </>
                        )}
                      </button>
                    </div>
                    <pre
                      data-testid="fde-pytest-fixture-code"
                      className="overflow-x-auto p-3 font-mono text-[11px] leading-relaxed"
                    >
                      {fixture.code}
                    </pre>
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>

      {/* Runtime Deviations Section */}
      <div className="space-y-3">
        <h3 className="text-sm font-semibold text-slate-900">
          运行期规则拦截 / 急停偏差 ({deviations.length})
        </h3>
        {deviations.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-200 bg-white px-6 py-8 text-center text-xs text-slate-400">
            当前运行期内暂无失败/拦截动作记录
          </div>
        ) : (
          deviations.map((dev) => {
            const fixture = fixtures[dev.entry_id];
            return (
              <div
                key={dev.entry_id}
                data-testid={`fde-gradient-entry-${dev.entry_id}`}
                className="rounded-xl border border-slate-200/80 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <ShieldAlert className="h-4 w-4 text-rose-600" />
                    <span className="font-mono font-bold text-slate-800">{dev.entry_id}</span>
                    <span className="rounded bg-rose-50 px-2 py-0.5 font-semibold text-rose-700">
                      {dev.error_code || dev.outcome}
                    </span>
                    <span className="text-slate-600">
                      {dev.action_label} · {dev.actor_role_label} ({dev.actor_id})
                    </span>
                    <span className="font-mono text-[10px] text-slate-400">
                      {formatLocalTime(dev.recorded_at)}
                    </span>
                  </div>
                  <button
                    type="button"
                    data-testid={`fde-gen-fixture-${dev.entry_id}`}
                    disabled={busyId === dev.entry_id}
                    onClick={() => handleGenerateFixture(dev.entry_id)}
                    className="inline-flex items-center gap-1 rounded-lg bg-[#0F172A] px-3 py-1 font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
                  >
                    <Code2 className="h-3.5 w-3.5" />
                    <span>生成 pytest 回归夹具</span>
                  </button>
                </div>
                {dev.error && (
                  <p className="mt-2 font-mono text-[11px] text-slate-600">{dev.error}</p>
                )}
                {fixture && (
                  <div className="mt-3 overflow-hidden rounded-xl border border-slate-800 bg-slate-950 text-slate-100">
                    <div className="flex items-center justify-between border-b border-slate-800 px-3 py-1.5 text-[11px] text-slate-400">
                      <span className="font-mono">{fixture.filename}</span>
                      <button
                        type="button"
                        onClick={() => handleCopy(dev.entry_id, fixture.code)}
                        className="inline-flex items-center gap-1 rounded bg-slate-800 px-2 py-0.5 text-slate-200 hover:bg-slate-700"
                      >
                        {copiedId === dev.entry_id ? (
                          <>
                            <Check className="h-3 w-3 text-emerald-400" />
                            <span>已复制</span>
                          </>
                        ) : (
                          <>
                            <Copy className="h-3 w-3" />
                            <span>复制代码</span>
                          </>
                        )}
                      </button>
                    </div>
                    <pre
                      data-testid="fde-pytest-fixture-code"
                      className="overflow-x-auto p-3 font-mono text-[11px] leading-relaxed"
                    >
                      {fixture.code}
                    </pre>
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>
    </div>
  );
};
