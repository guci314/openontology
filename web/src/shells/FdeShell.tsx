import React from 'react';
import { Link, Navigate, NavLink, Route, Routes } from 'react-router-dom';
import {
  Activity,
  ChevronDown,
  Eye,
  GitCompareArrows,
  Network,
  ServerCog,
  UserCheck,
  Users,
} from 'lucide-react';
import type { ConsoleMeta, SchemaCatalog, SurfaceId } from '../api/client';
import { displayFieldName } from '../shell/i18nErrorMap';
import { AdminPage } from '../shell/pages/AdminPage';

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
  const hasBuilder = enabledSurfaces.includes('builder');
  const hasApp = enabledSurfaces.includes('app');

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
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-sky-700 text-white shadow-sm">
              <Activity className="h-4 w-4" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h1 className="max-w-[190px] truncate text-sm font-bold tracking-tight text-slate-900 min-[1400px]:max-w-none">
                  FDE · 实施与设备挂载台
                </h1>
                <span className="hidden whitespace-nowrap rounded-full bg-sky-50 px-2 py-0.5 text-[11px] font-medium text-sky-700 ring-1 ring-sky-200 min-[1400px]:inline-flex">
                  {meta.world_mode === 'coupled' ? '外设耦合模式' : '独立内核模式'}
                </span>
              </div>
              <p className="max-w-[190px] truncate text-[11px] text-slate-500 min-[1400px]:max-w-none">
                {meta.app_title}
              </p>
            </div>
          </div>

          <nav className="flex shrink-0 items-center gap-1 rounded-xl bg-slate-100/80 p-1">
            <NavLink to="/fde/devices" className={navCls} data-testid="fde-nav-devices">
              <ServerCog className="h-3.5 w-3.5 shrink-0 xl:h-4 xl:w-4" />
              <span>设备与组织挂载</span>
            </NavLink>
            <NavLink to="/fde/sightline" className={navCls} data-testid="fde-nav-sightline">
              <Eye className="h-3.5 w-3.5 shrink-0 xl:h-4 xl:w-4" />
              <span>岗位视角透视</span>
            </NavLink>
            <NavLink to="/fde/gradients" className={navCls} data-testid="fde-nav-gradients">
              <GitCompareArrows className="h-3.5 w-3.5 shrink-0 xl:h-4 xl:w-4" />
              <span>偏差与梯度</span>
            </NavLink>
          </nav>

          <div className="flex shrink-0 items-center gap-1.5 xl:gap-2">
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
            path="devices"
            element={
              <AdminPage
                key={`fde-admin-${meta.actor.actor_id}`}
                meta={meta}
                schema={schema}
                onPolicyUpdated={onRefresh}
              />
            }
          />
          <Route
            path="sightline"
            element={
              <div
                data-testid="fde-sightline-page"
                className="rounded-xl border border-slate-200/80 bg-white p-6 shadow-[0_1px_2px_rgba(15,23,42,0.04)]"
              >
                <h2 className="text-base font-bold text-slate-900">岗位视角与脱敏透视诊断</h2>
                <p className="mt-1 text-xs text-slate-500">
                  展示各角色的行级授权范围与脱敏掩码字段配置（Phase 3 将接入只读 ANSI SQL 实时透视）。
                </p>
                <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
                  {schema.roles.map((r) => (
                    <div
                      key={r.name}
                      className="rounded-lg border border-slate-200 bg-slate-50/70 p-3.5 text-xs"
                    >
                      <div className="font-semibold text-slate-900">{r.name}</div>
                      <div className="mt-1 text-slate-500">
                        可执行动作 {r.allowed_actions.length} 项 · 脱敏字段 {r.masked_fields.length} 个
                      </div>
                      {r.masked_fields.length > 0 && (
                        <div className="mt-2 flex flex-wrap gap-1">
                          {r.masked_fields.slice(0, 6).map((mf) => (
                            <span
                              key={mf}
                              className="rounded bg-amber-50 px-1.5 py-0.5 text-[10px] text-amber-800 ring-1 ring-amber-200"
                            >
                              {displayFieldName('', mf, meta.display)}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            }
          />
          <Route
            path="gradients"
            element={
              <div
                data-testid="fde-gradients-page"
                className="rounded-xl border border-slate-200/80 bg-white p-6 shadow-[0_1px_2px_rgba(15,23,42,0.04)]"
              >
                <h2 className="text-base font-bold text-slate-900">对账偏差与契约梯度采集</h2>
                <p className="mt-1 text-xs text-slate-500">
                  汇集运行期红线拦截、回滚与对账漂移信号，为后续生成回归用例夹具提供诊断入口（Phase 3 深化）。
                </p>
              </div>
            }
          />
          <Route path="*" element={<Navigate to="/fde/devices" replace />} />
        </Routes>
      </main>
    </div>
  );
};
