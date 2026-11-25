import React from 'react';
import { Bot, Cpu, User } from 'lucide-react';
import type { ConsoleMeta, MemberDirectoryEntry, ParticipantKind } from '../../api/client';

export interface ActorBadgeProps {
  meta: ConsoleMeta;
  actorId?: string | null;
  prefix?: string;
  showId?: boolean;
  showStatus?: boolean;
  compact?: boolean;
  testId?: string;
}

const STATUS_META: Record<string, { label: string; dotCls: string }> = {
  ONLINE: { label: '在岗', dotCls: 'bg-emerald-500' },
  PAUSED: { label: '已暂停', dotCls: 'bg-slate-400' },
  HALTED: { label: '急停熔断', dotCls: 'bg-rose-500' },
  INACTIVE: { label: '停用', dotCls: 'bg-slate-400' },
};

export const ActorBadge: React.FC<ActorBadgeProps> = ({
  meta,
  actorId,
  prefix,
  showId = false,
  showStatus = false,
  compact = false,
  testId,
}) => {
  const cleanId = String(actorId || '').trim();
  if (!cleanId) return null;

  const dirEntry: MemberDirectoryEntry | undefined = meta.actor_directory?.[cleanId];
  const demoMatch =
    !dirEntry && meta.demo_actors
      ? meta.demo_actors.find((d) => d.actor_id === cleanId)
      : undefined;

  const displayName =
    dirEntry?.display_name ||
    demoMatch?.display_name ||
    (meta.actor.actor_id === cleanId ? meta.actor.display_name : '') ||
    cleanId;

  const inferredKind: ParticipantKind =
    dirEntry?.actor_kind ||
    demoMatch?.actor_kind ||
    (cleanId.startsWith('agent-') ? 'agent' : 'human');

  const roleLabel = dirEntry?.role_label || demoMatch?.title || '';
  const statusInfo = dirEntry?.status ? STATUS_META[dirEntry.status] : undefined;

  const isAgent = inferredKind === 'agent';
  const isService = inferredKind === 'service';

  const pillCls = isAgent
    ? 'border-indigo-200 bg-indigo-50/80 text-indigo-800'
    : isService
      ? 'border-sky-200 bg-sky-50/80 text-sky-800'
      : 'border-slate-200 bg-slate-50 text-slate-700';

  const Icon = isAgent ? Bot : isService ? Cpu : User;

  return (
    <span
      data-testid={testId || `participant-badge-${cleanId}`}
      title={`${roleLabel ? `${roleLabel} · ` : ''}${displayName} (${cleanId})`}
      className={`inline-flex items-center gap-1 rounded-full border font-medium ${pillCls} ${
        compact ? 'px-2 py-0.5 text-[11px]' : 'px-2.5 py-0.5 text-xs'
      }`}
    >
      {prefix && <span className="text-[10px] opacity-75">{prefix}:</span>}
      <Icon className="h-3 w-3 shrink-0" />
      <span className="truncate font-semibold">{displayName}</span>
      {isAgent && !compact && (
        <span className="rounded bg-indigo-100/90 px-1 py-0 text-[10px] font-semibold text-indigo-700">
          数字员工
        </span>
      )}
      {showId && (
        <span className="font-mono text-[10px] opacity-70">{cleanId}</span>
      )}
      {showStatus && statusInfo && (
        <span className="inline-flex items-center gap-1 text-[10px] opacity-85">
          <span className={`h-1.5 w-1.5 rounded-full ${statusInfo.dotCls}`} />
          <span>{statusInfo.label}</span>
        </span>
      )}
    </span>
  );
};
