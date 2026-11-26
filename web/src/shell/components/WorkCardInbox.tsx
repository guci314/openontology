import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  Bot,
  CheckCircle2,
  ClipboardCheck,
  Clock,
  Eye,
  Link2,
  MessageSquare,
  RefreshCw,
  ShieldAlert,
  XCircle,
} from 'lucide-react';
import {
  ConsoleMeta,
  MemberDirectoryEntry,
  RecordInstance,
  SchemaCatalog,
  WorkQueueDescriptor,
  consoleApi,
} from '../../api/client';
import {
  displayActionName,
  displayEntityName,
  displayEnumValue,
  displayRoleName,
  getStatusBadgeMeta,
  translateError,
} from '../i18nErrorMap';
import { type ShellTerminology, resolveShellTerminology } from '../packRegistry';
import { ActorBadge } from './ActorBadge';

interface WorkCardInboxProps {
  meta: ConsoleMeta;
  schema: SchemaCatalog;
  workQueue: WorkQueueDescriptor | null;
  terminology?: ShellTerminology;
  refreshTick: number;
  requireRejectReason?: boolean;
  renderItemPreview?: (item: RecordInstance) => React.ReactNode;
  onActionCompleted: (banner: { ok: boolean; text: string }) => void;
  onInspectObject: (entityType: string, recordId: string) => void;
  onOpenAgentChat?: (actorId: string, opts?: { focusItemId?: string; autoAsk?: boolean }) => void;
}

const TONE_CLASSES: Record<string, string> = {
  emerald: 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200',
  amber: 'bg-amber-50 text-amber-800 ring-1 ring-amber-200',
  rose: 'bg-rose-50 text-rose-700 ring-1 ring-rose-200',
  sky: 'bg-sky-50 text-sky-700 ring-1 ring-sky-200',
  slate: 'bg-slate-100 text-slate-700 ring-1 ring-slate-200',
};

export const WorkCardInbox: React.FC<WorkCardInboxProps> = ({
  meta,
  schema,
  workQueue,
  terminology,
  refreshTick,
  requireRejectReason = false,
  renderItemPreview,
  onActionCompleted,
  onInspectObject,
  onOpenAgentChat,
}) => {
  const terms = resolveShellTerminology(null, terminology);
  const [searchParams, setSearchParams] = useSearchParams();
  const [items, setItems] = useState<RecordInstance[]>([]);
  const [loading, setLoading] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [cardErrors, setCardErrors] = useState<Record<string, string>>({});
  const [showCompleted, setShowCompleted] = useState(false);
  const [expandedOverrides, setExpandedOverrides] = useState<Record<string, boolean>>({});
  const hasLoadedRef = useRef(false);

  const effectiveQueue: WorkQueueDescriptor | null = useMemo(() => {
    if (workQueue) return workQueue;
    const match = schema.object_types.find((t) => {
      const names = new Set(t.fields.map((f) => f.name));
      return (
        names.has('target_object_type') &&
        names.has('target_object_id') &&
        names.has('requested_action') &&
        names.has('assignee_role')
      );
    });
    if (!match) return null;
    return {
      object_type: match.name,
      id_field: match.primary_key,
      kind_field: 'card_kind',
      status_field: match.status_field || 'status',
      active_statuses: ['OPEN', 'IN_PROGRESS', 'SLA_BREACHED'],
      target_type_field: 'target_object_type',
      target_id_field: 'target_object_id',
      intent_action_field: 'requested_action',
      intent_params_field: 'requested_params_json',
      requester_field: 'requester_actor_id',
      assignee_role_field: 'assignee_role',
      accept_op: '',
      decline_op: '',
      id_param: match.primary_key,
      note_param: 'resolution_note',
      settled_run_param: 'settled_run_id',
    };
  }, [workQueue, schema]);

  useEffect(() => {
    hasLoadedRef.current = false;
    setExpandedOverrides({});
  }, [meta.actor.actor_id]);

  const loadItems = useCallback(
    async (forceSpinner = false) => {
      if (!effectiveQueue) {
        setItems([]);
        return;
      }
      const showSpinner = forceSpinner || !hasLoadedRef.current;
      if (showSpinner) {
        setLoading(true);
      }
      try {
        const res = await consoleApi.listObjects(effectiveQueue.object_type);
        setItems(res.items || []);
        hasLoadedRef.current = true;
      } catch {
        if (!hasLoadedRef.current) {
          setItems([]);
        }
      } finally {
        if (showSpinner) {
          setLoading(false);
        }
      }
    },
    [effectiveQueue, meta.actor.actor_id]
  );

  useEffect(() => {
    loadItems(!hasLoadedRef.current);
  }, [loadItems, refreshTick]);

  const handleResolve = async (item: RecordInstance, decision: 'approve' | 'reject') => {
    if (!effectiveQueue) return;
    const trimmedNote = (notes[item.object_id] || '').trim();
    if (decision === 'reject' && requireRejectReason && !trimmedNote) {
      const msg = '请填写明确的驳回原因，系统将沉淀该反馈用于改进业务规则。';
      setCardErrors((prev) => ({ ...prev, [item.object_id]: msg }));
      onActionCompleted({ ok: false, text: '请先填写驳回原因后再提交驳回' });
      return;
    }
    setBusyId(item.object_id);
    setCardErrors((prev) => {
      if (!prev[item.object_id]) return prev;
      const next = { ...prev };
      delete next[item.object_id];
      return next;
    });
    try {
      const note = trimmedNote || (decision === 'approve' ? '同意批准执行' : '审核驳回');
      const assigneeRole = String(item.properties[effectiveQueue.assignee_role_field] || '');
      const res = await consoleApi.resolveWorkItem(
        item.object_id,
        decision,
        note,
        effectiveQueue.object_type
      );
      if (res.ok && res.committed) {
        onActionCompleted({
          ok: true,
          text:
            decision === 'approve'
              ? `已批准并完成结算「${item.object_id}」，核心记录与审计流已同步更新。`
              : `已驳回事项「${item.object_id}」，目标${terms.recordNoun}保持原状。`,
        });
        await loadItems(false);
      } else {
        let friendly = translateError(res.error_code, res.error, res.hint_zh, meta.display);
        if (res.error_code === 'WORK_CARD_ASSIGNEE_MISMATCH') {
          friendly = `权限不足：该事项须由「${displayRoleName(assigneeRole, meta.display)}」签批。`;
        } else if (res.error_code === 'SOD_SELF_APPROVAL_FORBIDDEN') {
          friendly = '职责分离拦截：发起人不可审批自己提交的事项。';
        }
        setCardErrors((prev) => ({ ...prev, [item.object_id]: friendly }));
        onActionCompleted({ ok: false, text: friendly });
      }
    } catch (err) {
      const friendly = err instanceof Error ? err.message : '操作执行未通过校验';
      setCardErrors((prev) => ({ ...prev, [item.object_id]: friendly }));
      onActionCompleted({ ok: false, text: friendly });
    } finally {
      setBusyId(null);
    }
  };

  const activeSet = useMemo(
    () => new Set(effectiveQueue?.active_statuses || ['OPEN', 'IN_PROGRESS', 'SLA_BREACHED']),
    [effectiveQueue]
  );

  const directoryEntries = useMemo(() => {
    const entries = Object.values(meta.actor_directory || {});
    if (entries.length > 0) return entries;
    const fallback: MemberDirectoryEntry[] = (meta.demo_actors || []).map((d) => ({
      actor_id: d.actor_id,
      display_name: d.display_name,
      actor_kind: d.actor_kind || 'human',
      role: d.role,
      role_label: displayRoleName(d.role, meta.display),
      title: d.title,
      worker_id: null,
      enabled: true,
      status: 'ONLINE',
    }));
    if (!fallback.some((f) => f.actor_id === meta.actor.actor_id)) {
      fallback.push({
        actor_id: meta.actor.actor_id,
        display_name: meta.actor.display_name,
        actor_kind: meta.actor.actor_kind || 'human',
        role: meta.actor.role,
        role_label: displayRoleName(meta.actor.role, meta.display),
        title: meta.actor.title,
        worker_id: null,
        enabled: true,
        status: 'ONLINE',
      });
    }
    return fallback;
  }, [meta.actor_directory, meta.demo_actors, meta.actor, meta.display]);

  const roleList = useMemo(() => {
    const roles = new Set<string>();
    const assigneeField = effectiveQueue?.assignee_role_field || 'assignee_role';
    for (const it of items) {
      const r = String(it.properties[assigneeField] || '').trim();
      if (r && r !== 'system') roles.add(r);
    }
    for (const m of directoryEntries) {
      if (m.role && m.role !== 'admin' && m.role !== 'system') {
        roles.add(m.role);
      }
    }
    if (meta.actor.role && meta.actor.role !== 'admin' && meta.actor.role !== 'system') {
      roles.add(meta.actor.role);
    }
    const ordered: string[] = [];
    if (meta.actor.role && roles.has(meta.actor.role)) {
      ordered.push(meta.actor.role);
      roles.delete(meta.actor.role);
    }
    return [...ordered, ...Array.from(roles).sort()];
  }, [items, effectiveQueue, directoryEntries, meta.actor.role]);

  const roleCounts = useMemo(() => {
    const counts: Record<string, { active: number; total: number }> = {};
    const statusField = effectiveQueue?.status_field || 'status';
    const assigneeField = effectiveQueue?.assignee_role_field || 'assignee_role';
    for (const it of items) {
      const r = String(it.properties[assigneeField] || '').trim();
      if (!r) continue;
      if (!counts[r]) counts[r] = { active: 0, total: 0 };
      counts[r].total += 1;
      if (activeSet.has(String(it.properties[statusField] || ''))) {
        counts[r].active += 1;
      }
    }
    return counts;
  }, [items, effectiveQueue, activeSet]);

  const urlRole = searchParams.get('role');
  const focusId = searchParams.get('focus') || '';

  const selectedRole = useMemo(() => {
    const roleSet = new Set(roleList);
    if (urlRole === 'ALL') return 'ALL';
    if (urlRole && roleSet.has(urlRole)) return urlRole;
    if (meta.actor.role && roleSet.has(meta.actor.role)) return meta.actor.role;
    return 'ALL';
  }, [urlRole, roleList, meta.actor.role]);

  const selectRoleTab = (nextRole: string) => {
    setExpandedOverrides({});
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev);
      next.delete('focus');
      if (nextRole === selectedRole) return next;
      next.set('role', nextRole);
      return next;
    });
  };

  const jumpToOrder = (itemId: string, preferredRole?: string) => {
    setShowCompleted(true);
    setExpandedOverrides({});
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev);
      if (preferredRole && roleList.includes(preferredRole)) {
        next.set('role', preferredRole);
      } else {
        next.set('role', 'ALL');
      }
      next.set('focus', itemId);
      return next;
    });
  };

  const roleRoster = useMemo(() => {
    if (selectedRole === 'ALL') return [];
    return directoryEntries.filter((m) => m.role === selectedRole);
  }, [directoryEntries, selectedRole]);

  const itemById = useMemo(() => {
    const map: Record<string, RecordInstance> = {};
    for (const it of items) map[it.object_id] = it;
    return map;
  }, [items]);

  const childrenByParent = useMemo(() => {
    const map: Record<string, RecordInstance[]> = {};
    for (const it of items) {
      const pid = String(it.properties['parent_order_id'] || '').trim();
      if (pid) {
        if (!map[pid]) map[pid] = [];
        map[pid].push(it);
      }
    }
    return map;
  }, [items]);

  const findDownstreamActiveApproval = useCallback(
    (rootItem: RecordInstance): RecordInstance | null => {
      if (!effectiveQueue) return null;
      const visited = new Set<string>([rootItem.object_id]);
      const queue: Array<{ cur: RecordInstance; depth: number }> = (
        childrenByParent[rootItem.object_id] || []
      ).map((ch) => ({ cur: ch, depth: 1 }));
      while (queue.length > 0) {
        const next = queue.shift()!;
        if (visited.has(next.cur.object_id)) continue;
        visited.add(next.cur.object_id);
        const kindVal = String(next.cur.properties[effectiveQueue.kind_field] || '');
        const stVal = String(next.cur.properties[effectiveQueue.status_field] || '');
        if (kindVal === 'APPROVAL' && activeSet.has(stVal)) {
          return next.cur;
        }
        if (next.depth < 4) {
          for (const gc of childrenByParent[next.cur.object_id] || []) {
            queue.push({ cur: gc, depth: next.depth + 1 });
          }
        }
      }
      // Fallback for legacy ESCALATED items without explicit parent_order_id on APPROVAL card
      const rootStatus = String(rootItem.properties[effectiveQueue.status_field] || '');
      if (rootStatus === 'ESCALATED') {
        const rootAct = String(rootItem.properties[effectiveQueue.intent_action_field] || '');
        const rootTarget = String(rootItem.properties[effectiveQueue.target_id_field] || '');
        const legacyMatch = items.find((cand) => {
          const cKind = String(cand.properties[effectiveQueue.kind_field] || '');
          const cSt = String(cand.properties[effectiveQueue.status_field] || '');
          const cPid = String(cand.properties['parent_order_id'] || '').trim();
          const cAct = String(cand.properties[effectiveQueue.intent_action_field] || '');
          const cTarget = String(cand.properties[effectiveQueue.target_id_field] || '');
          return (
            cKind === 'APPROVAL' &&
            activeSet.has(cSt) &&
            !cPid &&
            cAct === rootAct &&
            (!rootTarget || cTarget === rootTarget)
          );
        });
        if (legacyMatch) return legacyMatch;
      }
      return null;
    },
    [effectiveQueue, childrenByParent, activeSet, items]
  );

  if (!effectiveQueue) {
    return (
      <div className="rounded-xl border border-slate-200/80 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
        <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
          <ClipboardCheck className="h-4 w-4 text-blue-700" />
          <span>协同审批收件箱</span>
        </div>
        <p className="mt-3 text-xs leading-relaxed text-slate-500">
          当前模型未配置待办协同队列。您可以在右侧{terms.recordNoun}列表中浏览并查看各实体明细与关联关系。
        </p>
      </div>
    );
  }

  const totalActiveCount = items.filter((it) =>
    activeSet.has(String(it.properties[effectiveQueue.status_field] || ''))
  ).length;

  const roleFilteredItems =
    selectedRole === 'ALL'
      ? items
      : items.filter(
          (it) => String(it.properties[effectiveQueue.assignee_role_field] || '') === selectedRole
        );

  const visibleItems = roleFilteredItems.filter((it) => {
    if (showCompleted) return true;
    const st = String(it.properties[effectiveQueue.status_field] || '');
    if (activeSet.has(st)) return true;
    if (st === 'ESCALATED' && findDownstreamActiveApproval(it) !== null) return true;
    return false;
  });

  const activeCountInTab = roleFilteredItems.filter((it) =>
    activeSet.has(String(it.properties[effectiveQueue.status_field] || ''))
  ).length;

  return (
    <div className="flex flex-col rounded-xl border border-slate-200/80 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-amber-50 text-amber-700 ring-1 ring-amber-200/70">
            <ClipboardCheck className="h-4 w-4" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-semibold text-slate-900">
                {selectedRole === 'ALL'
                  ? '全岗位协同一览收件箱'
                  : `${displayRoleName(selectedRole, meta.display)} · 岗位收件箱`}
              </h2>
              <span
                data-testid="inbox-active-count"
                className="inline-flex items-center rounded-full bg-amber-100 px-2 py-0.5 font-mono text-xs font-semibold tabular-nums text-amber-800"
              >
                {activeCountInTab} 待办
              </span>
            </div>
            <p className="text-xs text-slate-500">
              同岗位人工主管与数字员工共用同一收件箱队列，跨岗默认只读旁观
            </p>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <button
            type="button"
            data-testid="inbox-toggle-completed"
            onClick={() => setShowCompleted((v) => !v)}
            className="shrink-0 whitespace-nowrap rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-600 transition hover:bg-slate-50"
          >
            {showCompleted ? '只看待办' : `全部 (${roleFilteredItems.length})`}
          </button>
          <button
            type="button"
            onClick={() => loadItems(true)}
            title="刷新待办"
            className="rounded-lg border border-slate-200 p-1.5 text-slate-500 transition hover:bg-slate-50 hover:text-slate-700"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </div>

      {/* 1 Role = 1 Inbox Switcher Tabs */}
      {roleList.length > 0 && (
        <div
          data-testid="role-inbox-tabs"
          className="flex flex-wrap items-center gap-1.5 border-b border-slate-100 bg-slate-50/70 px-4 py-2.5"
        >
          {roleList.map((r) => {
            const cnt = roleCounts[r]?.active ?? 0;
            const hasAgent = directoryEntries.some(
              (m) => m.role === r && m.actor_kind === 'agent' && m.enabled
            );
            const active = selectedRole === r;
            return (
              <button
                key={r}
                type="button"
                data-testid={`role-inbox-tab-${r}`}
                onClick={() => selectRoleTab(r)}
                className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                  active
                    ? 'bg-[#0F172A] text-white shadow-sm'
                    : 'border border-slate-200 bg-white text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                }`}
              >
                {hasAgent && (
                  <Bot className={`h-3 w-3 ${active ? 'text-indigo-300' : 'text-indigo-600'}`} />
                )}
                <span>{displayRoleName(r, meta.display)}</span>
                <span
                  className={`rounded-full px-1.5 py-0 font-mono text-[10px] font-semibold tabular-nums ${
                    active ? 'bg-white/20 text-white' : 'bg-slate-100 text-slate-700'
                  }`}
                >
                  {cnt}
                </span>
              </button>
            );
          })}
          <button
            type="button"
            data-testid="role-inbox-tab-ALL"
            onClick={() => selectRoleTab('ALL')}
            className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-medium transition ${
              selectedRole === 'ALL'
                ? 'bg-[#0F172A] text-white shadow-sm'
                : 'border border-slate-200 bg-white text-slate-600 hover:bg-slate-100 hover:text-slate-900'
            }`}
          >
            <span>全部岗位</span>
            <span
              className={`rounded-full px-1.5 py-0 font-mono text-[10px] font-semibold tabular-nums ${
                selectedRole === 'ALL' ? 'bg-white/20 text-white' : 'bg-slate-100 text-slate-700'
              }`}
            >
              {totalActiveCount}
            </span>
          </button>
        </div>
      )}

      {/* Role Roster Strip showing human & digital employee shared ownership */}
      {selectedRole !== 'ALL' && roleRoster.length > 0 && (
        <div
          data-testid="role-inbox-roster"
          className="flex flex-wrap items-center gap-2 border-b border-slate-100 bg-indigo-50/30 px-4 py-2 text-[11px] text-slate-600"
        >
          <span className="shrink-0 font-medium text-slate-500">本岗位值守成员：</span>
          {roleRoster.map((member) => (
            <span key={member.actor_id} className="inline-flex items-center gap-1">
              <ActorBadge
                meta={meta}
                actorId={member.actor_id}
                compact
                showStatus
              />
              {onOpenAgentChat && member.actor_kind === 'agent' && (
                <button
                  type="button"
                  data-testid={`roster-agent-chat-${member.actor_id}`}
                  onClick={() => onOpenAgentChat(member.actor_id, { autoAsk: true })}
                  className="inline-flex items-center gap-0.5 rounded-md bg-indigo-600 px-1.5 py-0.5 text-[10px] font-semibold text-white hover:bg-indigo-700"
                >
                  <MessageSquare className="h-2.5 w-2.5" />
                  <span>对话</span>
                </button>
              )}
            </span>
          ))}
        </div>
      )}

      <div className="divide-y divide-slate-100">
        {visibleItems.length === 0 ? (
          <div className="px-5 py-10 text-center">
            <CheckCircle2 className="mx-auto h-8 w-8 text-emerald-500" />
            <p className="mt-2 text-sm font-medium text-slate-700">当前岗位收件箱待办已清零</p>
            <p className="mt-1 text-xs text-slate-400">
              可切换上方岗位页签旁观其他岗位，或点击「全部 ({roleFilteredItems.length})」查看已归档回执
            </p>
          </div>
        ) : (
          visibleItems.map((it) => {
            const p = it.properties;
            const stVal = String(p[effectiveQueue.status_field] || 'OPEN');
            const badge = getStatusBadgeMeta(stVal, meta.display);
            const targetType = String(p[effectiveQueue.target_type_field] || '');
            const targetId = String(p[effectiveQueue.target_id_field] || '');
            const actionName = String(p[effectiveQueue.intent_action_field] || '');
            const assigneeRole = String(p[effectiveQueue.assignee_role_field] || '');
            const requesterId = String(p[effectiveQueue.requester_field] || '');
            const claimedById = String(p['claimed_by_actor_id'] || '');
            const resolvedById = String(p['resolved_by_actor_id'] || '');
            const parentOrderId = String(p['parent_order_id'] || '');
            const externalRef = String(p['external_ref'] || '');
            const titleFieldVal = String(p['title'] || '');
            const slaDue = String(p['sla_due_at'] || '');
            const resNote = String(p['resolution_note'] || '');
            const isActive = activeSet.has(stVal);
            const isDirectAssignee = !assigneeRole || meta.actor.role === assigneeRole;
            const isAdminCrossRole = !isDirectAssignee && meta.actor.role === 'admin';
            const overrideOpen = Boolean(expandedOverrides[it.object_id]);
            const canShowActionBar = isDirectAssignee || (isAdminCrossRole && overrideOpen);
            const isSelf = Boolean(requesterId && requesterId === meta.actor.actor_id);
            const isFocused = Boolean(focusId && focusId === it.object_id);
            const roleAgents = directoryEntries.filter(
              (m) => m.role === assigneeRole && m.actor_kind === 'agent'
            );
            const agentDirectoryMap = new Map(
              directoryEntries
                .filter((m) => m.actor_kind === 'agent')
                .map((m) => [m.actor_id, m])
            );
            const cardAgentId =
              (claimedById && agentDirectoryMap.has(claimedById) && claimedById) ||
              (requesterId && agentDirectoryMap.has(requesterId) && requesterId) ||
              (resolvedById && agentDirectoryMap.has(resolvedById) && resolvedById) ||
              roleAgents[0]?.actor_id ||
              '';
            const downstreamApproval =
              stVal === 'ESCALATED' || stVal === 'CLAIMED' || stVal === 'IN_PROGRESS'
                ? findDownstreamActiveApproval(it)
                : null;
            const downstreamApproverRole = downstreamApproval
              ? String(downstreamApproval.properties[effectiveQueue.assignee_role_field] || '')
              : '';
            const downstreamApproverLabel = downstreamApproverRole
              ? displayRoleName(downstreamApproverRole, meta.display)
              : '审批负责岗';

            return (
              <div
                key={it.object_id}
                data-testid={`workcard-${it.object_id}`}
                className={`p-4 transition hover:bg-slate-50/70 ${
                  isFocused ? 'bg-indigo-50/40 ring-2 ring-inset ring-indigo-300' : ''
                }`}
              >
                {/* Row 1: Meta chips & status */}
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs font-semibold text-slate-700">
                      {it.object_id}
                    </span>
                    <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-600">
                      {displayEnumValue(String(p[effectiveQueue.kind_field] || ''), meta.display)}
                    </span>
                    {parentOrderId && (
                      <button
                        type="button"
                        data-testid={`parent-order-link-${it.object_id}`}
                        onClick={() => {
                          const parentItem = itemById[parentOrderId];
                          const parentRole = parentItem
                            ? String(
                                parentItem.properties[effectiveQueue.assignee_role_field] || ''
                              )
                            : undefined;
                          jumpToOrder(parentOrderId, parentRole);
                          if (effectiveQueue.object_type) {
                            onInspectObject(effectiveQueue.object_type, parentOrderId);
                          }
                        }}
                        className="inline-flex items-center gap-1 rounded bg-indigo-50 px-1.5 py-0.5 font-mono text-[10px] font-medium text-indigo-700 ring-1 ring-indigo-200 hover:bg-indigo-100"
                      >
                        <Link2 className="h-3 w-3" />
                        <span>源指令 {parentOrderId}</span>
                      </button>
                    )}
                  </div>
                  <span
                    className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium ${
                      TONE_CLASSES[badge.tone] || TONE_CLASSES.slate
                    }`}
                  >
                    {badge.label}
                  </span>
                </div>

                {/* Row 2: Plain Chinese summary */}
                <p className="mt-2 text-sm font-semibold leading-snug text-slate-900">
                  {externalRef ||
                    titleFieldVal ||
                    `${displayActionName(actionName, meta.display)} · ${targetId}`}
                </p>

                {/* Row 3: Target link + participant lineage badges */}
                <div className="mt-2 flex flex-wrap items-center gap-x-2.5 gap-y-1.5 text-xs text-slate-500">
                  <button
                    type="button"
                    onClick={() => targetType && targetId && onInspectObject(targetType, targetId)}
                    className="font-medium text-blue-700 underline decoration-blue-200 underline-offset-2 hover:text-blue-900"
                  >
                    关联：{displayEntityName(targetType, meta.display)} {targetId}
                  </button>
                  <span>归属岗位：{displayRoleName(assigneeRole, meta.display)}</span>
                  {requesterId && (
                    <ActorBadge
                      meta={meta}
                      actorId={requesterId}
                      prefix="发起"
                      compact
                      testId={`workcard-requester-${it.object_id}`}
                    />
                  )}
                  {claimedById && (
                    <ActorBadge
                      meta={meta}
                      actorId={claimedById}
                      prefix="在办"
                      compact
                      testId={`workcard-claimer-${it.object_id}`}
                    />
                  )}
                  {resolvedById && (
                    <ActorBadge
                      meta={meta}
                      actorId={resolvedById}
                      prefix="办结"
                      compact
                      testId={`workcard-resolver-${it.object_id}`}
                    />
                  )}
                  {slaDue && (
                    <span className="inline-flex items-center gap-1 font-mono text-[11px] text-slate-400">
                      <Clock className="h-3 w-3" /> {slaDue}
                    </span>
                  )}
                  {onOpenAgentChat && cardAgentId && (
                    <button
                      type="button"
                      data-testid={`workcard-ask-why-${it.object_id}`}
                      onClick={() =>
                        onOpenAgentChat(cardAgentId, {
                          focusItemId: it.object_id,
                          autoAsk: true,
                        })
                      }
                      className="inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-700 hover:bg-indigo-100"
                    >
                      <MessageSquare className="h-3 w-3" />
                      <span>问他为什么</span>
                    </button>
                  )}
                </div>

                {downstreamApproval && (
                  <button
                    type="button"
                    data-testid={`escalation-banner-${it.object_id}`}
                    onClick={() => {
                      setExpandedOverrides({});
                      setSearchParams((prev) => {
                        const next = new URLSearchParams(prev);
                        if (downstreamApproverRole && roleList.includes(downstreamApproverRole)) {
                          next.set('role', downstreamApproverRole);
                        } else {
                          next.set('role', 'ALL');
                        }
                        next.set('focus', downstreamApproval.object_id);
                        return next;
                      });
                    }}
                    className="mt-2.5 flex w-full flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-300 bg-amber-50/90 px-3 py-2 text-left text-xs font-semibold text-amber-900 shadow-sm transition hover:bg-amber-100"
                  >
                    <span>
                      ⏳ 已超限升级至「{downstreamApproverLabel}」收件箱待批（
                      {downstreamApproval.object_id}）
                    </span>
                    <span className="shrink-0 font-bold text-amber-800 underline decoration-amber-400 underline-offset-2">
                      点击前往签批 →
                    </span>
                  </button>
                )}

                {/* Row 4: Preview & Action bar (1 Role = 1 Inbox) or Spectator banner */}
                {isActive ? (
                  <div className="mt-3 space-y-2">
                    {renderItemPreview && <div className="mb-2">{renderItemPreview(it)}</div>}

                    {!isDirectAssignee && (
                      <div
                        data-testid={`spectator-banner-${it.object_id}`}
                        className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200/90 bg-slate-50 px-3 py-2 text-[11px] text-slate-600"
                      >
                        <div className="flex flex-wrap items-center gap-1.5">
                          <Eye className="h-3.5 w-3.5 shrink-0 text-slate-500" />
                          <span>
                            只读旁观视角：该事项归属「{displayRoleName(assigneeRole, meta.display)}」收件箱办理
                          </span>
                          {roleAgents.map((ag) => (
                            <ActorBadge
                              key={ag.actor_id}
                              meta={meta}
                              actorId={ag.actor_id}
                              compact
                              showStatus
                            />
                          ))}
                        </div>
                        {isAdminCrossRole && (
                          <button
                            type="button"
                            data-testid={`admin-override-toggle-${it.object_id}`}
                            onClick={() =>
                              setExpandedOverrides((prev) => ({
                                ...prev,
                                [it.object_id]: !prev[it.object_id],
                              }))
                            }
                            className="inline-flex shrink-0 items-center gap-1 rounded-md border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800 hover:bg-amber-100"
                          >
                            <ShieldAlert className="h-3 w-3" />
                            <span>{overrideOpen ? '收起应急代办' : '管理员应急代办'}</span>
                          </button>
                        )}
                      </div>
                    )}

                    {canShowActionBar && (
                      <>
                        <div className="flex items-center gap-2">
                          <input
                            type="text"
                            data-testid={`note-${it.object_id}`}
                            value={notes[it.object_id] || ''}
                            onChange={(e) =>
                              setNotes((prev) => ({ ...prev, [it.object_id]: e.target.value }))
                            }
                            placeholder={
                              requireRejectReason
                                ? '批注意见（驳回时必填原因，将用于优化数字员工业务规则）'
                                : '批注意见（可选，默认记录签批通过）'
                            }
                            className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-700 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                          />
                        </div>
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="text-[11px] text-slate-500">
                            {isSelf
                              ? '⚠ 您是发起人（受职责分离红线约束不可自批）'
                              : isAdminCrossRole
                                ? '⚠ 管理员应急代办模式：仅在紧急人工兜底时启用'
                                : '✓ 当前账号属于本岗位在岗收件人，可执行签批'}
                          </span>
                          <div className="flex items-center gap-2">
                            <button
                              type="button"
                              data-testid={`reject-${it.object_id}`}
                              disabled={busyId === it.object_id}
                              onClick={() => handleResolve(it, 'reject')}
                              className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs font-medium text-rose-700 transition hover:bg-rose-100 disabled:opacity-50"
                            >
                              <XCircle className="h-3.5 w-3.5" />
                              驳回
                            </button>
                            <button
                              type="button"
                              data-testid={`approve-${it.object_id}`}
                              disabled={busyId === it.object_id}
                              onClick={() => handleResolve(it, 'approve')}
                              className="inline-flex items-center gap-1 rounded-lg bg-[#0F172A] px-3 py-1.5 text-xs font-medium text-white shadow-sm transition hover:bg-slate-800 disabled:opacity-50"
                            >
                              <CheckCircle2 className="h-3.5 w-3.5" />
                              {busyId === it.object_id ? '提交核准中...' : '批准并落库'}
                            </button>
                          </div>
                        </div>
                      </>
                    )}
                    {cardErrors[it.object_id] && (
                      <div
                        data-testid={`workcard-error-${it.object_id}`}
                        className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-800"
                      >
                        {cardErrors[it.object_id]}
                      </div>
                    )}
                  </div>
                ) : (
                  <p className="mt-2 rounded-lg bg-slate-50 px-2.5 py-1.5 text-xs text-slate-600">
                    处理回执：{resNote || '已办结归档'}
                  </p>
                )}
              </div>
            );
          })
        )}
      </div>
    </div>
  );
};
