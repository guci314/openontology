import React from 'react';
import { Link, NavLink, useLocation } from 'react-router-dom';
import {
  Activity,
  Bot,
  ChevronDown,
  FlaskConical,
  LayoutDashboard,
  Network,
  Settings,
  ShieldCheck,
  Sparkles,
  UserCheck,
} from 'lucide-react';
import type { ConsoleMeta } from '../api/client';
import { type DomainViewPack, resolveShellTerminology } from './packRegistry';

interface ShellLayoutProps {
  meta: ConsoleMeta;
  pack?: DomainViewPack | null;
  onSwitchActor: (actorId: string) => Promise<void>;
  onOpenAssistant: () => void;
  onOpenOntologyExpert?: () => void;
  children: React.ReactNode;
}

export const ShellLayout: React.FC<ShellLayoutProps> = ({
  meta,
  pack,
  onSwitchActor,
  onOpenAssistant,
  onOpenOntologyExpert,
  children,
}) => {
  const location = useLocation();
  const isBlueprintRoute = location.pathname.startsWith('/blueprint');
  const terms = resolveShellTerminology(pack);
  const modeLabel =
    meta.world_mode === 'coupled' ? '实时外设耦合模式' : '独立自治沙盘内核';
  const modeTone =
    meta.world_mode === 'coupled'
      ? 'bg-sky-50 text-sky-700 ring-1 ring-sky-200'
      : 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200';

  const navCls = ({ isActive }: { isActive: boolean }) =>
    `inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg px-2 xl:px-2.5 min-[1400px]:px-3 py-1.5 text-xs min-[1400px]:text-sm font-medium transition ${
      isActive
        ? 'bg-[#0F172A] text-white shadow-sm'
        : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
    }`;

  return (
    <div className="min-h-screen bg-[#F6F8FB] text-slate-900">
      <header className="sticky top-0 z-30 border-b border-slate-200/80 bg-white/95 backdrop-blur-md">
        <div className="mx-auto flex max-w-[1440px] flex-nowrap items-center justify-between gap-2 px-3 lg:px-5 py-2.5">
          {/* Left: Brand & world badge */}
          <div className="flex min-w-0 items-center gap-2">
            <Link
              to="/"
              title="返回三界面入口"
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-[#0F172A] text-white shadow-sm transition hover:bg-slate-800"
            >
              <Activity className="h-4 w-4" />
            </Link>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h1 className="max-w-[175px] truncate text-sm font-bold tracking-tight text-slate-900 min-[1400px]:max-w-none">
                  {meta.app_title}
                </h1>
                <span
                  className={`hidden whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-medium min-[1400px]:inline-flex ${modeTone}`}
                >
                  {modeLabel}
                </span>
              </div>
              <p className="max-w-[175px] truncate text-[11px] text-slate-500 min-[1400px]:max-w-none xl:text-xs">
                {meta.app_subtitle}
              </p>
            </div>
          </div>

          {/* Center: Core model tabs + role-gated Admin entry */}
          <nav className="flex shrink-0 items-center gap-0.5 xl:gap-1 rounded-xl bg-slate-100/80 p-1">
            <NavLink to="/legacy" end className={navCls} data-testid="nav-cockpit">
              <LayoutDashboard className="h-3.5 w-3.5 shrink-0 xl:h-4 xl:w-4" />
              <span>{terms.cockpitNavLabel}</span>
            </NavLink>
            <NavLink to="/blueprint" className={navCls} data-testid="nav-blueprint">
              <Network className="h-3.5 w-3.5 shrink-0 xl:h-4 xl:w-4" />
              <span>模型蓝图</span>
            </NavLink>
            <NavLink to="/sandbox" className={navCls} data-testid="nav-sandbox">
              <FlaskConical className="h-3.5 w-3.5 shrink-0 xl:h-4 xl:w-4" />
              <span>平行沙盘推演</span>
            </NavLink>
            <NavLink to="/audit" className={navCls} data-testid="nav-audit">
              <ShieldCheck className="h-3.5 w-3.5 shrink-0 xl:h-4 xl:w-4" />
              <span>合规审计台</span>
            </NavLink>
            {meta.capabilities.is_admin_ops && (
              <NavLink to="/admin" className={navCls} data-testid="nav-admin">
                <Settings className="h-3.5 w-3.5 shrink-0 xl:h-4 xl:w-4" />
                <span>实施运维台</span>
              </NavLink>
            )}
          </nav>

          {/* Right: Route-Aware M0/M1 Dual Agent & Persona RLS Switcher */}
          <div className="flex shrink-0 items-center gap-1.5 xl:gap-2">
            {isBlueprintRoute ? (
              <button
                type="button"
                data-testid="open-ontology-expert-btn"
                onClick={() => onOpenOntologyExpert?.()}
                className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-xl border border-violet-200 bg-violet-50/80 px-2.5 xl:px-3 py-1.5 text-xs font-semibold text-violet-800 transition hover:bg-violet-100"
              >
                <Sparkles className="h-4 w-4 shrink-0" />
                <span>AI 本体论专家</span>
              </button>
            ) : (
              <button
                type="button"
                data-testid="open-assistant-btn"
                onClick={onOpenAssistant}
                className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-xl border border-blue-200 bg-blue-50/70 px-2.5 xl:px-3 py-1.5 text-xs font-semibold text-blue-800 transition hover:bg-blue-100"
              >
                <Bot className="h-4 w-4 shrink-0" />
                <span>AI 数字管家</span>
              </button>
            )}

            {meta.demo_actor_switch && meta.demo_actors.length > 0 ? (
              <div className="relative flex items-center rounded-xl border border-slate-200 bg-white px-2.5 py-1 shadow-sm">
                <UserCheck className="mr-1.5 h-4 w-4 shrink-0 text-slate-500" />
                <select
                  aria-label="切换登录角色与数据权限"
                  data-testid="actor-switcher"
                  value={meta.actor.actor_id}
                  onChange={(e) => onSwitchActor(e.target.value)}
                  className="max-w-[140px] xl:max-w-[175px] min-[1400px]:max-w-[230px] truncate appearance-none bg-transparent pr-5 text-xs font-semibold text-slate-900 focus:outline-none"
                >
                  {meta.demo_actors.map((p) => (
                    <option key={p.actor_id} value={p.actor_id}>
                      {p.display_name} · {p.title}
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

      <main className="mx-auto max-w-[1440px] px-6 py-6">{children}</main>
    </div>
  );
};
