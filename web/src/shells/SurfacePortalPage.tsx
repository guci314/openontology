import React from 'react';
import { Link } from 'react-router-dom';
import {
  Activity,
  ArrowRight,
  Bot,
  Building2,
  FlaskConical,
  GitCompareArrows,
  Layers,
  MessageSquarePlus,
  Network,
  Plug,
  Sparkles,
  Users,
  Wrench,
} from 'lucide-react';
import type { ConsoleMeta, SchemaCatalog, SurfaceId } from '../api/client';

export interface SurfacePortalPageProps {
  meta: ConsoleMeta;
  schema: SchemaCatalog;
  enabledSurfaces: SurfaceId[];
}

interface PortalSubLink {
  label: string;
  to: string;
  icon: React.ReactNode;
}

interface PortalCardSpec {
  id: SurfaceId;
  title: string;
  routeBadge: string;
  description: string;
  ctaLabel: string;
  ctaTo: string;
  ctaTestId: string;
  cardTestId: string;
  accentBorder: string;
  badgeCls: string;
  ctaCls: string;
  iconBoxCls: string;
  icon: React.ReactNode;
  subLinks: PortalSubLink[];
}

const PORTAL_CARDS: PortalCardSpec[] = [
  {
    id: 'app',
    title: '业务运营端',
    routeBadge: '/app/inbox',
    description: '零本体术语的一线业务操作软件，面向日常执行、异常协同与实时核算查证。',
    ctaLabel: '进入业务运营端',
    ctaTo: '/app/inbox',
    ctaTestId: 'portal-enter-app',
    cardTestId: 'portal-card-app',
    accentBorder: 'hover:border-emerald-300',
    badgeCls: 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200',
    ctaCls: 'bg-emerald-600 text-white hover:bg-emerald-700',
    iconBoxCls: 'bg-emerald-600 text-white',
    icon: <Users className="h-5 w-5" />,
    subLinks: [
      { label: '例外裁决', to: '/app/inbox', icon: <Activity className="h-3.5 w-3.5 text-emerald-600" /> },
      { label: '数字员工', to: '/app/workforce', icon: <Bot className="h-3.5 w-3.5 text-emerald-600" /> },
      { label: '查账凭证', to: '/app/ledger', icon: <Layers className="h-3.5 w-3.5 text-emerald-600" /> },
      { label: '经营战报', to: '/app/roi', icon: <Sparkles className="h-3.5 w-3.5 text-emerald-600" /> },
    ],
  },
  {
    id: 'builder',
    title: '语义建模台 · Builder',
    routeBadge: '/builder/model',
    description: 'MDA 代码优先本体设计与思想实验台，透视类型图谱、推演平行沙盘并收敛一线梯度反馈。',
    ctaLabel: '进入语义建模台',
    ctaTo: '/builder/model',
    ctaTestId: 'portal-enter-builder',
    cardTestId: 'portal-card-builder',
    accentBorder: 'hover:border-violet-300',
    badgeCls: 'bg-violet-50 text-violet-700 ring-1 ring-violet-200',
    ctaCls: 'bg-violet-700 text-white hover:bg-violet-800',
    iconBoxCls: 'bg-violet-700 text-white',
    icon: <Network className="h-5 w-5" />,
    subLinks: [
      { label: '模型透视', to: '/builder/model', icon: <Network className="h-3.5 w-3.5 text-violet-600" /> },
      { label: '思想实验沙盘', to: '/builder/thought-lab', icon: <FlaskConical className="h-3.5 w-3.5 text-violet-600" /> },
      { label: '反馈演进', to: '/builder/feedback', icon: <MessageSquarePlus className="h-3.5 w-3.5 text-violet-600" /> },
    ],
  },
  {
    id: 'fde',
    title: '实施挂载台 · FDE',
    routeBadge: '/fde/org',
    description: '三大参与者装配与诊断台，统一挂载组织成员权限、岗位智能体透视与外部业务系统连接器。',
    ctaLabel: '进入实施挂载台',
    ctaTo: '/fde/org',
    ctaTestId: 'portal-enter-fde',
    cardTestId: 'portal-card-fde',
    accentBorder: 'hover:border-sky-300',
    badgeCls: 'bg-sky-50 text-sky-700 ring-1 ring-sky-200',
    ctaCls: 'bg-sky-700 text-white hover:bg-sky-800',
    iconBoxCls: 'bg-sky-700 text-white',
    icon: <Wrench className="h-5 w-5" />,
    subLinks: [
      { label: '1. 人类与组织', to: '/fde/org', icon: <Building2 className="h-3.5 w-3.5 text-sky-600" /> },
      { label: '2. 岗位 Agent', to: '/fde/agents', icon: <Bot className="h-3.5 w-3.5 text-sky-600" /> },
      { label: '3. 外部软件', to: '/fde/software', icon: <Plug className="h-3.5 w-3.5 text-sky-600" /> },
      { label: '4. 偏差与梯度', to: '/fde/gradients', icon: <GitCompareArrows className="h-3.5 w-3.5 text-sky-600" /> },
    ],
  },
];

export const SurfacePortalPage: React.FC<SurfacePortalPageProps> = ({
  meta,
  schema,
  enabledSurfaces,
}) => {
  const visibleCards = PORTAL_CARDS.filter((c) => enabledSurfaces.includes(c.id));
  const allThreeEnabled =
    enabledSurfaces.includes('app') &&
    enabledSurfaces.includes('builder') &&
    enabledSurfaces.includes('fde');

  const isCoupled = meta.world_mode === 'coupled';
  const modeLabel = isCoupled ? 'Palantir 外设耦合模式' : 'MDA 独立内核模式';
  const modeCls = isCoupled
    ? 'bg-sky-50 text-sky-700 ring-1 ring-sky-200'
    : 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200';

  const gridColsCls =
    visibleCards.length >= 3
      ? 'lg:grid-cols-3'
      : visibleCards.length === 2
        ? 'md:grid-cols-2 lg:max-w-4xl lg:mx-auto w-full'
        : 'max-w-md mx-auto w-full';

  return (
    <div data-testid="surface-portal-page" className="min-h-screen bg-[#F6F8FB] text-slate-900">
      <div className="mx-auto flex min-h-screen max-w-[1280px] flex-col justify-center px-6 py-10 lg:py-12">
        <header className="mb-8 text-center">
          <div className="mb-4 flex flex-wrap items-center justify-center gap-2">
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold ${modeCls}`}
            >
              <Activity className="h-3.5 w-3.5" />
              {modeLabel}
            </span>
            <span className="inline-flex items-center rounded-full border border-slate-200 bg-white px-3 py-1 font-mono text-xs font-medium text-slate-600 shadow-sm">
              {schema.object_types.length} 类对象 · {schema.actions.length} 项动作 ·{' '}
              {schema.roles.length} 个岗位角色
            </span>
          </div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
            {meta.app_title}
          </h1>
          <p className="mx-auto mt-2 max-w-2xl text-sm text-slate-500">{meta.app_subtitle}</p>
        </header>

        <section className={`grid grid-cols-1 gap-5 md:grid-cols-2 ${gridColsCls}`}>
          {visibleCards.map((card) => (
            <div
              key={card.id}
              data-testid={card.cardTestId}
              className={`flex flex-col justify-between rounded-2xl border border-slate-200/90 bg-white p-6 shadow-[0_2px_8px_rgba(15,23,42,0.04)] transition ${card.accentBorder}`}
            >
              <div>
                <div className="flex items-start justify-between gap-3">
                  <div
                    className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl shadow-sm ${card.iconBoxCls}`}
                  >
                    {card.icon}
                  </div>
                  <span
                    className={`rounded-full px-2.5 py-0.5 font-mono text-[11px] font-semibold ${card.badgeCls}`}
                  >
                    {card.routeBadge}
                  </span>
                </div>

                <h2 className="mt-4 text-lg font-bold tracking-tight text-slate-900">
                  {card.title}
                </h2>
                <p className="mt-1.5 min-h-[42px] text-xs leading-relaxed text-slate-600">
                  {card.description}
                </p>

                <div className="mt-5 border-t border-slate-100 pt-4">
                  <div className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                    直达工作区
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    {card.subLinks.map((sub) => (
                      <Link
                        key={sub.to}
                        to={sub.to}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200/80 bg-slate-50/70 px-2.5 py-1.5 text-xs font-medium text-slate-700 transition hover:border-slate-300 hover:bg-white hover:text-slate-900"
                      >
                        {sub.icon}
                        <span className="truncate">{sub.label}</span>
                      </Link>
                    ))}
                  </div>
                </div>
              </div>

              <div className="mt-6">
                <Link
                  to={card.ctaTo}
                  data-testid={card.ctaTestId}
                  className={`inline-flex w-full items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-xs font-semibold shadow-sm transition ${card.ctaCls}`}
                >
                  <span>{card.ctaLabel}</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </div>
            </div>
          ))}
        </section>

        {allThreeEnabled && (
          <footer className="mt-8 flex flex-wrap items-center justify-center gap-3 text-xs text-slate-500">
            <span>需要兼容视图？</span>
            <Link
              to="/legacy"
              data-testid="portal-enter-legacy"
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 font-medium text-slate-700 shadow-sm transition hover:border-slate-300 hover:text-slate-900"
            >
              <span>传统综合工作台 (/legacy)</span>
              <ArrowRight className="h-3 w-3" />
            </Link>
          </footer>
        )}
      </div>
    </div>
  );
};
