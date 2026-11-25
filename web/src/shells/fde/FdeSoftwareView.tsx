import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  Cpu,
  HardDrive,
  Layers,
  Plug,
  RefreshCw,
  ShieldCheck,
} from 'lucide-react';
import type {
  ConsoleMeta,
  FdeDeviceLifecycleStatus,
  FdeSoftwareResponse,
} from '../../api/client';
import { consoleApi } from '../../api/client';

const LIFECYCLE_OPTIONS: Array<{
  status: FdeDeviceLifecycleStatus;
  label: string;
  badgeCls: string;
}> = [
  { status: 'MOUNTED', label: '已挂载 (MOUNTED)', badgeCls: 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200' },
  { status: 'DRAINING', label: '排空中 (DRAINING)', badgeCls: 'bg-amber-50 text-amber-800 ring-1 ring-amber-200' },
  { status: 'DETACHED', label: '已卸载 (DETACHED)', badgeCls: 'bg-slate-100 text-slate-700 ring-1 ring-slate-200' },
];

export interface FdeSoftwareViewProps {
  meta: ConsoleMeta;
  refreshTick: number;
  onChanged: () => void;
}

export const FdeSoftwareView: React.FC<FdeSoftwareViewProps> = ({
  meta,
  refreshTick,
  onChanged,
}) => {
  const [sw, setSw] = useState<FdeSoftwareResponse | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const loadSoftware = useCallback(async () => {
    if (!meta.capabilities.is_admin_ops) return;
    try {
      const res = await consoleApi.getFdeSoftware();
      setSw(res);
      setErrMsg(null);
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : '加载外部软件总线状态失败');
    }
  }, [meta.capabilities.is_admin_ops]);

  useEffect(() => {
    loadSoftware();
  }, [loadSoftware, meta.actor.actor_id, refreshTick]);

  if (!meta.capabilities.is_admin_ops) {
    return (
      <div
        data-testid="fde-software-page"
        className="rounded-xl border border-amber-200 bg-amber-50 p-6 text-sm text-amber-900"
      >
        <div data-testid="admin-page">
          当前角色「{meta.actor.title}」不具备 FDE 运维权限，请切换为管理员/财务总监账号。
        </div>
      </div>
    );
  }

  const handleSetStatus = async (deviceId: string, nextStatus: FdeDeviceLifecycleStatus) => {
    setBusyId(`${deviceId}:${nextStatus}`);
    setErrMsg(null);
    try {
      const updated = await consoleApi.setFdeSoftwareStatus(deviceId, nextStatus);
      setSw(updated);
      onChanged();
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : '切换外部驱动状态失败');
    } finally {
      setBusyId(null);
    }
  };

  const devices = sw?.devices || [];
  const routing = sw?.object_routing || [];
  const unbound = sw?.unbound_coupled_actions || [];
  const isCoupled = (sw?.world_mode || meta.world_mode) === 'coupled';

  return (
    <div className="space-y-5" data-testid="fde-software-page">
      <div data-testid="admin-page" className="space-y-5">
        {/* Top Mode Banner */}
        <div
          className={`flex flex-wrap items-center justify-between gap-4 rounded-xl border px-5 py-4 shadow-sm ${
            isCoupled
              ? 'border-sky-200 bg-sky-50/70 text-sky-950'
              : 'border-emerald-200 bg-emerald-50/60 text-emerald-950'
          }`}
        >
          <div className="flex items-center gap-3">
            <div
              className={`flex h-9 w-9 items-center justify-center rounded-xl ${
                isCoupled ? 'bg-sky-700 text-white' : 'bg-emerald-600 text-white'
              }`}
            >
              <Cpu className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-base font-bold">
                3 · 外部软件连接器装配台（DeviceDriverRegistry）
              </h2>
              <p className="text-xs opacity-85">
                {isCoupled
                  ? '外设耦合模式（Palantir 式外接主账）：受耦对象写入将排他路由至已挂载外部软件驱动并回读校验'
                  : 'MDA 独立内核模式（Standalone）：当前 0 外部寄生软件，所有业务对象由原生内核独立运行，可随时挂载 ERP / CRM / WMS 驱动'}
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={loadSoftware}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span>刷新总线状态</span>
          </button>
        </div>

        {errMsg && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-800">
            {errMsg}
          </div>
        )}

        {/* Mounted External Software Cards */}
        <div className="rounded-xl border border-slate-200/80 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-900">
              <Plug className="h-4 w-4 text-sky-700" />
              <span>已挂载外部软件驱动 ({devices.length})</span>
            </h3>
            <span className="text-[11px] text-slate-500">
              支持在线热拔插：MOUNTED（工作） / DRAINING（降级排空） / DETACHED（已卸载阻断）
            </span>
          </div>

          {devices.length === 0 ? (
            <div className="rounded-xl border border-dashed border-emerald-200 bg-emerald-50/40 p-6 text-center text-xs text-emerald-900">
              <ShieldCheck className="mx-auto h-7 w-7 text-emerald-600" />
              <div className="mt-2 font-semibold">当前 0 外部寄生软件，全部对象由原生内核独立运行</div>
              <p className="mt-1 text-emerald-700/80">
                当未来需要接管企业 ERP / CRM / WMS 时，只需注入 DeviceDriverRegistry 即可在此热切换生命周期与路由归属。
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              {devices.map((dev) => {
                const statusMeta =
                  LIFECYCLE_OPTIONS.find((o) => o.status === dev.status) || LIFECYCLE_OPTIONS[0];
                return (
                  <div
                    key={dev.device_id}
                    data-testid={`fde-device-${dev.device_id}`}
                    className="rounded-xl border border-slate-200 p-4 text-xs"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="flex items-center gap-2">
                          <HardDrive className="h-4 w-4 text-sky-700" />
                          <span className="text-sm font-bold text-slate-900">{dev.name}</span>
                        </div>
                        <div className="mt-0.5 font-mono text-[11px] text-slate-400">
                          {dev.device_id} · {dev.kind} · {dev.endpoint || 'inproc'}
                        </div>
                      </div>
                      <span
                        data-testid={`fde-device-badge-${dev.device_id}`}
                        className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${statusMeta.badgeCls}`}
                      >
                        {statusMeta.label}
                      </span>
                    </div>

                    <div className="mt-3 grid grid-cols-3 gap-1 rounded-lg bg-slate-100 p-1">
                      {LIFECYCLE_OPTIONS.map((opt) => {
                        const active = dev.status === opt.status;
                        return (
                          <button
                            key={opt.status}
                            type="button"
                            data-testid={`fde-device-status-${dev.device_id}-${opt.status}`}
                            disabled={!sw?.registry_bound || busyId === `${dev.device_id}:${opt.status}`}
                            onClick={() => handleSetStatus(dev.device_id, opt.status)}
                            className={`rounded-md px-2 py-1 text-[11px] font-semibold transition disabled:opacity-40 ${
                              active
                                ? 'bg-[#0F172A] text-white shadow-sm'
                                : 'text-slate-600 hover:bg-white'
                            }`}
                          >
                            {opt.status}
                          </button>
                        );
                      })}
                    </div>

                    <div className="mt-3 space-y-1 text-[11px] text-slate-600">
                      <div>
                        独占主权对象：
                        {dev.owned_object_types.length > 0
                          ? dev.owned_object_types.join(', ')
                          : '无'}
                      </div>
                      <div>
                        托管外部动作：
                        {dev.handled_actions.length > 0 ? dev.handled_actions.join(', ') : '无'}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Unbound coupled warning if any */}
        {unbound.length > 0 && isCoupled && (
          <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900">
            <div className="flex items-center gap-1.5 font-semibold">
              <AlertTriangle className="h-4 w-4 text-amber-600" />
              <span>尚未绑定活跃驱动的受耦动作（执行时将自动阻断）</span>
            </div>
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {unbound.map((u) => (
                <span
                  key={u.action}
                  className="rounded bg-white px-2 py-0.5 font-mono text-[11px] ring-1 ring-amber-200"
                >
                  {u.label} ({u.action})
                </span>
              ))}
            </div>
          </div>
        )}

        {/* M1 Object Ownership Routing Table */}
        <div className="rounded-xl border border-slate-200/80 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
          <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-900">
            <Layers className="h-4 w-4 text-slate-600" />
            <span>业务对象主权归属路由矩阵 ({routing.length})</span>
          </h3>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {routing.map((row) => (
              <div
                key={row.object_type}
                className="flex items-center justify-between rounded-lg border border-slate-100 bg-slate-50/70 px-3 py-2 text-xs"
              >
                <div className="min-w-0">
                  <div className="truncate font-semibold text-slate-800">{row.display_label}</div>
                  <div className="font-mono text-[10px] text-slate-400">{row.object_type}</div>
                </div>
                <span
                  className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                    row.owner_mode === 'coupled'
                      ? 'bg-sky-100 text-sky-800'
                      : 'bg-emerald-50 text-emerald-700'
                  }`}
                >
                  {row.device_name}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
};
