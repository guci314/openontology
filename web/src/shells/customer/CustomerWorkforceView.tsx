import React, { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, PauseCircle, PlayCircle, ShieldAlert, ShieldCheck } from 'lucide-react';
import type {
  AppWorkforceResponse,
  AutonomyModeName,
  ConsoleMeta,
  SchemaCatalog,
  WorkforcePolicyUpdatePayload,
} from '../../api/client';
import { consoleApi } from '../../api/client';
import { AutoActionForm } from '../../primitives/AutoActionForm';
import { displayActionName } from '../../shell/i18nErrorMap';

const MODE_OPTIONS: Array<{ mode: AutonomyModeName; label: string; hint: string }> = [
  { mode: 'SHADOW', label: '实习观望', hint: '仅记录预演轨迹，不直接落库' },
  { mode: 'AUTO_UNDER_CEILING', label: '限额自动', hint: '低于授权限额自动办理，超限转审' },
  { mode: 'COPILOT_ESCALATE', label: '人工复核', hint: '全部转为待批协同事项人工拍板' },
];

export interface CustomerWorkforceViewProps {
  meta: ConsoleMeta;
  schema: SchemaCatalog;
  refreshTick: number;
  onExecuted: () => void;
  onInspectObject: (entityType: string, recordId: string) => void;
}

export const CustomerWorkforceView: React.FC<CustomerWorkforceViewProps> = ({
  meta,
  schema,
  refreshTick,
  onExecuted,
  onInspectObject,
}) => {
  const [workforce, setWorkforce] = useState<AppWorkforceResponse | null>(null);
  const [selectedAction, setSelectedAction] = useState<string>(schema.actions[0]?.name || '');
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const loadWorkforce = useCallback(async () => {
    try {
      const res = await consoleApi.getAppWorkforce();
      setWorkforce(res);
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
      onExecuted();
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : '策略更新未通过权限校验');
    } finally {
      setBusyKey(null);
    }
  };

  const roles = workforce?.roles || [];
  const canManage = Boolean(workforce?.can_manage);
  const emergencyHalt = Boolean(workforce?.emergency_halt);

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
                        上限 ¥{r.max_value.toLocaleString('zh-CN')}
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
