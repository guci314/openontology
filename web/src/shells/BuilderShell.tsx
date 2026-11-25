import React from 'react';
import { Link, Navigate, NavLink, Route, Routes, useLocation } from 'react-router-dom';
import {
  Activity,
  ArrowRight,
  Bot,
  ChevronDown,
  FlaskConical,
  MessageSquarePlus,
  Network,
  Sparkles,
  UserCheck,
  Wrench,
} from 'lucide-react';
import type { ConsoleMeta, SchemaCatalog, SurfaceId } from '../api/client';
import { AutoActionForm } from '../primitives/AutoActionForm';
import type { DomainViewPack } from '../shell/packRegistry';
import { BlueprintPage } from '../shell/pages/BlueprintPage';
import { SandboxPage } from '../shell/pages/SandboxPage';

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
  onSwitchActor,
  onOpenOntologyExpert,
  onOpenAssistant,
  onInspectObject,
}) => {
  const location = useLocation();
  const isModelRoute = location.pathname.startsWith('/builder/model');
  const hasApp = enabledSurfaces.includes('app');
  const hasFde = enabledSurfaces.includes('fde');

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
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-violet-700 text-white shadow-sm">
              <Activity className="h-4 w-4" />
            </div>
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
                to="/fde/devices"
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
                <span>AI 本体顾问</span>
              </button>
            ) : (
              <button
                type="button"
                data-testid="open-assistant-btn"
                onClick={onOpenAssistant}
                className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-xl border border-blue-200 bg-blue-50/70 px-2.5 py-1.5 text-xs font-semibold text-blue-800 transition hover:bg-blue-100"
              >
                <Bot className="h-4 w-4 shrink-0" />
                <span>AI 数字管家</span>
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
              />
            }
          />
          <Route
            path="thought-lab"
            element={
              <div className="space-y-6" data-testid="builder-thought-lab-page">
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

                <div className="rounded-xl border border-violet-200/70 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                  <div className="mb-3 flex items-center justify-between">
                    <div>
                      <h3 className="text-sm font-semibold text-slate-900">
                        思想实验共享元数据试驾台（基于 AutoActionForm + AutoDiffCard 原语）
                      </h3>
                      <p className="text-xs text-slate-500">
                        在隔离沙盘分叉上直接预演任意动作参数、审阅状态与字段级 Diff
                      </p>
                    </div>
                  </div>
                  <AutoActionForm
                    meta={meta}
                    schema={schema}
                    allowActionSwitch
                    mode="sandbox"
                    sandboxId={activeSandboxId}
                    onSandboxCreated={onActiveSandboxChange}
                    onExecuted={() => onPromotedToPrimary()}
                    onInspectObject={onInspectObject}
                  />
                </div>
              </div>
            }
          />
          <Route
            path="feedback"
            element={
              <div
                data-testid="builder-feedback-page"
                className="rounded-xl border border-slate-200/80 bg-white p-6 shadow-[0_1px_2px_rgba(15,23,42,0.04)]"
              >
                <h2 className="text-base font-bold text-slate-900">模型反馈与演进工作台</h2>
                <p className="mt-1 text-xs text-slate-500">
                  承接业务端（/app）一线异常与 FDE 诊断梯度，辅助本体架构师用 OverlayBuilder 起草单调增量补丁（Phase 2 将接入一键收编流水线）。
                </p>
                <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-3">
                  <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-4 text-xs">
                    <div className="font-semibold text-slate-800">对象建模规模</div>
                    <div className="mt-1 font-mono text-xl font-bold text-slate-900">
                      {schema.object_types.length} 类
                    </div>
                  </div>
                  <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-4 text-xs">
                    <div className="font-semibold text-slate-800">受治理动作契约</div>
                    <div className="mt-1 font-mono text-xl font-bold text-slate-900">
                      {schema.actions.length} 项
                    </div>
                  </div>
                  <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-4 text-xs">
                    <div className="font-semibold text-slate-800">同步不变量红线</div>
                    <div className="mt-1 font-mono text-xl font-bold text-slate-900">
                      {schema.invariants.length} 条
                    </div>
                  </div>
                </div>
              </div>
            }
          />
          <Route path="*" element={<Navigate to="/builder/model" replace />} />
        </Routes>
      </main>
    </div>
  );
};
