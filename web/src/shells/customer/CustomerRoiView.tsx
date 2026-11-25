import React, { useEffect, useState } from 'react';
import { BarChart3, ShieldCheck } from 'lucide-react';
import type { AppRoiSummaryResponse, ConsoleMeta, SchemaCatalog } from '../../api/client';
import { consoleApi } from '../../api/client';
import type { DomainViewPack } from '../../shell/packRegistry';

function formatSummaryMetric(metricField: string | null | undefined, val: number): string {
  if (!metricField) return String(val);
  if (metricField.endsWith('_cents') || metricField.includes('amount') || metricField.includes('value')) {
    return `¥${val.toLocaleString('zh-CN', { maximumFractionDigits: 2 })}`;
  }
  return val.toLocaleString('zh-CN', { maximumFractionDigits: 2 });
}

export interface CustomerRoiViewProps {
  meta: ConsoleMeta;
  schema: SchemaCatalog;
  pack: DomainViewPack | null;
  refreshTick: number;
  onInspectObject: (entityType: string, recordId: string) => void;
}

export const CustomerRoiView: React.FC<CustomerRoiViewProps> = ({
  meta,
  schema,
  pack,
  refreshTick,
  onInspectObject,
}) => {
  const [roi, setRoi] = useState<AppRoiSummaryResponse | null>(null);

  useEffect(() => {
    let active = true;
    consoleApi
      .getAppRoiSummary()
      .then((res) => {
        if (active) setRoi(res);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [meta.actor.actor_id, refreshTick]);

  const summary = roi?.summary || {
    total_visible_records: 0,
    visible_categories: 0,
    committed_count: 0,
    auto_committed_count: 0,
    escalated_count: 0,
    rejected_count: 0,
    reverted_count: 0,
    halted_count: 0,
    external_dirty_writes: 0,
  };
  const objectSummaries = roi?.object_summaries || [];
  const KpiBar = pack?.KpiBar;

  return (
    <div className="space-y-5" data-testid="app-roi-page">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200/80 bg-white px-5 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
        <div>
          <h2 className="text-base font-bold text-slate-900">实时经营战报与风控成效</h2>
          <p className="mt-0.5 text-xs text-slate-500">
            按当前登录岗位数据范围实时统计台账规模、自动办结量、风险拦截次数与核心零差错指标
          </p>
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-full bg-blue-50 px-3 py-1 text-xs font-semibold text-blue-700 ring-1 ring-blue-200">
          <ShieldCheck className="h-3.5 w-3.5" />
          已执行 {roi?.sql_queries_executed ?? 0} 次权限校验汇总查询
        </span>
      </div>

      {KpiBar && (
        <KpiBar
          meta={meta}
          schema={schema}
          refreshTick={refreshTick}
          onInspectObject={onInspectObject}
        />
      )}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div
          data-testid="roi-total-records"
          className="rounded-xl border border-slate-200/80 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]"
        >
          <div className="text-xs font-medium text-slate-500">在管业务单据规模</div>
          <div className="mt-2 font-mono text-2xl font-bold tabular-nums text-slate-900">
            {summary.total_visible_records} 条
          </div>
          <div className="mt-1 text-[11px] text-slate-400">
            覆盖 {summary.visible_categories} 类在管经营台账
          </div>
        </div>
        <div className="rounded-xl border border-slate-200/80 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
          <div className="text-xs font-medium text-slate-500">数字员工自动办结</div>
          <div className="mt-2 font-mono text-2xl font-bold tabular-nums text-emerald-700">
            {summary.auto_committed_count} 笔
          </div>
          <div className="mt-1 text-[11px] text-emerald-600">
            累计已提交 {summary.committed_count} 笔 · 转审 {summary.escalated_count} 笔
          </div>
        </div>
        <div className="rounded-xl border border-slate-200/80 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
          <div className="text-xs font-medium text-slate-500">风险拦截阻断次数</div>
          <div className="mt-2 font-mono text-2xl font-bold tabular-nums text-rose-700">
            {summary.rejected_count + summary.halted_count} 次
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
          <span>重点单据汇总分布</span>
        </div>
        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {objectSummaries.slice(0, 12).map((item) => (
            <div
              key={item.object_type}
              data-testid={`roi-summary-${item.object_type}`}
              className="flex items-center justify-between rounded-lg border border-slate-100 bg-slate-50/70 px-3.5 py-2.5 text-xs"
            >
              <div>
                <div className="font-medium text-slate-700">{item.display_label}</div>
                {item.metric_total != null && (
                  <div className="mt-0.5 font-mono text-[11px] text-slate-500">
                    汇总：{formatSummaryMetric(item.metric_field, item.metric_total)}
                  </div>
                )}
              </div>
              <span className="font-mono font-bold tabular-nums text-slate-900">
                {item.record_count} 条
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
