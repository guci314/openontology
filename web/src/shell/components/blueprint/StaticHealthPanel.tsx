import React from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  RefreshCw,
  ShieldCheck,
} from 'lucide-react';
import type { BlueprintStaticCheckResponse } from '../../../api/client';

interface StaticHealthPanelProps {
  result: BlueprintStaticCheckResponse | null;
  loading: boolean;
  error: string | null;
  collapsed?: boolean;
  onToggleCollapse?: () => void;
  onReRun?: () => void;
}

export const StaticHealthPanel: React.FC<StaticHealthPanelProps> = ({
  result,
  loading,
  error,
  collapsed = false,
  onToggleCollapse,
  onReRun,
}) => {
  if (loading) {
    return (
      <div
        data-testid="static-health-loading"
        className="flex items-center gap-3 rounded-xl border border-slate-200 bg-white px-5 py-4 text-xs text-slate-600 shadow-sm"
      >
        <RefreshCw className="h-4 w-4 animate-spin text-emerald-600" />
        <span>正在执行确定性静态健康体检（继承无环 / LSP / 外键 / 状态机 BFS / 绑定）...</span>
      </div>
    );
  }

  if (error) {
    return (
      <div
        data-testid="static-health-error"
        className="flex items-center justify-between rounded-xl border border-rose-200 bg-rose-50 px-5 py-3.5 text-xs text-rose-800"
      >
        <div className="flex items-center gap-2">
          <AlertTriangle className="h-4 w-4 shrink-0 text-rose-600" />
          <span>静态健康体检执行失败：{error}</span>
        </div>
        {onReRun && (
          <button
            type="button"
            onClick={onReRun}
            className="rounded-lg border border-rose-300 bg-white px-2.5 py-1 font-medium text-rose-700 hover:bg-rose-50"
          >
            重试
          </button>
        )}
      </div>
    );
  }

  if (!result) return null;

  const isHealthy = result.verdict === 'HEALTHY';
  const summary = result.summary;

  return (
    <div
      data-testid="static-health-panel"
      className={`rounded-xl border shadow-sm ${
        isHealthy
          ? 'border-emerald-200 bg-emerald-50/40'
          : 'border-rose-200 bg-rose-50/40'
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5">
        <div className="flex flex-wrap items-center gap-2.5">
          {isHealthy ? (
            <ShieldCheck className="h-5 w-5 text-emerald-600" />
          ) : (
            <AlertTriangle className="h-5 w-5 text-rose-600" />
          )}
          <span
            data-testid="static-health-verdict"
            className={`text-xs font-bold ${
              isHealthy ? 'text-emerald-900' : 'text-rose-900'
            }`}
          >
            {isHealthy
              ? '静态健康体检通过 · HEALTHY'
              : '静态体检发现结构异常 · ISSUES_FOUND'}
          </span>
          <span className="rounded-full bg-white px-2.5 py-0.5 font-mono text-[11px] font-medium text-slate-700 ring-1 ring-slate-200">
            {summary.passed_checks}/{summary.total_checks} 项通过 ·{' '}
            {summary.fsm_live_count}/{summary.fsm_checked_count} FSM 可达 ·{' '}
            {result.elapsed_ms.toFixed(1)} ms
            {result.cached ? ' · 缓存' : ''}
          </span>
        </div>

        <div className="flex items-center gap-2">
          {onReRun && (
            <button
              type="button"
              onClick={onReRun}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
            >
              <RefreshCw className="h-3 w-3" />
              重新体检
            </button>
          )}
          {onToggleCollapse && (
            <button
              type="button"
              data-testid="toggle-static-health-collapse"
              onClick={onToggleCollapse}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
            >
              {collapsed ? (
                <>
                  展开明细 <ChevronDown className="h-3.5 w-3.5" />
                </>
              ) : (
                <>
                  收起明细 <ChevronUp className="h-3.5 w-3.5" />
                </>
              )}
            </button>
          )}
        </div>
      </div>

      {!collapsed && (
        <div className="border-t border-slate-200/70 bg-white/90 px-5 py-4">
          <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2 lg:grid-cols-3">
            {result.checks.map((chk) => {
              const pass = chk.status === 'PASS';
              return (
                <div
                  key={chk.id}
                  data-testid={`static-check-item-${chk.id}`}
                  className={`rounded-lg border p-3 text-xs ${
                    pass
                      ? 'border-emerald-200/80 bg-emerald-50/30'
                      : 'border-rose-200 bg-rose-50/50'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-slate-900">{chk.label}</span>
                    <span
                      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-mono text-[10px] font-semibold ${
                        pass
                          ? 'bg-emerald-100 text-emerald-800'
                          : 'bg-rose-100 text-rose-800'
                      }`}
                    >
                      {pass ? (
                        <CheckCircle2 className="h-3 w-3" />
                      ) : (
                        <AlertTriangle className="h-3 w-3" />
                      )}
                      {chk.status}
                    </span>
                  </div>
                  <p className="mt-1.5 text-[11px] text-slate-600">{chk.detail}</p>
                  {chk.issues.length > 0 && (
                    <ul className="mt-2 space-y-1 border-t border-rose-200/60 pt-1.5 text-[11px] text-rose-800">
                      {chk.issues.map((iss, idx) => (
                        <li key={`${chk.id}-iss-${idx}`} className="font-mono text-[10px]">
                          [{iss.code}] {iss.target}: {iss.detail}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
};
