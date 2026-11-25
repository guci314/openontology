import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  Bot,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  Cpu,
  Database,
  Eye,
  FileCode2,
  MessageSquare,
  PauseCircle,
  Play,
  PlayCircle,
  Plus,
  RefreshCw,
  Send,
  ShieldAlert,
  Terminal,
  Trash2,
  Wrench,
  X,
  Zap,
} from 'lucide-react';
import type {
  AgentChatToolTrace,
  AutonomyModeName,
  ConsoleMeta,
  FdeAgentsResponse,
  FdeSightlineSqlResponse,
  FdeWorkerPromptResponse,
} from '../../api/client';
import { consoleApi } from '../../api/client';
import { LiteMarkdown } from '../../shell/components/LiteMarkdown';

export interface FdeAgentsViewProps {
  meta: ConsoleMeta;
  refreshTick: number;
  onChanged?: () => void;
}

function parseTagsInput(raw: string): string[] {
  const parts = raw
    .split(/[,，\s]+/)
    .map((s) => s.trim())
    .filter(Boolean);
  return Array.from(new Set(parts));
}

interface FdeDebugChatMessage {
  id: string;
  sender: 'user' | 'assistant';
  text: string;
  streaming?: boolean;
  toolTrace?: AgentChatToolTrace[];
  mutated?: boolean;
}

const FDE_DEBUG_QUICK_PROMPTS: Array<{ id: string; label: string; prompt: string }> = [
  {
    id: 'inbox',
    label: '巡检收件箱与行动日志',
    prompt: '请巡检你的收件箱待办，并汇报近期执行步进与跨岗协作/转审情况。',
  },
  {
    id: 'scope',
    label: '查可见数据范围',
    prompt: '请调用工具汇报你当前可见的数据表结构与业务记录范围（含行级权限与脱敏列）。',
  },
  {
    id: 'masked',
    label: '探测脱敏列防侧信道拦截',
    prompt: '请验证脱敏字段与防侧信道拦截效果（尝试探测敏感字段条件查询并返回内核拦截码）。',
  },
  {
    id: 'policy',
    label: '汇报岗位权限与限额红线',
    prompt: '请如实汇报你的身份标识、岗位、RLS 标签、自治档位、限额阈值与急停红线。',
  },
];

export const FdeAgentsView: React.FC<FdeAgentsViewProps> = ({
  meta,
  refreshTick,
  onChanged,
}) => {
  const [searchParams, setSearchParams] = useSearchParams();
  const [agentsData, setAgentsData] = useState<FdeAgentsResponse | null>(null);
  const [selectedActorId, setSelectedActorId] = useState<string>(meta.actor.actor_id);
  const [sqlText, setSqlText] = useState<string>('');
  const [sqlResult, setSqlResult] = useState<FdeSightlineSqlResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [actionErr, setActionErr] = useState<string | null>(null);
  const [autoPoll, setAutoPoll] = useState(false);

  // Engineering debug chat console state
  const [debugWorkerId, setDebugWorkerId] = useState<string>('');
  const [debugWriteMode, setDebugWriteMode] = useState<boolean>(false);
  const [debugMessagesByWorker, setDebugMessagesByWorker] = useState<
    Record<string, FdeDebugChatMessage[]>
  >({});
  const [debugInput, setDebugInput] = useState<string>('');
  const [debugBusy, setDebugBusy] = useState<boolean>(false);
  const [expandedTraces, setExpandedTraces] = useState<Record<string, boolean>>({});
  const debugPanelRef = useRef<HTMLDivElement | null>(null);

  // Provision modal state
  const [provisionOpen, setProvisionOpen] = useState(false);
  const [provRole, setProvRole] = useState('');
  const [provActorId, setProvActorId] = useState('');
  const [actorIdDirty, setActorIdDirty] = useState(false);
  const [provName, setProvName] = useState('');
  const [provTagsText, setProvTagsText] = useState('*');
  const [provMode, setProvMode] = useState<AutonomyModeName>('SHADOW');
  const [provMaxValue, setProvMaxValue] = useState('10');
  const [provCustomInstr, setProvCustomInstr] = useState('');
  const [provSyncOrg, setProvSyncOrg] = useState(false);
  const [provUnitId, setProvUnitId] = useState('');
  const [previewPrompt, setPreviewPrompt] = useState('');
  const [previewBusy, setPreviewBusy] = useState(false);
  const [provisionBusy, setProvisionBusy] = useState(false);
  const [provisionErr, setProvisionErr] = useState<string | null>(null);
  const [copiedPrompt, setCopiedPrompt] = useState(false);

  // Inspect existing worker prompt modal
  const [inspectPrompt, setInspectPrompt] = useState<FdeWorkerPromptResponse | null>(null);

  const loadAgents = useCallback(async () => {
    if (!meta.capabilities.is_admin_ops) return;
    try {
      const res = await consoleApi.getFdeAgents();
      setAgentsData(res);
      const firstHint = res.table_hints[0];
      if (firstHint && !sqlText) {
        setSqlText(`SELECT * FROM ${firstHint.table} LIMIT 5`);
      }
      const internalAgents = res.agents.filter((ag) => ag.kind !== 'external');
      if (!provRole && internalAgents.length > 0) {
        setProvRole(internalAgents[0].role);
      }
      if (!provUnitId && res.org_units && res.org_units.length > 0) {
        setProvUnitId(res.org_units[0].unit_id);
      }
    } catch {
      // handled cleanly by empty state
    }
  }, [meta.capabilities.is_admin_ops, provRole, provUnitId, sqlText]);

  useEffect(() => {
    loadAgents();
  }, [loadAgents, meta.actor.actor_id, refreshTick]);

  // Suggest fresh actor_id when role changes and user hasn't manually edited actor_id
  useEffect(() => {
    if (!provisionOpen || !provRole || actorIdDirty) return;
    const existingIds = new Set<string>([
      ...(agentsData?.sample_actors || []).map((a) => a.actor_id),
      ...(agentsData?.role_workers?.workers || []).map((w) => w.actor_id),
    ]);
    const slug = provRole.toLowerCase().replace(/[^a-z0-9_-]+/g, '-');
    let idx = 1;
    let cand = `agent-${slug}-01`;
    while (existingIds.has(cand)) {
      idx += 1;
      cand = `agent-${slug}-${String(idx).padStart(2, '0')}`;
    }
    setProvActorId(cand);
  }, [provisionOpen, provRole, actorIdDirty, agentsData]);

  // Live deterministic prompt preview when provision modal inputs change
  useEffect(() => {
    if (!provisionOpen || !provRole) return;
    let cancelled = false;
    const timer = setTimeout(async () => {
      setPreviewBusy(true);
      try {
        const parsedMax =
          provMode === 'AUTO_UNDER_CEILING' && provMaxValue.trim()
            ? Number(provMaxValue)
            : null;
        const res = await consoleApi.previewFdeAgentPrompt({
          role: provRole,
          actor_id: provActorId.trim() || undefined,
          display_name: provName.trim(),
          clearance_tags: parseTagsInput(provTagsText),
          initial_mode: provMode,
          max_value: Number.isFinite(parsedMax as number) ? parsedMax : null,
          custom_instructions: provCustomInstr,
        });
        if (!cancelled) {
          setPreviewPrompt(res.system_prompt);
        }
      } catch {
        // wait for valid inputs
      } finally {
        if (!cancelled) setPreviewBusy(false);
      }
    }, 120);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [
    provisionOpen,
    provRole,
    provActorId,
    provName,
    provTagsText,
    provMode,
    provMaxValue,
    provCustomInstr,
  ]);

  // Optional lightweight 5s auto-poll for RoleAgentWorkers (off by default, cleaned up cleanly)
  useEffect(() => {
    if (!autoPoll || !meta.capabilities.is_admin_ops) return undefined;
    const intervalId = setInterval(async () => {
      try {
        await consoleApi.tickFdeWorkers({ max_rounds: 3 });
        await loadAgents();
      } catch {
        // ignore transient errors in background poll
      }
    }, 5000);
    return () => clearInterval(intervalId);
  }, [autoPoll, loadAgents, meta.capabilities.is_admin_ops]);

  const sampleActors = agentsData?.sample_actors || [];
  const selectedSample = useMemo(
    () => sampleActors.find((a) => a.actor_id === selectedActorId) || sampleActors[0] || null,
    [sampleActors, selectedActorId]
  );
  const actorByRole = useMemo(() => {
    const byRole = new Map<string, (typeof sampleActors)[number]>();
    for (const actor of sampleActors) {
      if (!byRole.has(actor.role)) {
        byRole.set(actor.role, actor);
      }
    }
    return byRole;
  }, [sampleActors]);

  const suggestedScopeTags = useMemo(() => {
    const out = new Set<string>(['*']);
    for (const a of sampleActors) {
      for (const t of a.clearance_tags || []) {
        if (t) out.add(t);
      }
    }
    return Array.from(out).slice(0, 8);
  }, [sampleActors]);

  const primaryHint = agentsData?.table_hints[0] || null;
  const maskedHint =
    agentsData?.table_hints.find((h) => h.masked_columns.length > 0) || primaryHint;

  if (!meta.capabilities.is_admin_ops) {
    return (
      <div
        data-testid="fde-agents-page"
        className="rounded-xl border border-amber-200 bg-amber-50 p-6 text-sm text-amber-900"
      >
        当前角色「{meta.actor.title}」不具备 FDE 运维权限，请切换为管理员/财务总监账号。
      </div>
    );
  }

  const openProvisionModal = () => {
    const firstRole = agentsData?.agents[0]?.role || provRole || '';
    setProvRole(firstRole);
    setActorIdDirty(false);
    setProvName('');
    setProvTagsText('*');
    setProvMode('SHADOW');
    setProvCustomInstr('');
    setProvisionErr(null);
    setProvisionOpen(true);
  };

  const handleProvisionSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!provRole) return;
    setProvisionBusy(true);
    setProvisionErr(null);
    try {
      const parsedMax =
        provMode === 'AUTO_UNDER_CEILING' && provMaxValue.trim()
          ? Number(provMaxValue)
          : null;
      const res = await consoleApi.provisionFdeAgentInstance({
        role: provRole,
        actor_id: provActorId.trim() || undefined,
        display_name: provName.trim(),
        clearance_tags: parseTagsInput(provTagsText),
        initial_mode: provMode,
        max_value: Number.isFinite(parsedMax as number) ? parsedMax : null,
        custom_instructions: provCustomInstr,
        sync_to_org_directory: provSyncOrg,
        unit_id: provSyncOrg ? provUnitId : '',
      });
      setAgentsData(res);
      if (res.created?.actor_id) {
        setSelectedActorId(res.created.actor_id);
      }
      setProvisionOpen(false);
      onChanged?.();
    } catch (err) {
      setProvisionErr(err instanceof Error ? err.message : '生成岗位 Agent 失败');
    } finally {
      setProvisionBusy(false);
    }
  };

  const handleToggleWorker = async (workerId: string, nextEnabled: boolean) => {
    setBusy(true);
    setActionErr(null);
    try {
      const res = await consoleApi.toggleFdeAgentInstance(workerId, nextEnabled);
      setAgentsData(res);
      onChanged?.();
    } catch (err) {
      setActionErr(err instanceof Error ? err.message : '切换 Agent 上岗状态失败');
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteWorker = async (workerId: string) => {
    setBusy(true);
    setActionErr(null);
    try {
      const res = await consoleApi.deleteFdeAgentInstance(workerId);
      setAgentsData(res);
      onChanged?.();
    } catch (err) {
      setActionErr(err instanceof Error ? err.message : '移除 Agent 实例失败');
    } finally {
      setBusy(false);
    }
  };

  const handleInspectWorkerPrompt = async (workerId: string) => {
    setBusy(true);
    setActionErr(null);
    try {
      const res = await consoleApi.getFdeAgentPrompt(workerId);
      setInspectPrompt(res);
    } catch (err) {
      setActionErr(err instanceof Error ? err.message : '加载 System Prompt 失败');
    } finally {
      setBusy(false);
    }
  };

  const copyPromptText = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedPrompt(true);
      setTimeout(() => setCopiedPrompt(false), 1500);
    } catch {
      // ignore clipboard errors in headless mode
    }
  };

  const executeSql = async (overrideSql?: string) => {
    const query = (overrideSql ?? sqlText).trim();
    if (!query) return;
    setBusy(true);
    try {
      const roleToUse = selectedSample?.role || meta.actor.role;
      const actorIdToUse = selectedSample?.actor_id || meta.actor.actor_id;
      const res = await consoleApi.runFdeSightlineSql({
        role: roleToUse,
        actor_id: actorIdToUse,
        sql: query,
      });
      setSqlResult(res);
    } finally {
      setBusy(false);
    }
  };

  const tickRoleWorkers = async () => {
    setBusy(true);
    try {
      await consoleApi.tickFdeWorkers({ max_rounds: 3 });
      await loadAgents();
    } finally {
      setBusy(false);
    }
  };

  const roleWorkers = agentsData?.role_workers;
  const workerList = roleWorkers?.workers || [];
  const orgUnits = agentsData?.org_units || [];

  const chatParam = searchParams.get('chat') || '';
  useEffect(() => {
    if (workerList.length === 0) return;
    if (chatParam) {
      const matched = workerList.find(
        (w) => w.actor_id === chatParam || w.worker_id === chatParam
      );
      if (matched) {
        setDebugWorkerId(matched.worker_id);
        setSelectedActorId(matched.actor_id);
        return;
      }
    }
    if (!debugWorkerId || !workerList.some((w) => w.worker_id === debugWorkerId)) {
      setDebugWorkerId(workerList[0].worker_id);
    }
  }, [chatParam, workerList, debugWorkerId]);

  const activeDebugWorker = useMemo(
    () => workerList.find((w) => w.worker_id === debugWorkerId) || workerList[0] || null,
    [workerList, debugWorkerId]
  );

  const debugMessages = activeDebugWorker
    ? debugMessagesByWorker[activeDebugWorker.worker_id] || []
    : [];

  const patchDebugMessage = (
    targetWorkerId: string,
    msgId: string,
    updater: (cur: FdeDebugChatMessage) => FdeDebugChatMessage
  ) => {
    setDebugMessagesByWorker((prev) => ({
      ...prev,
      [targetWorkerId]: (prev[targetWorkerId] || []).map((m) =>
        m.id === msgId ? updater(m) : m
      ),
    }));
  };

  const sendDebugChat = async (textToSend: string) => {
    if (!activeDebugWorker || debugBusy) return;
    const trimmed = textToSend.trim();
    if (!trimmed) return;
    const targetWid = activeDebugWorker.worker_id;
    const prevMsgs = debugMessagesByWorker[targetWid] || [];
    const historyTurns = prevMsgs
      .filter((m) => m.text.trim().length > 0)
      .slice(-8)
      .map((m) => ({ role: m.sender, content: m.text }));
    const now = Date.now();
    const userMsg: FdeDebugChatMessage = {
      id: `fdu-${now}`,
      sender: 'user',
      text: trimmed,
    };
    const replyId = `fda-${now}`;
    const placeholderMsg: FdeDebugChatMessage = {
      id: replyId,
      sender: 'assistant',
      text: '',
      streaming: true,
      toolTrace: [],
    };
    setDebugMessagesByWorker((prev) => ({
      ...prev,
      [targetWid]: [...(prev[targetWid] || []), userMsg, placeholderMsg],
    }));
    setDebugInput('');
    setDebugBusy(true);

    try {
      let receivedDone = false;
      await consoleApi.streamFdeAgentInstanceChat(
        activeDebugWorker.actor_id || targetWid,
        trimmed,
        {
          history: historyTurns,
          allow_governed_write: debugWriteMode,
        },
        {
          onToolResult: (trace) => {
            patchDebugMessage(targetWid, replyId, (cur) => ({
              ...cur,
              toolTrace: [...(cur.toolTrace || []), trace],
            }));
          },
          onDelta: (chunk) => {
            patchDebugMessage(targetWid, replyId, (cur) => ({
              ...cur,
              text: `${cur.text}${chunk}`,
            }));
          },
          onDone: (res) => {
            receivedDone = true;
            patchDebugMessage(targetWid, replyId, (cur) => ({
              ...cur,
              text: res.reply || cur.text,
              streaming: false,
              toolTrace: res.tool_trace?.length ? res.tool_trace : cur.toolTrace,
              mutated: res.mutated,
            }));
            if (res.mutated) {
              loadAgents();
              onChanged?.();
            }
          },
          onError: (errText) => {
            receivedDone = true;
            patchDebugMessage(targetWid, replyId, (cur) => ({
              ...cur,
              text: cur.text || errText,
              streaming: false,
            }));
          },
        }
      );
      if (!receivedDone) {
        patchDebugMessage(targetWid, replyId, (cur) => ({
          ...cur,
          streaming: false,
        }));
      }
    } catch (err) {
      patchDebugMessage(targetWid, replyId, (cur) => ({
        ...cur,
        text: err instanceof Error ? err.message : '岗位 Agent 对话调试请求失败',
        streaming: false,
      }));
    } finally {
      setDebugBusy(false);
    }
  };

  const focusDebugWorker = (workerId: string, actorId: string) => {
    setDebugWorkerId(workerId);
    setSelectedActorId(actorId);
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev);
      next.set('chat', actorId);
      return next;
    });
    debugPanelRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  };

  return (
    <div className="space-y-5" data-testid="fde-agents-page">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200/80 bg-white px-5 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-50 text-indigo-700 ring-1 ring-indigo-200">
            <Bot className="h-5 w-5" />
          </div>
          <div>
            <h2 className="text-base font-bold text-slate-900">
              2 · 岗位 Agent 招募上岗与实时 Sightline 透视台
            </h2>
            <p className="text-xs text-slate-500">
              从 M1 本体自动编译确定性 System Prompt 并绑定受控自治档位与 MCP 工具，支持随时招募、上岗/下岗与 ANSI SQL 验真
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="rounded-full bg-indigo-50 px-3 py-1 text-xs font-semibold text-indigo-700 ring-1 ring-indigo-200">
            {agentsData?.agents.length ?? 0} 个岗位 · {workerList.length} 个在册 Agent
          </span>
          <button
            type="button"
            data-testid="fde-provision-agent-btn"
            onClick={openProvisionModal}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700"
          >
            <Plus className="h-4 w-4" />
            <span>生成岗位 Agent</span>
          </button>
        </div>
      </div>

      {actionErr && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-800">
          {actionErr}
        </div>
      )}

      {workerList.length > 0 && (
        <div
          data-testid="fde-role-workers-panel"
          className="space-y-3 rounded-xl border border-indigo-200/80 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <Zap className="h-4 w-4 text-indigo-600" />
              <span className="font-bold text-slate-900">
                在岗岗位 Agent 实例编队 ({roleWorkers?.active_worker_count ?? workerList.filter((w) => w.enabled !== false).length}/{workerList.length})
              </span>
              <span
                data-testid="fde-autopilot-status-badge"
                className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold ring-1 ${
                  roleWorkers?.autopilot?.running
                    ? 'bg-emerald-50 text-emerald-700 ring-emerald-200'
                    : 'bg-slate-100 text-slate-600 ring-slate-200'
                }`}
              >
                {roleWorkers?.autopilot?.running
                  ? '后台守护进程：运行中'
                  : '后台守护进程：待机'}
              </span>
              {roleWorkers?.work_item_types && roleWorkers.work_item_types.length > 0 && (
                <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-600">
                  WorkItem: {roleWorkers.work_item_types.join(', ')}
                </span>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-medium text-slate-700">
                <input
                  type="checkbox"
                  data-testid="fde-workers-autopoll-toggle"
                  checked={autoPoll}
                  onChange={(e) => setAutoPoll(e.target.checked)}
                  className="rounded border-slate-300 text-indigo-600"
                />
                <span>5s 自动巡检</span>
                {autoPoll && <RefreshCw className="h-3 w-3 animate-spin text-indigo-600" />}
              </label>
              <button
                type="button"
                data-testid="fde-role-workers-tick-btn"
                disabled={busy}
                onClick={tickRoleWorkers}
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                <Zap className="h-3.5 w-3.5" />
                <span>触发岗位 Agent 自动接力</span>
              </button>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
            {workerList.map((w) => {
              const isEnabled = w.enabled !== false;
              const statusBadge = !isEnabled
                ? { text: '已下岗暂停', cls: 'bg-slate-200 text-slate-700' }
                : w.halted
                  ? { text: '熔断暂停', cls: 'bg-rose-100 text-rose-700' }
                  : { text: '在岗', cls: 'bg-emerald-100 text-emerald-700' };
              return (
                <div
                  key={w.worker_id}
                  data-testid={`fde-worker-card-${w.worker_id}`}
                  className={`flex flex-col justify-between gap-2.5 rounded-xl border px-3.5 py-3 text-xs ${
                    isEnabled
                      ? 'border-slate-200/90 bg-slate-50/70'
                      : 'border-slate-200/70 bg-slate-100/70 opacity-85'
                  }`}
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-1.5">
                        <span className="font-bold text-slate-900">{w.display_name}</span>
                        <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${statusBadge.cls}`}>
                          {statusBadge.text}
                        </span>
                      </div>
                      <div className="mt-0.5 font-mono text-[10px] text-slate-500">
                        {w.actor_id} · {w.role_label} ({w.role}) · RLS: {w.clearance_tags.join(', ') || '公共'}
                      </div>
                    </div>
                    <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-[10px] font-semibold text-indigo-700 ring-1 ring-indigo-200/80">
                      待办 {w.pending_count} · 在办 {w.active_item_count ?? w.pending_count} · 完结 {w.completed_item_count ?? 0} · {w.autonomy_mode}
                      {w.max_value !== null ? ` ≤ ${w.max_value}` : ''}
                    </span>
                  </div>

                  <div className="flex flex-wrap items-center justify-end gap-1.5 border-t border-slate-200/70 pt-2">
                    <button
                      type="button"
                      data-testid={`fde-worker-chat-btn-${w.worker_id}`}
                      onClick={() => focusDebugWorker(w.worker_id, w.actor_id)}
                      className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-indigo-700"
                    >
                      <MessageSquare className="h-3 w-3" />
                      <span>对话调试</span>
                    </button>
                    <button
                      type="button"
                      data-testid={`fde-worker-prompt-btn-${w.worker_id}`}
                      disabled={busy}
                      onClick={() => handleInspectWorkerPrompt(w.worker_id)}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                    >
                      <FileCode2 className="h-3 w-3 text-indigo-600" />
                      <span>查看 Prompt</span>
                    </button>
                    <button
                      type="button"
                      data-testid={`fde-worker-toggle-btn-${w.worker_id}`}
                      disabled={busy}
                      onClick={() => handleToggleWorker(w.worker_id, !isEnabled)}
                      className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-medium ${
                        isEnabled
                          ? 'border-amber-200 bg-amber-50 text-amber-800 hover:bg-amber-100'
                          : 'border-emerald-200 bg-emerald-50 text-emerald-700 hover:bg-emerald-100'
                      }`}
                    >
                      {isEnabled ? (
                        <>
                          <PauseCircle className="h-3 w-3" />
                          <span>下岗暂停</span>
                        </>
                      ) : (
                        <>
                          <PlayCircle className="h-3 w-3" />
                          <span>恢复上岗</span>
                        </>
                      )}
                    </button>
                    <button
                      type="button"
                      data-testid={`fde-worker-delete-btn-${w.worker_id}`}
                      disabled={busy}
                      onClick={() => handleDeleteWorker(w.worker_id)}
                      className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-white px-2 py-1 text-[11px] font-medium text-rose-700 hover:bg-rose-50"
                    >
                      <Trash2 className="h-3 w-3" />
                      <span>移除</span>
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* FDE Engineering Debug Chat Workbench */}
      {workerList.length > 0 && activeDebugWorker && (
        <div
          ref={debugPanelRef}
          data-testid="fde-agent-debug-chat-panel"
          className="space-y-3 rounded-xl border border-sky-200/80 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]"
        >
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
            <div className="flex items-center gap-2.5">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-sky-50 text-sky-700 ring-1 ring-sky-200">
                <MessageSquare className="h-4 w-4" />
              </div>
              <div>
                <h3 className="text-sm font-bold text-slate-900">
                  岗位 Agent 对话调试验证台（绑定真实 Actor 身份与工具集）
                </h3>
                <p className="text-[11px] text-slate-500">
                  直连该岗位 Agent 实时 System Prompt、RoleInbox、ANSI SQL Sightline 与动作护栏（默认仅只读预演，零脏写）
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <select
                aria-label="选择待调试岗位 Agent"
                data-testid="fde-debug-agent-select"
                value={activeDebugWorker.worker_id}
                onChange={(e) => {
                  const chosen = workerList.find((w) => w.worker_id === e.target.value);
                  if (chosen) {
                    focusDebugWorker(chosen.worker_id, chosen.actor_id);
                  }
                }}
                className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-800 focus:border-indigo-500 focus:outline-none"
              >
                {workerList.map((w) => (
                  <option key={w.worker_id} value={w.worker_id}>
                    {w.display_name} ({w.actor_id}) · {w.role_label} [{w.status || (w.enabled === false ? 'PAUSED' : 'ONLINE')}]
                  </option>
                ))}
              </select>

              <button
                type="button"
                data-testid="fde-debug-view-prompt-btn"
                onClick={() => handleInspectWorkerPrompt(activeDebugWorker.worker_id)}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100"
              >
                <FileCode2 className="h-3.5 w-3.5 text-indigo-600" />
                <span>查看编译 Prompt</span>
              </button>

              <button
                type="button"
                data-testid="fde-debug-write-mode-toggle"
                onClick={() => setDebugWriteMode((v) => !v)}
                className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-semibold transition ${
                  debugWriteMode
                    ? 'border-amber-300 bg-amber-50 text-amber-800 hover:bg-amber-100'
                    : 'border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100'
                }`}
              >
                <Wrench className="h-3.5 w-3.5" />
                <span>{debugWriteMode ? '受控真实执行（已开启）' : '仅只读预演（默认）'}</span>
              </button>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 rounded-lg bg-slate-50 px-3 py-2 text-[11px] text-slate-600">
            <span className="font-mono font-semibold text-indigo-700">
              {activeDebugWorker.display_name} ({activeDebugWorker.actor_id})
            </span>
            <span>·</span>
            <span>岗位：{activeDebugWorker.role_label} ({activeDebugWorker.role})</span>
            <span>·</span>
            <span>RLS：{activeDebugWorker.clearance_tags.join(', ') || '公共'}</span>
            <span>·</span>
            <span>
              自治档位：{activeDebugWorker.autonomy_mode}
              {activeDebugWorker.max_value !== null ? ` ≤ ${activeDebugWorker.max_value}` : ''}
            </span>
            {activeDebugWorker.halted && (
              <span className="rounded bg-rose-100 px-1.5 py-0.5 font-semibold text-rose-700">
                当前处于急停熔断
              </span>
            )}
          </div>

          <div className="flex flex-wrap gap-1.5">
            {FDE_DEBUG_QUICK_PROMPTS.map((qp) => (
              <button
                key={qp.id}
                type="button"
                data-testid={`fde-debug-quick-${qp.id}`}
                disabled={debugBusy}
                onClick={() => sendDebugChat(qp.prompt)}
                className="rounded-full border border-indigo-200 bg-indigo-50/70 px-3 py-1 text-[11px] font-medium text-indigo-800 transition hover:bg-indigo-100 disabled:opacity-50"
              >
                {qp.label}
              </button>
            ))}
          </div>

          <div
            data-testid="fde-debug-chat-messages"
            className="max-h-96 space-y-2.5 overflow-y-auto rounded-xl border border-slate-200/80 bg-slate-50/60 p-3.5"
          >
            {debugMessages.length === 0 ? (
              <div className="py-6 text-center text-xs text-slate-400">
                选择上方的工程快捷验证指令或直接向「{activeDebugWorker.display_name}」发问（支持直接输入 `SELECT ...` 实测该 Agent 的 SQL Sightline 与脱敏拦截）
              </div>
            ) : (
              debugMessages.map((m) => {
                const traceOpen = Boolean(expandedTraces[m.id]);
                const traceCount = m.toolTrace?.length || 0;
                return (
                  <div
                    key={m.id}
                    data-testid={`fde-debug-msg-${m.sender}`}
                    className={`rounded-xl px-3.5 py-2.5 text-xs ${
                      m.sender === 'user'
                        ? 'ml-auto max-w-[85%] bg-[#0F172A] text-white'
                        : 'border border-slate-200 bg-white text-slate-800 shadow-[0_1px_2px_rgba(15,23,42,0.03)]'
                    }`}
                  >
                    {m.sender === 'user' ? (
                      <p className="whitespace-pre-wrap">{m.text}</p>
                    ) : (
                      <div className="space-y-2">
                        <LiteMarkdown
                          text={m.text || (m.streaming ? '正在调取 Agent 运行态与安全工具验证…' : '')}
                          cursor={Boolean(m.streaming)}
                        />
                        {traceCount > 0 && (
                          <div className="border-t border-slate-100 pt-2">
                            <button
                              type="button"
                              data-testid={`fde-debug-trace-toggle-${m.id}`}
                              onClick={() =>
                                setExpandedTraces((prev) => ({
                                  ...prev,
                                  [m.id]: !prev[m.id],
                                }))
                              }
                              className="inline-flex items-center gap-1 rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-700 hover:bg-slate-200"
                            >
                              {traceOpen ? (
                                <ChevronDown className="h-3 w-3" />
                              ) : (
                                <ChevronRight className="h-3 w-3" />
                              )}
                              <Terminal className="h-3 w-3 text-indigo-600" />
                              <span>工具调用 Debug Trace ({traceCount})</span>
                            </button>
                            {traceOpen && (
                              <div
                                data-testid={`fde-debug-trace-panel-${m.id}`}
                                className="mt-2 space-y-2 rounded-lg border border-slate-200 bg-slate-950 p-2.5 font-mono text-[10px] text-slate-200"
                              >
                                {m.toolTrace?.map((tr, idx) => (
                                  <div
                                    key={`${tr.tool}-${idx}`}
                                    className="space-y-1 border-b border-slate-800 pb-2 last:border-b-0 last:pb-0"
                                  >
                                    <div className="flex items-center justify-between gap-2">
                                      <span className="font-bold text-indigo-300">
                                        #{idx + 1} {tr.tool}
                                      </span>
                                      <span
                                        className={
                                          tr.ok === false ? 'text-amber-400' : 'text-emerald-400'
                                        }
                                      >
                                        {tr.summary}
                                      </span>
                                    </div>
                                    {tr.args !== undefined && (
                                      <pre className="overflow-x-auto text-slate-400">
                                        args: {JSON.stringify(tr.args, null, 2)}
                                      </pre>
                                    )}
                                    {tr.result !== undefined && (
                                      <pre className="max-h-40 overflow-auto text-emerald-200">
                                        result: {JSON.stringify(tr.result, null, 2)}
                                      </pre>
                                    )}
                                  </div>
                                ))}
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              sendDebugChat(debugInput);
            }}
            className="flex items-center gap-2"
          >
            <input
              type="text"
              data-testid="fde-debug-chat-input"
              value={debugInput}
              onChange={(e) => setDebugInput(e.target.value)}
              placeholder={`向 ${activeDebugWorker.display_name} (${activeDebugWorker.actor_id}) 发起工程验证或输入 SELECT 语句…`}
              className="flex-1 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 focus:border-indigo-500 focus:outline-none"
            />
            <button
              type="submit"
              data-testid="fde-debug-chat-send"
              disabled={debugBusy || !debugInput.trim()}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              <Send className="h-3.5 w-3.5" />
              <span>{debugBusy ? '执行验证中...' : '发送调试'}</span>
            </button>
          </form>
        </div>
      )}

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Left: Role Agent List & MCP Tooling */}
        <div className="space-y-3 lg:col-span-5">
          {(agentsData?.agents || []).map((ag) => (
            <div
              key={ag.role}
              data-testid={`fde-agent-role-${ag.role}`}
              role={actorByRole.has(ag.role) ? 'button' : undefined}
              tabIndex={actorByRole.has(ag.role) ? 0 : undefined}
              onClick={() => {
                const matched = actorByRole.get(ag.role);
                if (matched) setSelectedActorId(matched.actor_id);
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  const matched = actorByRole.get(ag.role);
                  if (matched) {
                    e.preventDefault();
                    setSelectedActorId(matched.actor_id);
                  }
                }
              }}
              className={`rounded-xl border p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] text-xs transition-colors ${
                selectedSample?.role === ag.role
                  ? 'border-indigo-400 bg-indigo-50/30 ring-1 ring-indigo-300/60'
                  : 'border-slate-200/80 bg-white'
              } ${actorByRole.has(ag.role) ? 'cursor-pointer hover:border-indigo-300' : ''}`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-sm font-bold text-slate-900">{ag.display_name}</span>
                  <span className="font-mono text-[11px] text-slate-400">{ag.role}</span>
                  {ag.kind === 'external' && (
                    <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-900 ring-1 ring-amber-200">
                      外部角色
                    </span>
                  )}
                  {ag.accepts_external && (
                    <span className="rounded-full bg-teal-100 px-2 py-0.5 text-[10px] font-semibold text-teal-900 ring-1 ring-teal-200">
                      对外窗口
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-1.5">
                  <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-700">
                    {ag.autonomy_mode}
                  </span>
                  {ag.halted && (
                    <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-semibold text-rose-700">
                      暂停
                    </span>
                  )}
                </div>
              </div>

              <div className="mt-2 flex flex-wrap gap-2 text-[11px] text-slate-600">
                <span>可见表 {ag.visible_table_count}</span>
                <span>·</span>
                <span>可见记录 {ag.visible_record_count}</span>
                <span>·</span>
                <span>授权动作 {ag.allowed_action_count}</span>
                <span>·</span>
                <span className={ag.masked_field_count > 0 ? 'font-semibold text-amber-700' : ''}>
                  脱敏字段 {ag.masked_field_count}
                </span>
              </div>

              <div className="mt-2.5 flex flex-wrap gap-1">
                {ag.mcp_tools.map((t) => (
                  <span
                    key={t.name}
                    title={t.summary}
                    className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-mono text-[10px] ${
                      t.mode === 'governed_write'
                        ? 'bg-violet-50 text-violet-700 ring-1 ring-violet-200'
                        : t.mode === 'counterfactual'
                        ? 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200'
                        : 'bg-slate-100 text-slate-700'
                    }`}
                  >
                    <Wrench className="h-2.5 w-2.5" />
                    {t.name}
                  </span>
                ))}
              </div>
            </div>
          ))}
        </div>

        {/* Right: Real-time ANSI SQL Sightline Sandbox */}
        <div className="lg:col-span-7">
          <div className="sticky top-20 space-y-4 rounded-xl border border-slate-200/80 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
              <div className="flex items-center gap-2">
                <Eye className="h-4 w-4 text-indigo-700" />
                <div>
                  <h3 className="text-sm font-bold text-slate-900">
                    实时 Sightline 透视 · 只读 ANSI SQL 验真台
                  </h3>
                  <p className="text-[11px] text-slate-500">
                    直连内核 SQL 引擎：按目标视角实时过滤 RLS、列脱敏与防侧信道门禁
                  </p>
                </div>
              </div>

              <select
                aria-label="选择模拟视角账号"
                data-testid="fde-sightline-actor-select"
                value={selectedSample?.actor_id || selectedActorId}
                onChange={(e) => setSelectedActorId(e.target.value)}
                className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold text-slate-800"
              >
                {sampleActors.map((a) => (
                  <option key={a.actor_id} value={a.actor_id}>
                    {a.display_name} · {a.role_label} ({a.actor_id})
                  </option>
                ))}
              </select>
            </div>

            {/* Dynamic 1-click SQL Presets */}
            <div className="flex flex-wrap gap-2 text-xs">
              {primaryHint && (
                <button
                  type="button"
                  data-testid="fde-sql-preset-basic"
                  onClick={() => {
                    const q = `SELECT * FROM ${primaryHint.table} LIMIT 5`;
                    setSqlText(q);
                    executeSql(q);
                  }}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-100"
                >
                  <Database className="h-3 w-3 text-blue-600" />
                  查询 {primaryHint.display_label}
                </button>
              )}
              {maskedHint && maskedHint.masked_columns.length > 0 && (
                <>
                  <button
                    type="button"
                    data-testid="fde-sql-preset-masked"
                    onClick={() => {
                      const cols = maskedHint.sample_columns.join(', ');
                      const q = `SELECT ${cols} FROM ${maskedHint.table} LIMIT 5`;
                      setSqlText(q);
                      executeSql(q);
                    }}
                    className="inline-flex items-center gap-1 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1 font-medium text-amber-800 hover:bg-amber-100"
                  >
                    <Cpu className="h-3 w-3" />
                    查看脱敏列投影 ({maskedHint.display_label})
                  </button>
                  <button
                    type="button"
                    data-testid="fde-sql-preset-sidechannel"
                    onClick={() => {
                      const mc = maskedHint.masked_columns[0];
                      const q = `SELECT * FROM ${maskedHint.table} WHERE ${mc} IS NOT NULL LIMIT 5`;
                      setSqlText(q);
                      executeSql(q);
                    }}
                    className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1 font-medium text-rose-700 hover:bg-rose-100"
                  >
                    <ShieldAlert className="h-3 w-3" />
                    侧信道拦截演示 (WHERE {maskedHint.masked_columns[0]})
                  </button>
                </>
              )}
            </div>

            <div className="space-y-2">
              <textarea
                rows={3}
                data-testid="fde-sightline-sql-input"
                value={sqlText}
                onChange={(e) => setSqlText(e.target.value)}
                placeholder="输入只读 SELECT 语句..."
                className="w-full rounded-xl border border-slate-200 bg-slate-900 p-3 font-mono text-xs text-slate-100 focus:border-indigo-500 focus:outline-none"
              />
              <div className="flex items-center justify-between">
                <span className="text-[11px] text-slate-500">
                  当前模拟身份：
                  <span className="font-semibold text-slate-800">
                    {selectedSample?.display_name || meta.actor.display_name}
                  </span>{' '}
                  ({selectedSample?.role || meta.actor.role})
                </span>
                <button
                  type="button"
                  data-testid="fde-sightline-run-btn"
                  disabled={busy || !sqlText.trim()}
                  onClick={() => executeSql()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-[#0F172A] px-4 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
                >
                  <Play className="h-3.5 w-3.5" />
                  <span>{busy ? '执行中...' : '执行只读透视'}</span>
                </button>
              </div>
            </div>

            {sqlResult && (
              <div className="space-y-2">
                {!sqlResult.ok ? (
                  <div
                    data-testid="fde-sightline-blocked"
                    className="rounded-xl border border-rose-300 bg-rose-50 p-4 text-xs text-rose-900"
                  >
                    <div className="flex items-center gap-2 font-bold">
                      <ShieldAlert className="h-4 w-4 text-rose-600" />
                      <span>已安全阻断：{sqlResult.error_code}</span>
                    </div>
                    <p className="mt-1 font-mono text-[11px] opacity-90">{sqlResult.message}</p>
                  </div>
                ) : (
                  <div data-testid="fde-sightline-results" className="space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
                      <span>
                        返回 {sqlResult.row_count} 条可见记录
                        {sqlResult.truncated ? '（已截断）' : ''}
                      </span>
                      {sqlResult.masked_columns.length > 0 && (
                        <span className="rounded bg-amber-50 px-2 py-0.5 font-medium text-amber-800 ring-1 ring-amber-200">
                          已列级脱敏：{sqlResult.masked_columns.join(', ')}
                        </span>
                      )}
                    </div>
                    <div className="max-h-72 overflow-auto rounded-lg border border-slate-200">
                      <table className="min-w-full divide-y divide-slate-200 text-xs">
                        <thead className="bg-slate-50 font-mono text-[11px] text-slate-600">
                          <tr>
                            {sqlResult.columns.map((col) => (
                              <th key={col} className="whitespace-nowrap px-3 py-2 text-left">
                                {col}
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 font-mono text-[11px]">
                          {sqlResult.rows.length === 0 ? (
                            <tr>
                              <td
                                colSpan={Math.max(sqlResult.columns.length, 1)}
                                className="px-4 py-6 text-center font-sans text-slate-400"
                              >
                                该角色权限视角下无匹配行
                              </td>
                            </tr>
                          ) : (
                            sqlResult.rows.map((row, idx) => (
                              <tr key={idx}>
                                {sqlResult.columns.map((col) => {
                                  const raw = row[col];
                                  const isMaskedCol = sqlResult.masked_columns.some(
                                    (mc) => mc === col || mc.endsWith(`.${col}`)
                                  );
                                  const isMasked =
                                    raw === '***' || raw === '***MASKED***' || isMaskedCol;
                                  const displayVal = isMasked
                                    ? raw === '***' || raw === '***MASKED***'
                                      ? String(raw)
                                      : '***MASKED***'
                                    : raw === null || raw === undefined
                                      ? '—'
                                      : String(raw);
                                  return (
                                    <td
                                      key={col}
                                      title={
                                        isMasked
                                          ? `列级脱敏生效 (原始类型掩码值: ${String(raw)})`
                                          : undefined
                                      }
                                      className={`max-w-[200px] truncate whitespace-nowrap px-3 py-1.5 ${
                                        isMasked
                                          ? 'bg-amber-50/80 font-bold text-amber-700'
                                          : 'text-slate-700'
                                      }`}
                                    >
                                      {displayVal}
                                    </td>
                                  );
                                })}
                              </tr>
                            ))
                          )}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Provision Role Agent Modal */}
      {provisionOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-[1px]">
          <div
            data-testid="fde-provision-modal"
            className="flex max-h-[92vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl"
          >
            <div className="flex items-center justify-between border-b border-slate-200 bg-indigo-50/50 px-5 py-3.5">
              <div className="flex items-center gap-2.5">
                <Bot className="h-5 w-5 text-indigo-700" />
                <div>
                  <h3 className="text-sm font-bold text-slate-900">
                    招募并上岗岗位 Agent（确定性编译 System Prompt）
                  </h3>
                  <p className="text-[11px] text-slate-500">
                    默认以 SHADOW 安全实习档位上岗，所有规则边界与脱敏约束直接由当前 M1 模型自动编译
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setProvisionOpen(false)}
                className="rounded-lg border border-slate-200 bg-white p-1.5 text-slate-500 hover:bg-slate-50"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <form
              onSubmit={handleProvisionSubmit}
              className="flex-1 space-y-4 overflow-y-auto px-5 py-4 text-xs"
            >
              {(agentsData?.agents || []).some((ag) => ag.kind === 'external') && (
                <div
                  data-testid="fde-provision-external-note"
                  className="rounded-lg border border-amber-200 bg-amber-50/60 px-3 py-2 text-[11px] text-amber-900"
                >
                  系统边界外部角色（external）已自动隐藏：外部角色属于系统外协作方，严禁招募为企业内部常驻岗位 Agent（EXTERNAL_ROLE_AGENT_FORBIDDEN），仅可在 Builder 仿真测试台中作为受控外部激励源使用。
                </div>
              )}

              <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                <label className="space-y-1">
                  <span className="font-semibold text-slate-700">目标业务岗位 (Role)</span>
                  <select
                    data-testid="fde-provision-role-select"
                    value={provRole}
                    onChange={(e) => setProvRole(e.target.value)}
                    className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs font-medium text-slate-900"
                  >
                    {(agentsData?.agents || [])
                      .filter((ag) => ag.kind !== 'external')
                      .map((ag) => (
                        <option key={ag.role} value={ag.role}>
                          {ag.display_name} ({ag.role})
                        </option>
                      ))}
                  </select>
                </label>

                <label className="space-y-1">
                  <span className="font-semibold text-slate-700">Agent Actor ID</span>
                  <input
                    type="text"
                    required
                    data-testid="fde-provision-actor-id-input"
                    value={provActorId}
                    onChange={(e) => {
                      setActorIdDirty(true);
                      setProvActorId(e.target.value);
                    }}
                    placeholder="如 agent-nav-01"
                    className="w-full rounded-lg border border-slate-200 px-2.5 py-2 font-mono text-xs text-slate-900"
                  />
                </label>

                <label className="space-y-1">
                  <span className="font-semibold text-slate-700">中文显示名称</span>
                  <input
                    type="text"
                    data-testid="fde-provision-name-input"
                    value={provName}
                    onChange={(e) => setProvName(e.target.value)}
                    placeholder="留空则按岗位自动命名"
                    className="w-full rounded-lg border border-slate-200 px-2.5 py-2 text-xs text-slate-900"
                  />
                </label>
              </div>

              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                <div className="space-y-1">
                  <span className="font-semibold text-slate-700">行级安全权限域（RLS Clearance Tags）</span>
                  <input
                    type="text"
                    data-testid="fde-provision-tags-input"
                    value={provTagsText}
                    onChange={(e) => setProvTagsText(e.target.value)}
                    placeholder="如 * 或 sector:alpha, org:hq"
                    className="w-full rounded-lg border border-slate-200 px-2.5 py-2 font-mono text-xs text-slate-900"
                  />
                  <div className="flex flex-wrap gap-1 pt-1">
                    {suggestedScopeTags.map((tag) => (
                      <button
                        key={tag}
                        type="button"
                        onClick={() => setProvTagsText(tag)}
                        className={`rounded-full border px-2 py-0.5 font-mono text-[10px] ${
                          provTagsText.trim() === tag
                            ? 'border-indigo-300 bg-indigo-50 text-indigo-700'
                            : 'border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100'
                        }`}
                      >
                        {tag}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-2">
                  <label className="space-y-1">
                    <span className="font-semibold text-slate-700">初始安全自治档位</span>
                    <select
                      data-testid="fde-provision-mode-select"
                      value={provMode}
                      onChange={(e) => setProvMode(e.target.value as AutonomyModeName)}
                      className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs font-medium text-slate-900"
                    >
                      <option value="SHADOW">SHADOW（实习观望 · 默认安全）</option>
                      <option value="COPILOT_ESCALATE">COPILOT_ESCALATE（人工复核）</option>
                      <option value="AUTO_UNDER_CEILING">AUTO_UNDER_CEILING（限额自动）</option>
                    </select>
                  </label>

                  <label className="space-y-1">
                    <span className="font-semibold text-slate-700">自动执行上限（可选）</span>
                    <input
                      type="number"
                      data-testid="fde-provision-max-value-input"
                      disabled={provMode !== 'AUTO_UNDER_CEILING'}
                      value={provMaxValue}
                      onChange={(e) => setProvMaxValue(e.target.value)}
                      className="w-full rounded-lg border border-slate-200 px-2.5 py-2 font-mono text-xs text-slate-900 disabled:bg-slate-100 disabled:text-slate-400"
                    />
                  </label>
                </div>
              </div>

              {orgUnits.length > 0 && (
                <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2">
                  <label className="inline-flex cursor-pointer items-center gap-2 font-medium text-slate-700">
                    <input
                      type="checkbox"
                      data-testid="fde-provision-sync-org-checkbox"
                      checked={provSyncOrg}
                      onChange={(e) => setProvSyncOrg(e.target.checked)}
                      className="rounded border-slate-300 text-indigo-600"
                    />
                    <span>同步记入组织目录 (OrgDirectory)</span>
                  </label>
                  {provSyncOrg && (
                    <select
                      value={provUnitId}
                      onChange={(e) => setProvUnitId(e.target.value)}
                      className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-800"
                    >
                      {orgUnits.map((u) => (
                        <option key={u.unit_id} value={u.unit_id}>
                          {u.name} ({u.unit_id})
                        </option>
                      ))}
                    </select>
                  )}
                </div>
              )}

              <label className="block space-y-1">
                <span className="font-semibold text-slate-700">FDE 补充作业要求（可选，直接编译写入 System Prompt）</span>
                <textarea
                  rows={2}
                  data-testid="fde-provision-instructions-input"
                  value={provCustomInstr}
                  onChange={(e) => setProvCustomInstr(e.target.value)}
                  placeholder="例如：优先处理高优异常工单，遇前置条件不足或超限情况立即跨岗协同或升级人工复核。"
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-900"
                />
              </label>

              <div className="space-y-1.5 rounded-xl border border-slate-200 bg-slate-950 p-3 text-slate-100">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-[11px] font-semibold text-indigo-300">
                    自动编译 System Prompt 预览 {previewBusy ? '（重编中…）' : ''}
                  </span>
                  <button
                    type="button"
                    data-testid="fde-provision-copy-prompt-btn"
                    onClick={() => copyPromptText(previewPrompt)}
                    className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2 py-0.5 text-[10px] text-slate-200 hover:bg-slate-700"
                  >
                    {copiedPrompt ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
                    <span>{copiedPrompt ? '已复制' : '复制 Prompt'}</span>
                  </button>
                </div>
                <pre
                  data-testid="fde-provision-prompt-preview"
                  className="max-h-52 overflow-auto whitespace-pre-wrap font-mono text-[11px] leading-relaxed text-slate-200"
                >
                  {previewPrompt || '正在编译岗位系统说明书…'}
                </pre>
              </div>

              {provisionErr && (
                <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
                  {provisionErr}
                </div>
              )}

              <div className="flex items-center justify-end gap-2 border-t border-slate-200 pt-3">
                <button
                  type="button"
                  onClick={() => setProvisionOpen(false)}
                  className="rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  取消
                </button>
                <button
                  type="submit"
                  data-testid="fde-provision-submit-btn"
                  disabled={provisionBusy || !provRole || !provActorId.trim()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  <Bot className="h-3.5 w-3.5" />
                  <span>{provisionBusy ? '正在上岗…' : '确认生成并上岗'}</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Inspect Live Recompiled Worker Prompt Modal */}
      {inspectPrompt && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-[1px]">
          <div
            data-testid="fde-prompt-modal"
            className="flex max-h-[88vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl"
          >
            <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-5 py-3.5">
              <div>
                <h3 className="text-sm font-bold text-slate-900">
                  实时编译 System Prompt · {inspectPrompt.display_name}
                </h3>
                <p className="font-mono text-[11px] text-slate-500">
                  {inspectPrompt.actor_id} ({inspectPrompt.role}) · {inspectPrompt.autonomy_mode}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => copyPromptText(inspectPrompt.system_prompt)}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  {copiedPrompt ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Copy className="h-3.5 w-3.5" />}
                  <span>{copiedPrompt ? '已复制' : '复制'}</span>
                </button>
                <button
                  type="button"
                  data-testid="fde-prompt-modal-close"
                  onClick={() => setInspectPrompt(null)}
                  className="rounded-lg border border-slate-200 bg-white p-1.5 text-slate-500 hover:bg-slate-50"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>
            <pre
              data-testid="fde-prompt-modal-body"
              className="flex-1 overflow-auto whitespace-pre-wrap bg-slate-950 p-4 font-mono text-[11px] leading-relaxed text-slate-100"
            >
              {inspectPrompt.system_prompt}
            </pre>
          </div>
        </div>
      )}
    </div>
  );
};
