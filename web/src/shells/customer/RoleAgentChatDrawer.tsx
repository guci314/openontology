import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Bot,
  ChevronDown,
  ChevronRight,
  ClipboardList,
  MessageSquare,
  Send,
  X,
} from 'lucide-react';
import type {
  AppWorkerActivityBasis,
  ConsoleMeta,
  MemberDirectoryEntry,
} from '../../api/client';
import { consoleApi } from '../../api/client';
import { LiteMarkdown } from '../../shell/components/LiteMarkdown';

export interface RoleAgentChatDrawerProps {
  open: boolean;
  meta: ConsoleMeta;
  initialActorId?: string;
  focusItemId?: string;
  autoAsk?: boolean;
  triggerSeq?: number;
  onClose: () => void;
}

interface DrawerMessage {
  id: string;
  sender: 'user' | 'assistant';
  text: string;
  streaming?: boolean;
  basis?: AppWorkerActivityBasis[];
}

const APP_QUICK_QUESTIONS: Array<{ id: string; label: string; prompt: string }> = [
  {
    id: 'what',
    label: '你刚才干了什么？为什么要这样处理？',
    prompt: '你刚才干了什么？为什么要这样处理？',
  },
  {
    id: 'why-escalate',
    label: '为什么这张单子要派子单或转交人工审批？',
    prompt: '为什么这张单子要派前置协作单或转交人工审批？',
  },
  {
    id: 'inbox',
    label: '你收件箱里现在还有哪些待办事项？',
    prompt: '你收件箱里现在还有哪些待办事项？',
  },
];

export const RoleAgentChatDrawer: React.FC<RoleAgentChatDrawerProps> = ({
  open,
  meta,
  initialActorId,
  focusItemId = '',
  autoAsk = false,
  triggerSeq = 0,
  onClose,
}) => {
  const agentMembers = useMemo(() => {
    const entries = Object.values(meta.actor_directory || {}).filter(
      (m): m is MemberDirectoryEntry => m.actor_kind === 'agent'
    );
    if (entries.length > 0) return entries;
    return (meta.demo_actors || [])
      .filter((d) => d.actor_kind === 'agent' || d.actor_id.startsWith('agent-'))
      .map((d) => ({
        actor_id: d.actor_id,
        display_name: d.display_name,
        actor_kind: 'agent' as const,
        role: d.role,
        role_label: d.title || d.role,
        title: d.title,
        worker_id: null,
        enabled: true,
        status: 'ONLINE',
      }));
  }, [meta.actor_directory, meta.demo_actors]);

  const [selectedAgentId, setSelectedAgentId] = useState<string>('');
  const [messagesByKey, setMessagesByKey] = useState<Record<string, DrawerMessage[]>>({});
  const [input, setInput] = useState<string>('');
  const [busy, setBusy] = useState<boolean>(false);
  const [expandedBasis, setExpandedBasis] = useState<Record<string, boolean>>({});
  const lastAutoTriggerRef = useRef<number>(0);
  const abortControllerRef = useRef<AbortController | null>(null);
  const activeCallerIdRef = useRef<string>(meta.actor.actor_id);

  useEffect(() => {
    if (activeCallerIdRef.current !== meta.actor.actor_id) {
      activeCallerIdRef.current = meta.actor.actor_id;
      abortControllerRef.current?.abort();
      abortControllerRef.current = null;
      setMessagesByKey({});
      setExpandedBasis({});
      setInput('');
      setBusy(false);
    }
  }, [meta.actor.actor_id]);

  useEffect(() => {
    return () => {
      abortControllerRef.current?.abort();
      abortControllerRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (!open) return;
    if (initialActorId && agentMembers.some((m) => m.actor_id === initialActorId || m.worker_id === initialActorId)) {
      const matched = agentMembers.find(
        (m) => m.actor_id === initialActorId || m.worker_id === initialActorId
      );
      if (matched) {
        setSelectedAgentId(matched.actor_id);
        return;
      }
    }
    if (!selectedAgentId && agentMembers.length > 0) {
      setSelectedAgentId(agentMembers[0].actor_id);
    }
  }, [open, initialActorId, agentMembers, selectedAgentId]);

  const activeAgent = useMemo(
    () => agentMembers.find((m) => m.actor_id === selectedAgentId) || agentMembers[0] || null,
    [agentMembers, selectedAgentId]
  );

  const callerId = meta.actor.actor_id;
  const threadKey = activeAgent ? `${callerId}:${activeAgent.actor_id}::${focusItemId || 'general'}` : '';
  const messages = threadKey ? messagesByKey[threadKey] || [] : [];

  const patchMsg = (
    key: string,
    msgId: string,
    updater: (cur: DrawerMessage) => DrawerMessage
  ) => {
    setMessagesByKey((prev) => ({
      ...prev,
      [key]: (prev[key] || []).map((m) => (m.id === msgId ? updater(m) : m)),
    }));
  };

  const sendQuestion = async (
    textToSend: string,
    targetAgentId?: string,
    targetFocusId?: string
  ) => {
    const aid = targetAgentId || activeAgent?.actor_id;
    const fid = targetFocusId !== undefined ? targetFocusId : focusItemId;
    const trimmed = textToSend.trim();
    if (!aid || !trimmed || busy) return;
    const reqCallerId = meta.actor.actor_id;
    const k = `${reqCallerId}:${aid}::${fid || 'general'}`;
    const prevMsgs = messagesByKey[k] || [];
    const historyTurns = prevMsgs
      .filter((m) => m.text.trim().length > 0)
      .slice(-8)
      .map((m) => ({ role: m.sender, content: m.text }));
    const now = Date.now();
    const userMsg: DrawerMessage = {
      id: `apcu-${now}`,
      sender: 'user',
      text: trimmed,
    };
    const replyId = `apca-${now}`;
    const placeholderMsg: DrawerMessage = {
      id: replyId,
      sender: 'assistant',
      text: '',
      streaming: true,
      basis: [],
    };
    const controller = new AbortController();
    abortControllerRef.current = controller;
    setMessagesByKey((prev) => ({
      ...prev,
      [k]: [...(prev[k] || []), userMsg, placeholderMsg],
    }));
    setInput('');
    setBusy(true);

    const isStale = () =>
      controller.signal.aborted || activeCallerIdRef.current !== reqCallerId;

    try {
      let receivedDone = false;
      await consoleApi.streamAppWorkerChat(
        aid,
        trimmed,
        {
          history: historyTurns,
          focus_item_id: fid || '',
          signal: controller.signal,
        },
        {
          onDelta: (chunk) => {
            if (isStale()) return;
            patchMsg(k, replyId, (cur) => ({
              ...cur,
              text: `${cur.text}${chunk}`,
            }));
          },
          onDone: (res) => {
            if (isStale()) return;
            receivedDone = true;
            patchMsg(k, replyId, (cur) => ({
              ...cur,
              text: res.reply || cur.text,
              streaming: false,
              basis: res.activity_basis || [],
            }));
          },
          onError: (errMsg) => {
            if (isStale()) return;
            receivedDone = true;
            patchMsg(k, replyId, (cur) => ({
              ...cur,
              text: cur.text || errMsg,
              streaming: false,
            }));
          },
        }
      );
      if (!receivedDone && !isStale()) {
        patchMsg(k, replyId, (cur) => ({
          ...cur,
          streaming: false,
        }));
      }
    } catch (err) {
      if (isStale()) return;
      patchMsg(k, replyId, (cur) => ({
        ...cur,
        text: err instanceof Error ? err.message : '数字员工答复暂不可用，请稍后重试',
        streaming: false,
      }));
    } finally {
      if (abortControllerRef.current === controller) {
        abortControllerRef.current = null;
      }
      if (!isStale()) {
        setBusy(false);
      }
    }
  };

  useEffect(() => {
    if (!open || !autoAsk || !triggerSeq || triggerSeq === lastAutoTriggerRef.current) return;
    const aid = initialActorId || activeAgent?.actor_id;
    if (!aid) return;
    lastAutoTriggerRef.current = triggerSeq;
    sendQuestion('你刚才干了什么？为什么要这样处理？', aid, focusItemId);
  }, [open, autoAsk, triggerSeq, initialActorId, focusItemId, activeAgent?.actor_id]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-slate-900/35 backdrop-blur-[1px]"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        data-testid="role-agent-chat-drawer"
        className="flex h-full w-full max-w-lg flex-col bg-white shadow-2xl"
      >
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-50 text-indigo-700 ring-1 ring-indigo-200">
              <MessageSquare className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-sm font-bold text-slate-900">与岗位数字员工对话</h2>
              <p className="text-[11px] text-slate-500">
                可追问具体业务动因、跨岗协作与审批转交依据（严格遵循您的当前可见权限）
              </p>
            </div>
          </div>
          <button
            type="button"
            data-testid="close-role-agent-chat-drawer"
            onClick={onClose}
            className="rounded-lg border border-slate-200 p-1.5 text-slate-500 hover:bg-slate-50"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="space-y-2 border-b border-slate-100 bg-slate-50/70 px-5 py-3">
          <div className="flex items-center gap-2">
            <Bot className="h-4 w-4 shrink-0 text-indigo-600" />
            <select
              aria-label="选择在岗数字员工"
              data-testid="app-agent-chat-select"
              disabled={busy}
              value={activeAgent?.actor_id || ''}
              onChange={(e) => setSelectedAgentId(e.target.value)}
              className="flex-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-800 focus:border-indigo-500 focus:outline-none disabled:bg-slate-100 disabled:text-slate-500"
            >
              {agentMembers.length === 0 ? (
                <option value="">当前未配置在岗数字员工</option>
              ) : (
                agentMembers.map((ag) => (
                  <option key={ag.actor_id} value={ag.actor_id}>
                    {ag.display_name} · {ag.role_label}
                  </option>
                ))
              )}
            </select>
          </div>

          {focusItemId && (
            <div
              data-testid="role-agent-chat-focus-item"
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-50 px-2.5 py-1 text-[11px] font-semibold text-indigo-800 ring-1 ring-indigo-200"
            >
              <ClipboardList className="h-3.5 w-3.5" />
              <span>围绕事项：{focusItemId}</span>
            </div>
          )}

          <div className="flex flex-wrap gap-1.5 pt-1">
            {APP_QUICK_QUESTIONS.map((q) => (
              <button
                key={q.id}
                type="button"
                data-testid={`app-agent-prompt-${q.id}`}
                disabled={busy || !activeAgent}
                onClick={() => sendQuestion(q.prompt)}
                className="rounded-full border border-indigo-200 bg-white px-2.5 py-1 text-[11px] font-medium text-indigo-700 transition hover:bg-indigo-50 disabled:opacity-50"
              >
                {q.label}
              </button>
            ))}
          </div>
        </div>

        <div
          data-testid="role-agent-chat-messages"
          className="flex-1 space-y-3 overflow-y-auto px-5 py-4"
        >
          {!activeAgent ? (
            <div className="py-12 text-center text-xs text-slate-400">
              当前业务运行环境未启用岗位数字员工。
            </div>
          ) : messages.length === 0 ? (
            <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 text-xs text-slate-600">
              <p className="font-semibold text-slate-800">
                您好，我是「{activeAgent.display_name}」（{activeAgent.role_label}）。
              </p>
              <p className="mt-1 leading-relaxed text-slate-500">
                您可以点击上方快捷追问，或直接输入问题了解我刚才经手单据的处理动因与当前待办进度。
              </p>
            </div>
          ) : (
            messages.map((m) => {
              const basisCount = m.basis?.length || 0;
              const basisOpen = Boolean(expandedBasis[m.id]);
              return (
                <div
                  key={m.id}
                  data-testid={`role-agent-chat-msg-${m.sender}`}
                  className={`rounded-xl px-3.5 py-2.5 text-xs ${
                    m.sender === 'user'
                      ? 'ml-auto max-w-[85%] bg-[#0F172A] text-white'
                      : 'border border-slate-200 bg-slate-50/70 text-slate-800'
                  }`}
                >
                  {m.sender === 'user' ? (
                    <p className="whitespace-pre-wrap">{m.text}</p>
                  ) : (
                    <div className="space-y-2">
                      <LiteMarkdown
                        text={m.text || (m.streaming ? '正在整理我的经办记录与处理原因…' : '')}
                        cursor={Boolean(m.streaming)}
                      />
                      {basisCount > 0 && (
                        <div className="border-t border-slate-200/80 pt-2">
                          <button
                            type="button"
                            data-testid="role-agent-chat-basis-toggle"
                            onClick={() =>
                              setExpandedBasis((prev) => ({
                                ...prev,
                                [m.id]: !prev[m.id],
                              }))
                            }
                            className="inline-flex items-center gap-1 text-[11px] font-semibold text-indigo-700 hover:text-indigo-900"
                          >
                            {basisOpen ? (
                              <ChevronDown className="h-3 w-3" />
                            ) : (
                              <ChevronRight className="h-3 w-3" />
                            )}
                            <span>行动记录依据 ({basisCount})</span>
                          </button>
                          {basisOpen && (
                            <div
                              data-testid="role-agent-chat-basis-list"
                              className="mt-1.5 space-y-1 rounded-lg border border-slate-200 bg-white p-2 text-[11px] text-slate-600"
                            >
                              {m.basis?.map((b, idx) => (
                                <div key={`${b.item_id}-${idx}`}>
                                  <span className="font-mono font-semibold text-slate-800">
                                    {b.item_id || '-'}
                                  </span>
                                  ：{b.summary}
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

        {busy && activeAgent && (
          <div
            data-testid="role-agent-chat-streaming-hint"
            className="flex items-center gap-2 border-t border-indigo-100 bg-indigo-50/80 px-5 py-1.5 text-[11px] font-medium text-indigo-700"
          >
            <span className="h-2 w-2 shrink-0 animate-pulse rounded-full bg-indigo-600" />
            <span>「{activeAgent.display_name}」正在生成答复，请等待流式输出完成后再继续提问…</span>
          </div>
        )}

        <form
          onSubmit={(e) => {
            e.preventDefault();
            sendQuestion(input);
          }}
          className="flex items-center gap-2 border-t border-slate-200 px-5 py-3"
        >
          <input
            type="text"
            data-testid="role-agent-chat-input"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={
              !activeAgent
                ? '请选择在岗数字员工'
                : busy
                  ? `「${activeAgent.display_name}」正在流式答复中，请稍候…`
                  : `询问「${activeAgent.display_name}」刚才的处理理由…`
            }
            disabled={busy || !activeAgent}
            className="flex-1 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 focus:border-indigo-500 focus:outline-none disabled:cursor-not-allowed disabled:bg-slate-100 disabled:text-slate-400"
          />
          <button
            type="submit"
            data-testid="role-agent-chat-send"
            disabled={busy || !activeAgent || !input.trim()}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Send className="h-3.5 w-3.5" />
            <span>{busy ? '答复中...' : '提问'}</span>
          </button>
        </form>
      </div>
    </div>
  );
};
