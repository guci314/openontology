import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  ArrowRight,
  Check,
  Copy,
  Cpu,
  Database,
  FileCode2,
  HardDrive,
  Layers,
  Plug,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  X,
} from 'lucide-react';
import type {
  ConsoleMeta,
  FdeDeviceLifecycleStatus,
  FdeDriverScaffoldResponse,
  FdeSoftwareResponse,
  ProsecutorAuditReport,
  ProsecutorPresetItem,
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
  const [scaffoldOpen, setScaffoldOpen] = useState(false);
  const [scafDeviceId, setScafDeviceId] = useState('external_bridge_01');
  const [scafSystemName, setScafSystemName] = useState('外部业务系统');
  const [scafKind, setScafKind] = useState('rest_api');
  const [scafEndpoint, setScafEndpoint] = useState('https://external-system.example.internal/api');
  const [scafOwnedTypes, setScafOwnedTypes] = useState('');
  const [scafActions, setScafActions] = useState('');
  const [scafBusy, setScafBusy] = useState(false);
  const [scafResult, setScafResult] = useState<FdeDriverScaffoldResponse | null>(null);
  const [scafErr, setScafErr] = useState<string | null>(null);
  const [copiedCode, setCopiedCode] = useState(false);
  const [prosecutorPresets, setProsecutorPresets] = useState<ProsecutorPresetItem[]>([]);
  const [prosecutorReport, setProsecutorReport] = useState<ProsecutorAuditReport | null>(null);
  const [prosecutorBusyId, setProsecutorBusyId] = useState<string | null>(null);
  const [prosecutorErr, setProsecutorErr] = useState<string | null>(null);
  const [customOpen, setCustomOpen] = useState(false);
  const [customSource, setCustomSource] = useState(
    'def execute(conn, rec_id):\n    conn.execute("UPDATE ext_primary_headers SET state = ? WHERE ext_id = ?", ("COMMITTED", rec_id))\n    # 漏写关联表 ext_movement_lines 或旁路修改 undeclared_shadow_log\n'
  );
  const [customMappedTables, setCustomMappedTables] = useState(
    'ext_primary_headers, ext_movement_lines'
  );

  const loadSoftware = useCallback(async () => {
    if (!meta.capabilities.is_admin_ops) return;
    try {
      const [res, presetsRes] = await Promise.all([
        consoleApi.getFdeSoftware(),
        consoleApi.getFdeProsecutorPresets(),
      ]);
      setSw(res);
      setProsecutorPresets(presetsRes.presets || []);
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

  const handleRunProsecutorPreset = async (presetId: string) => {
    setProsecutorBusyId(presetId);
    setProsecutorErr(null);
    try {
      const report = await consoleApi.runFdeProsecutorAudit({
        mode: 'preset',
        preset_id: presetId,
        auto_open_work_item: true,
      });
      setProsecutorReport(report);
      if (report.spawned_work_item_id) {
        onChanged();
      }
    } catch (err) {
      setProsecutorErr(err instanceof Error ? err.message : '适配器红队审计执行失败');
    } finally {
      setProsecutorBusyId(null);
    }
  };

  const handleRunCustomProsecutor = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!customSource.trim()) return;
    setProsecutorBusyId('custom');
    setProsecutorErr(null);
    const tables = customMappedTables
      .split(/[,\s]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    try {
      const report = await consoleApi.runFdeProsecutorAudit({
        mode: 'custom',
        driver_source: customSource,
        mapped_tables: tables,
        auto_open_work_item: true,
      });
      setProsecutorReport(report);
      if (report.spawned_work_item_id) {
        onChanged();
      }
    } catch (err) {
      setProsecutorErr(err instanceof Error ? err.message : '自定义驱动 AST 审计失败');
    } finally {
      setProsecutorBusyId(null);
    }
  };

  const openScaffoldModal = () => {
    setScafErr(null);
    setScaffoldOpen(true);
  };

  const handleGenerateScaffold = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!scafDeviceId.trim()) return;
    setScafBusy(true);
    setScafErr(null);
    try {
      const parseList = (raw: string) =>
        raw
          .split(/[,，\s]+/)
          .map((s) => s.trim())
          .filter(Boolean);
      const res = await consoleApi.generateFdeDriverScaffold({
        device_id: scafDeviceId.trim(),
        system_name: scafSystemName.trim(),
        kind: scafKind.trim() || 'rest_api',
        endpoint: scafEndpoint.trim(),
        owned_object_types: parseList(scafOwnedTypes),
        handled_actions: parseList(scafActions),
      });
      setScafResult(res);
    } catch (err) {
      setScafErr(err instanceof Error ? err.message : '生成外部驱动骨架失败');
    } finally {
      setScafBusy(false);
    }
  };

  const handleCopyScaffold = async () => {
    if (!scafResult?.code) return;
    try {
      await navigator.clipboard.writeText(scafResult.code);
      setCopiedCode(true);
      setTimeout(() => setCopiedCode(false), 1500);
    } catch {
      // ignore clipboard errors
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

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              data-testid="fde-open-driver-scaffold-btn"
              onClick={openScaffoldModal}
              className="inline-flex items-center gap-1.5 rounded-lg bg-sky-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-800"
            >
              <FileCode2 className="h-3.5 w-3.5" />
              <span>生成外部驱动骨架</span>
            </button>
            <button
              type="button"
              onClick={loadSoftware}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              <span>刷新总线状态</span>
            </button>
          </div>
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
                当未来需要接管企业 ERP / CRM / WMS 时，可先点击右上角「生成外部驱动骨架」导出标准适配器并在启动层挂载 DeviceDriverRegistry。
              </p>
              <button
                type="button"
                onClick={openScaffoldModal}
                className="mt-3 inline-flex items-center gap-1.5 rounded-lg bg-emerald-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-800"
              >
                <FileCode2 className="h-3.5 w-3.5" />
                <span>生成外部驱动骨架</span>
              </button>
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

        {/* Physical Write Footprint (ΔS_ext) & Single Red-Team Prosecutor Bench */}
        <section
          data-testid="fde-prosecutor-bench"
          className="rounded-xl border border-slate-200/80 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]"
        >
          <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
            <div>
              <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-900">
                <ShieldAlert className="h-4 w-4 text-rose-600" />
                <span>外部物理写足迹（ΔS_ext）与红队检察官联合审计台</span>
              </h3>
              <p className="mt-0.5 text-xs text-slate-500">
                对比 Popper <code className="rounded bg-slate-100 px-1 py-0.5 font-mono text-[11px]">observe()</code> 单表自证与外部全库真实外键/物理足迹，独立检察官一缺陷一票拦截假阳性，并将客户定义灰区转为待办消歧工单。
              </p>
            </div>
            <button
              type="button"
              data-testid="prosecutor-custom-toggle"
              onClick={() => setCustomOpen((v) => !v)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100"
            >
              <FileCode2 className="h-3.5 w-3.5" />
              <span>{customOpen ? '收起自定义 AST 审计' : '自定义驱动 AST 红队提交'}</span>
            </button>
          </div>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
            {prosecutorPresets.map((preset) => {
              const isBusy = prosecutorBusyId === preset.preset_id;
              const badgeCls =
                preset.expected_verdict === 'HARD_FALSIFIED'
                  ? 'bg-rose-50 text-rose-700 ring-rose-200'
                  : preset.expected_verdict === 'GRAY_ZONE_ESCALATED'
                    ? 'bg-amber-50 text-amber-800 ring-amber-200'
                    : 'bg-emerald-50 text-emerald-700 ring-emerald-200';
              return (
                <div
                  key={preset.preset_id}
                  className="flex flex-col justify-between rounded-lg border border-slate-200 bg-slate-50/60 p-3.5"
                >
                  <div>
                    <div className="mb-1.5 flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-slate-900">
                        {preset.title_zh}
                      </span>
                      <span
                        className={`shrink-0 rounded-full px-2 py-0.5 font-mono text-[10px] font-semibold ring-1 ${badgeCls}`}
                      >
                        {preset.expected_verdict}
                      </span>
                    </div>
                    <p className="text-[11px] leading-relaxed text-slate-600">
                      {preset.subtitle_zh}
                    </p>
                    <div className="mt-2 font-mono text-[10px] text-slate-400">
                      target: {preset.target_object_type}.{preset.target_action}
                      {(preset.mapped_tables ?? []).length > 0
                        ? ` · ${(preset.mapped_tables ?? []).join(', ')}`
                        : ''}
                    </div>
                  </div>
                  <button
                    type="button"
                    data-testid={`prosecutor-run-${preset.preset_id}`}
                    disabled={prosecutorBusyId !== null}
                    onClick={() => handleRunProsecutorPreset(preset.preset_id)}
                    className="mt-3 inline-flex items-center justify-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    <Database className="h-3.5 w-3.5" />
                    <span>{isBusy ? '红队审计中...' : '运行 SQLite 沙箱审计'}</span>
                  </button>
                </div>
              );
            })}
          </div>

          {customOpen && (
            <form
              onSubmit={handleRunCustomProsecutor}
              className="mt-4 space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-4"
            >
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">
                  声明映射外部表（逗号分隔 `mapped_tables`）
                </label>
                <input
                  type="text"
                  data-testid="prosecutor-mapped-tables-input"
                  value={customMappedTables}
                  onChange={(e) => setCustomMappedTables(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-mono text-xs text-slate-800 focus:border-sky-500 focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">
                  外部软件适配器 Python 源码（仅通过 ast.parse 静态核验，零执行 / 零 eval）
                </label>
                <textarea
                  rows={5}
                  data-testid="prosecutor-driver-source-input"
                  value={customSource}
                  onChange={(e) => setCustomSource(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white p-2.5 font-mono text-xs text-slate-800 focus:border-sky-500 focus:outline-none"
                />
              </div>
              <div className="flex justify-end">
                <button
                  type="submit"
                  data-testid="prosecutor-custom-submit-btn"
                  disabled={prosecutorBusyId !== null}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-rose-700 disabled:opacity-50"
                >
                  <ShieldAlert className="h-3.5 w-3.5" />
                  <span>{prosecutorBusyId === 'custom' ? 'AST 检察分析中...' : '发起纯 AST 红队审计'}</span>
                </button>
              </div>
            </form>
          )}

          {prosecutorErr && (
            <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              {prosecutorErr}
            </div>
          )}

          {prosecutorReport && (
            <div className="mt-5 space-y-4 border-t border-slate-200 pt-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="text-xs font-semibold text-slate-900">
                    {prosecutorReport.title_zh}
                  </div>
                  <div className="mt-0.5 text-xs text-slate-600">
                    {prosecutorReport.summary_zh}
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <span className="rounded-md bg-slate-100 px-2 py-0.5 font-mono text-[11px] text-slate-600">
                    {prosecutorReport.prosecutor_mode}
                  </span>
                  <span
                    data-testid="prosecutor-verdict-badge"
                    className={`rounded-full px-3 py-1 font-mono text-xs font-bold ring-1 ${
                      prosecutorReport.verdict === 'HARD_FALSIFIED'
                        ? 'bg-rose-100 text-rose-800 ring-rose-300'
                        : prosecutorReport.verdict === 'GRAY_ZONE_ESCALATED'
                          ? 'bg-amber-100 text-amber-900 ring-amber-300'
                          : 'bg-emerald-100 text-emerald-800 ring-emerald-300'
                    }`}
                  >
                    {prosecutorReport.verdict}
                  </span>
                </div>
              </div>

              {/* Popper observe() vs ΔS_ext Matrix */}
              <div
                data-testid="prosecutor-footprint-matrix"
                className="grid grid-cols-1 gap-3 md:grid-cols-2"
              >
                <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3.5">
                  <div className="mb-1.5 flex items-center justify-between text-xs font-semibold text-slate-800">
                    <span>Popper observe() 同态自证</span>
                    <span
                      className={`rounded px-2 py-0.5 font-mono text-[10px] font-bold ${
                        prosecutorReport.footprint_report.popper_observe_status === 'CORROBORATED'
                          ? 'bg-emerald-100 text-emerald-800'
                          : 'bg-slate-200 text-slate-700'
                      }`}
                    >
                      {prosecutorReport.footprint_report.popper_observe_status}
                    </span>
                  </div>
                  <p className="text-xs leading-relaxed text-slate-600">
                    {prosecutorReport.footprint_report.popper_observe_detail}
                  </p>
                </div>

                <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3.5">
                  <div className="mb-1.5 flex items-center justify-between text-xs font-semibold text-slate-800">
                    <span>外部全库物理写足迹 (ΔS_ext)</span>
                    <div className="flex flex-wrap gap-1">
                      {prosecutorReport.footprint_report.physical_alerts.length > 0 ? (
                        prosecutorReport.footprint_report.physical_alerts.map((al) => (
                          <span
                            key={al}
                            className="rounded bg-rose-100 px-1.5 py-0.5 font-mono text-[10px] font-bold text-rose-800"
                          >
                            {al}
                          </span>
                        ))
                      ) : (
                        <span className="rounded bg-emerald-100 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-emerald-700">
                          ZERO_ALERTS
                        </span>
                      )}
                    </div>
                  </div>
                  <div className="space-y-1 text-xs">
                    <div className="text-slate-600">
                      实写表：
                      {prosecutorReport.footprint_report.touched_tables.length > 0
                        ? prosecutorReport.footprint_report.touched_tables
                            .map((t) => `${t.table}(+${t.inserted}/~${t.updated}/-${t.deleted})`)
                            .join(', ')
                        : '（无实库快照写入，仅 AST 静态检查）'}
                    </div>
                    {prosecutorReport.footprint_report.untouched_related_tables.length > 0 && (
                      <div className="font-semibold text-rose-700">
                        外键关联漏写表 (untouched FK tables)：
                        {prosecutorReport.footprint_report.untouched_related_tables.join(', ')}
                      </div>
                    )}
                    {prosecutorReport.footprint_report.undeclared_collateral_tables.length > 0 && (
                      <div className="font-semibold text-rose-700">
                        越界旁路表：
                        {prosecutorReport.footprint_report.undeclared_collateral_tables.join(', ')}
                      </div>
                    )}
                  </div>
                </div>
              </div>

              {/* Findings list */}
              <div data-testid="prosecutor-findings-list" className="space-y-2">
                {prosecutorReport.findings.length === 0 ? (
                  <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
                    <ShieldCheck className="h-4 w-4 shrink-0" />
                    <span>0 缺陷 · 红队检察官与 ΔS_ext 联审放行</span>
                  </div>
                ) : (
                  prosecutorReport.findings.map((f) => (
                    <div
                      key={f.finding_id}
                      className={`rounded-lg border px-3.5 py-2.5 text-xs ${
                        f.severity === 'HARD_DEFECT'
                          ? 'border-rose-200 bg-rose-50/70 text-rose-900'
                          : 'border-amber-200 bg-amber-50/70 text-amber-900'
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-semibold">
                          [{f.finding_id}] {f.title_zh}
                        </span>
                        <span className="rounded bg-white/80 px-2 py-0.5 font-mono text-[10px] font-semibold">
                          {f.category} · {f.severity}
                        </span>
                      </div>
                      <p className="mt-1 leading-relaxed">{f.detail_zh}</p>
                      {f.counterexample && (
                        <div className="mt-1 font-mono text-[11px] opacity-85">
                          反例证据：{f.counterexample}
                        </div>
                      )}
                    </div>
                  ))
                )}
              </div>

              {/* Spawned disambiguation WorkItem banner */}
              {prosecutorReport.spawned_work_item_id && (
                <div
                  data-testid="prosecutor-spawned-work-item"
                  className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-xs text-amber-950"
                >
                  <div className="flex items-center gap-2">
                    <AlertTriangle className="h-4 w-4 shrink-0 text-amber-700" />
                    <span>
                      已自动生成内部治理消歧工单{' '}
                      <code className="rounded bg-white px-1.5 py-0.5 font-mono font-bold text-amber-900 ring-1 ring-amber-300">
                        {prosecutorReport.spawned_work_item_id}
                      </code>
                      （指派岗位：{prosecutorReport.spawned_work_item_role}），等待负责人拍板。
                    </span>
                  </div>
                  <Link
                    to={`/app/inbox?role=${encodeURIComponent(
                      prosecutorReport.spawned_work_item_role || ''
                    )}`}
                    className="inline-flex items-center gap-1 rounded-lg bg-amber-700 px-3 py-1.5 font-semibold text-white hover:bg-amber-800"
                  >
                    <span>前往 /app/inbox 裁决消歧</span>
                    <ArrowRight className="h-3.5 w-3.5" />
                  </Link>
                </div>
              )}
            </div>
          )}
        </section>
      </div>

      {scaffoldOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-[1px]">
          <div
            data-testid="fde-driver-scaffold-modal"
            className="flex max-h-[92vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl"
          >
            <div className="flex items-center justify-between border-b border-slate-200 bg-sky-50/60 px-5 py-3.5">
              <div className="flex items-center gap-2.5">
                <FileCode2 className="h-5 w-5 text-sky-700" />
                <div>
                  <h3 className="text-sm font-bold text-slate-900">
                    生成标准外部软件驱动骨架 (SourceBridge / MountedDevice)
                  </h3>
                  <p className="text-[11px] text-slate-500">
                    纯确定性生成 Python 适配器模板并经 ast.parse 校验，安全交付至启动脚本挂载
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setScaffoldOpen(false)}
                className="rounded-lg border border-slate-200 bg-white p-1.5 text-slate-500 hover:bg-slate-50"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <form
              onSubmit={handleGenerateScaffold}
              className="flex-1 space-y-3 overflow-y-auto px-5 py-4 text-xs"
            >
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                <label className="space-y-1">
                  <span className="font-semibold text-slate-700">设备标识 (device_id)</span>
                  <input
                    type="text"
                    required
                    data-testid="fde-scaffold-device-id-input"
                    value={scafDeviceId}
                    onChange={(e) => setScafDeviceId(e.target.value)}
                    className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 font-mono text-xs"
                  />
                </label>
                <label className="space-y-1">
                  <span className="font-semibold text-slate-700">系统中文名称</span>
                  <input
                    type="text"
                    data-testid="fde-scaffold-name-input"
                    value={scafSystemName}
                    onChange={(e) => setScafSystemName(e.target.value)}
                    className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
                  />
                </label>
                <label className="space-y-1">
                  <span className="font-semibold text-slate-700">协议类型 (kind)</span>
                  <input
                    type="text"
                    value={scafKind}
                    onChange={(e) => setScafKind(e.target.value)}
                    className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 font-mono text-xs"
                  />
                </label>
                <label className="space-y-1">
                  <span className="font-semibold text-slate-700">目标服务地址 (endpoint)</span>
                  <input
                    type="text"
                    value={scafEndpoint}
                    onChange={(e) => setScafEndpoint(e.target.value)}
                    className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 font-mono text-xs"
                  />
                </label>
                <label className="space-y-1">
                  <span className="font-semibold text-slate-700">主权托管对象（逗号分隔）</span>
                  <input
                    type="text"
                    value={scafOwnedTypes}
                    onChange={(e) => setScafOwnedTypes(e.target.value)}
                    placeholder="如 SalesOrder, Invoice"
                    className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 font-mono text-xs"
                  />
                </label>
                <label className="space-y-1">
                  <span className="font-semibold text-slate-700">路由受耦动作（逗号分隔）</span>
                  <input
                    type="text"
                    value={scafActions}
                    onChange={(e) => setScafActions(e.target.value)}
                    placeholder="如 sync_order"
                    className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 font-mono text-xs"
                  />
                </label>
              </div>

              {scafErr && (
                <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
                  {scafErr}
                </div>
              )}

              <div className="flex items-center justify-end gap-2">
                <button
                  type="submit"
                  data-testid="fde-scaffold-generate-submit-btn"
                  disabled={scafBusy || !scafDeviceId.trim()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-sky-700 px-4 py-1.5 text-xs font-semibold text-white hover:bg-sky-800 disabled:opacity-50"
                >
                  <FileCode2 className="h-3.5 w-3.5" />
                  <span>{scafBusy ? '生成中…' : '生成校验骨架'}</span>
                </button>
              </div>

              {scafResult && (
                <div className="space-y-2 rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-[11px] font-semibold text-slate-700">
                      {scafResult.filename}
                    </span>
                    <button
                      type="button"
                      onClick={handleCopyScaffold}
                      className="inline-flex items-center gap-1 rounded border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-100"
                    >
                      {copiedCode ? <Check className="h-3 w-3 text-emerald-600" /> : <Copy className="h-3 w-3" />}
                      <span>{copiedCode ? '已复制' : '复制 Python 骨架'}</span>
                    </button>
                  </div>
                  <pre
                    data-testid="fde-driver-scaffold-code"
                    className="max-h-56 overflow-auto rounded-lg bg-slate-950 p-3 font-mono text-[11px] text-slate-100"
                  >
                    {scafResult.code}
                  </pre>
                  <ul className="space-y-1 text-[11px] text-slate-600">
                    {scafResult.handover_checklist.map((line) => (
                      <li key={line}>{line}</li>
                    ))}
                  </ul>
                </div>
              )}
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
