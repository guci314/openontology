import React, { useState } from 'react';
import { Link, Navigate, NavLink, Route, Routes } from 'react-router-dom';
import {
  Activity,
  Bot,
  Building2,
  ChevronDown,
  GitCompareArrows,
  Network,
  Plug,
  Sparkles,
  UserCheck,
  Users,
} from 'lucide-react';
import type { ConsoleMeta, SchemaCatalog, SurfaceId } from '../api/client';
import { FdeAgentsView } from './fde/FdeAgentsView';
import { FdeAssistantDrawer } from './fde/FdeAssistantDrawer';
import { FdeGradientsView } from './fde/FdeGradientsView';
import { FdeOrgView } from './fde/FdeOrgView';
import { FdeSoftwareView } from './fde/FdeSoftwareView';

export interface FdeShellProps {
  meta: ConsoleMeta;
  schema: SchemaCatalog;
  enabledSurfaces: SurfaceId[];
  onRefresh: () => void;
  onSwitchActor: (actorId: string) => Promise<void>;
}

export const FdeShell: React.FC<FdeShellProps> = ({
  meta,
  schema,
  enabledSurfaces,
  onRefresh,
  onSwitchActor,
}) => {
  const [fdeTick, setFdeTick] = useState(0);
  const [assistantOpen, setAssistantOpen] = useState(false);
  const hasBuilder = enabledSurfaces.includes('builder');
  const hasApp = enabledSurfaces.includes('app');

  const bump = () => {
    setFdeTick((t) => t + 1);
    onRefresh();
  };

  const navCls = ({ isActive }: { isActive: boolean }) =>
    `inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg px-2.5 xl:px-3 py-1.5 text-xs xl:text-sm font-medium transition ${
      isActive
        ? 'bg-[#0F172A] text-white shadow-sm'
        : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
    }`;

  return (
    <div className="min-h-screen bg-[#F6F8FB] text-slate-900" data-testid="fde-shell">
      <header className="sticky top-0 z-30 border-b border-slate-200/80 bg-white/95 backdrop-blur-md">
        <div className="mx-auto flex max-w-[1440px] flex-nowrap items-center justify-between gap-2 px-4 py-2.5 lg:px-6">
          <div className="flex min-w-0 items-center gap-2.5">
            <Link
              to="/"
              title="返回三界面入口"
              data-testid="fde-portal-home-link"
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-sky-700 text-white shadow-sm transition hover:bg-sky-800"
            >
              <Activity className="h-4 w-4" />
            </Link>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h1 className="max-w-[165px] truncate text-sm font-bold tracking-tight text-slate-900 min-[1400px]:max-w-none">
                  FDE · 挂载装配台
                </h1>
                <span className="hidden whitespace-nowrap rounded-full bg-sky-50 px-2 py-0.5 text-[11px] font-medium text-sky-700 ring-1 ring-sky-200 min-[1440px]:inline-flex">
                  {meta.world_mode === 'coupled' ? '外设耦合' : '独立内核'}
                </span>
              </div>
              <p className="max-w-[165px] truncate text-[11px] text-slate-500 min-[1400px]:max-w-none">
                {meta.app_title}
              </p>
            </div>
          </div>

          <nav className="flex shrink-0 items-center gap-1 rounded-xl bg-slate-100/80 p-1">
            <NavLink to="/fde/org" className={navCls} data-testid="fde-nav-org">
              <Building2 className="h-3.5 w-3.5 shrink-0 xl:h-4 xl:w-4" />
              <span>人类与组织</span>
            </NavLink>
            <NavLink to="/fde/agents" className={navCls} data-testid="fde-nav-agents">
              <Bot className="h-3.5 w-3.5 shrink-0 xl:h-4 xl:w-4" />
              <span>岗位 Agent</span>
            </NavLink>
            <NavLink to="/fde/software" className={navCls} data-testid="fde-nav-software">
              <Plug className="h-3.5 w-3.5 shrink-0 xl:h-4 xl:w-4" />
              <span>外部软件</span>
            </NavLink>
            <NavLink to="/fde/gradients" className={navCls} data-testid="fde-nav-gradients">
              <GitCompareArrows className="h-3.5 w-3.5 shrink-0 xl:h-4 xl:w-4" />
              <span>偏差与梯度</span>
            </NavLink>
          </nav>

          <div className="flex shrink-0 items-center gap-1.5 xl:gap-2">
            {meta.capabilities.is_admin_ops && (
              <button
                type="button"
                data-testid="open-fde-assistant-btn"
                onClick={() => setAssistantOpen(true)}
                className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-xl border border-sky-200 bg-sky-50/90 px-2.5 py-1.5 text-xs font-semibold text-sky-800 transition hover:bg-sky-100"
              >
                <Sparkles className="h-3.5 w-3.5" />
                <span>AI-FDE 助手</span>
              </button>
            )}
            {hasBuilder && (
              <Link
                to="/builder/model"
                data-testid="fde-switch-builder-btn"
                className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-xl border border-violet-200 bg-violet-50/80 px-2.5 py-1.5 text-xs font-semibold text-violet-800 transition hover:bg-violet-100"
              >
                <Network className="h-3.5 w-3.5" />
                <span>Builder</span>
              </Link>
            )}
            {hasApp && (
              <Link
                to="/app/inbox"
                data-testid="fde-switch-app-btn"
                className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-xl border border-emerald-200 bg-emerald-50/80 px-2.5 py-1.5 text-xs font-semibold text-emerald-800 transition hover:bg-emerald-100"
              >
                <Users className="h-3.5 w-3.5" />
                <span>业务端</span>
              </Link>
            )}

            {meta.demo_actor_switch && meta.demo_actors.length > 0 && (
              <div className="relative flex items-center rounded-xl border border-slate-200 bg-white px-2.5 py-1 shadow-sm">
                <UserCheck className="mr-1.5 h-4 w-4 shrink-0 text-slate-500" />
                <select
                  aria-label="切换视角角色"
                  data-testid="actor-switcher"
                  value={meta.actor.actor_id}
                  onChange={(e) => onSwitchActor(e.target.value)}
                  className="max-w-[125px] truncate appearance-none bg-transparent pr-5 text-xs font-semibold text-slate-900 focus:outline-none min-[1400px]:max-w-[190px]"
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
            path="org"
            element={
              <FdeOrgView
                meta={meta}
                schema={schema}
                refreshTick={fdeTick}
                onChanged={bump}
              />
            }
          />
          <Route
            path="agents"
            element={
              <FdeAgentsView
                meta={meta}
                refreshTick={fdeTick}
                onChanged={bump}
              />
            }
          />
          <Route
            path="software"
            element={
              <FdeSoftwareView
                meta={meta}
                refreshTick={fdeTick}
                onChanged={bump}
              />
            }
          />
          <Route
            path="gradients"
            element={<FdeGradientsView meta={meta} refreshTick={fdeTick} />}
          />
          {/* Backward-compatible aliases */}
          <Route path="devices" element={<Navigate to="/fde/software" replace />} />
          <Route path="sightline" element={<Navigate to="/fde/agents" replace />} />
          <Route path="*" element={<Navigate to="/fde/org" replace />} />
        </Routes>
      </main>

      <FdeAssistantDrawer
        open={assistantOpen}
        meta={meta}
        onClose={() => setAssistantOpen(false)}
        onMutated={bump}
      />
    </div>
  );
};
