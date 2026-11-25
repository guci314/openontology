import React, { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  Bot,
  Check,
  CheckCircle2,
  Copy,
  Cpu,
  Send,
  Sparkles,
  X,
} from 'lucide-react';
import type {
  AssistantToolTraceItem,
  ConsoleMeta,
  FdeAssistantAppliedAction,
} from '../../api/client';
import { consoleApi } from '../../api/client';
import { LiteMarkdown } from '../../shell/components/LiteMarkdown';

interface FdeChatMessage {
  id: string;
  sender: 'user' | 'assistant';
  text: string;
  streaming?: boolean;
  toolTrace?: AssistantToolTraceItem[];
  appliedActions?: FdeAssistantAppliedAction[];
}

export interface FdeAssistantDrawerProps {
  open: boolean;
  meta: ConsoleMeta;
  onClose: () => void;
  onMutated?: () => void;
}

const FDE_QUICK_PROMPTS = [
  '为当前核心岗位招募一个安全实习态（SHADOW）岗位 Agent，并编译查看其 System Prompt',
  '检视当前组织架构、在岗岗位 Agent 与外部软件路由归属拓扑',
  '为新接入的外部财务/仓储系统生成标准 M2 驱动骨架与五关验证交接清单',
];

const ACTION_KIND_LABEL: Record<string, string> = {
  org_mount: '组织挂人同步',
  agent_provision: '岗位 Agent 上岗',
  agent_toggle: 'Agent 状态切换',
  agent_remove: 'Agent 吊销下线',
  software_status: '外部驱动状态',
  driver_scaffold: '外部驱动骨架',
};

export const FdeAssistantDrawer: React.FC<FdeAssistantDrawerProps> = ({
  open,
  meta,
  onClose,
  onMutated,
}) => {
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [messages, setMessages] = useState<FdeChatMessage[]>([
    {
      id: 'welcome-fde',
      sender: 'assistant',
      text: '您好！我是 AI-FDE 实施装配助手。您可以用自然语言让我：\n- **挂人 / 组织**：新增部门、挂载/停用组织成员；\n- **挂岗位 Agent**：招募指定岗位数字员工并确定性编译 System Prompt（默认 `SHADOW` 安全实习），并立即跑 SQL 验真权限边界；\n- **挂外部软件**：热切已挂载驱动状态，或为新外部系统生成 AST 校验过的标准驱动骨架。',
    },
  ]);
  const streamEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  useEffect(() => {
    if (!open) return;
    streamEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [open, messages, busy]);

  if (!open) return null;

  const isLlmMode = meta.assistant_mode === 'llm_sandbox';
  const modeBadgeLabel = isLlmMode
    ? `AI-FDE 助手 · ${meta.assistant_model || 'deepseek-flash'}`
    : '离线拓扑巡检';

  const patchAssistantMsg = (
    targetId: string,
    updater: (cur: FdeChatMessage) => FdeChatMessage
  ) => {
    setMessages((prev) => prev.map((m) => (m.id === targetId ? updater(m) : m)));
  };

  const copyCode = async (key: string, code: string) => {
    try {
      await navigator.clipboard.writeText(code);
      setCopiedKey(key);
      setTimeout(() => setCopiedKey((cur) => (cur === key ? null : cur)), 1500);
    } catch {
      // ignore clipboard errors in headless mode
    }
  };

  const sendPrompt = async (textToSend: string) => {
    const trimmed = textToSend.trim();
    if (!trimmed || busy) return;
    const historyTurns = messages
      .filter((m) => m.id !== 'welcome-fde' && m.text.trim().length > 0)
      .slice(-8)
      .map((m) => ({ role: m.sender, content: m.text }));
    const now = Date.now();
    const userMsg: FdeChatMessage = {
      id: `fdeu-${now}`,
      sender: 'user',
      text: trimmed,
    };
    const assistantMsgId = `fdea-${now}`;
    const placeholderMsg: FdeChatMessage = {
      id: assistantMsgId,
      sender: 'assistant',
      text: '',
      streaming: true,
      toolTrace: [],
      appliedActions: [],
    };
    setMessages((prev) => [...prev, userMsg, placeholderMsg]);
    setInput('');
    setBusy(true);

    try {
      let receivedDone = false;
      await consoleApi.streamFdeAssistantChat(
        trimmed,
        { history: historyTurns },
        {
          onTool: (trace) => {
            patchAssistantMsg(assistantMsgId, (cur) => ({
              ...cur,
              toolTrace: [...(cur.toolTrace || []), trace],
            }));
          },
          onDelta: (chunk) => {
            patchAssistantMsg(assistantMsgId, (cur) => ({
              ...cur,
              text: `${cur.text}${chunk}`,
            }));
          },
          onDone: (res) => {
            receivedDone = true;
            patchAssistantMsg(assistantMsgId, (cur) => ({
              ...cur,
              text: res.reply || cur.text,
              streaming: false,
              toolTrace: res.tool_trace?.length ? res.tool_trace : cur.toolTrace,
              appliedActions: res.applied_actions || [],
            }));
            if (res.fde_mutated) {
              onMutated?.();
            }
          },
          onError: (errMsg) => {
            receivedDone = true;
            patchAssistantMsg(assistantMsgId, (cur) => ({
              ...cur,
              text: cur.text || errMsg,
              streaming: false,
            }));
          },
        }
      );
      if (!receivedDone) {
        patchAssistantMsg(assistantMsgId, (cur) => ({
          ...cur,
          streaming: false,
        }));
      }
    } catch (err) {
      patchAssistantMsg(assistantMsgId, (cur) => ({
        ...cur,
        text: err instanceof Error ? err.message : 'AI-FDE 装配助手服务暂不可用',
        streaming: false,
      }));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/30 backdrop-blur-[1px]">
      <div
        className="flex h-full w-full max-w-lg flex-col bg-white shadow-2xl"
        data-testid="fde-assistant-drawer"
      >
        <div className="flex items-center justify-between border-b border-slate-200 bg-sky-50/60 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-sky-100 text-sky-700 ring-1 ring-sky-200">
              <Bot className="h-5 w-5" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-sm font-semibold text-slate-900">AI-FDE 实施装配助手</h3>
                <span
                  data-testid="fde-assistant-mode-badge"
                  className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                    isLlmMode
                      ? 'bg-sky-100 text-sky-800 ring-1 ring-sky-200'
                      : 'bg-slate-100 text-slate-600 ring-1 ring-slate-200'
                  }`}
                >
                  {modeBadgeLabel}
                </span>
              </div>
              <p className="mt-0.5 text-[11px] text-slate-500">
                自然语言挂人 · 挂岗位 Agent · 挂外部软件驱动
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            data-testid="close-fde-assistant-drawer"
            className="rounded-lg border border-slate-200 bg-white p-1.5 text-slate-500 hover:bg-slate-50"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="border-b border-slate-100 bg-slate-50/70 px-5 py-3">
          <div className="mb-1.5 flex items-center gap-1 text-[11px] font-medium text-slate-500">
            <Cpu className="h-3 w-3 text-sky-600" />
            <span>常用实施装配指令</span>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {FDE_QUICK_PROMPTS.map((q, idx) => (
              <button
                key={q}
                type="button"
                data-testid={`fde-assistant-quick-prompt-${idx}`}
                onClick={() => sendPrompt(q)}
                className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-left text-[11px] text-slate-700 transition hover:border-sky-300 hover:text-sky-700"
              >
                {q}
              </button>
            ))}
          </div>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4">
          {messages.map((m) => (
            <div
              key={m.id}
              className={`flex flex-col ${m.sender === 'user' ? 'items-end' : 'items-start'}`}
            >
              <div
                className={`max-w-[94%] rounded-2xl px-4 py-2.5 text-xs leading-relaxed ${
                  m.sender === 'user'
                    ? 'bg-[#0F172A] text-white'
                    : 'border border-slate-200 bg-slate-50 text-slate-800'
                }`}
              >
                {m.sender === 'assistant' ? (
                  <div className="space-y-2">
                    <LiteMarkdown text={m.text || (m.streaming ? '正在调取 FDE 装配工具…' : '')} />
                    {m.streaming && (
                      <span
                        aria-hidden="true"
                        className="inline-block h-3.5 w-1.5 animate-pulse rounded-sm bg-sky-500 align-middle"
                      />
                    )}
                  </div>
                ) : (
                  <div className="whitespace-pre-wrap">{m.text}</div>
                )}
              </div>

              {m.toolTrace && m.toolTrace.length > 0 && (
                <div className="mt-1.5 flex max-w-[94%] flex-wrap gap-1.5">
                  {m.toolTrace.map((t, idx) => (
                    <span
                      key={`${m.id}-tool-${idx}`}
                      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] ${
                        t.ok
                          ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                          : 'border-rose-200 bg-rose-50 text-rose-700'
                      }`}
                    >
                      {t.ok ? (
                        <CheckCircle2 className="h-3 w-3 shrink-0" />
                      ) : (
                        <AlertCircle className="h-3 w-3 shrink-0" />
                      )}
                      <span>{t.summary}</span>
                    </span>
                  ))}
                </div>
              )}

              {m.appliedActions && m.appliedActions.length > 0 && (
                <div
                  data-testid="fde-assistant-receipts"
                  className="mt-2 w-full max-w-[94%] space-y-2 rounded-xl border border-sky-200 bg-sky-50/70 p-3 text-xs text-sky-950"
                >
                  <div className="flex items-center gap-1.5 font-semibold text-sky-800">
                    <Sparkles className="h-3.5 w-3.5" />
                    <span>FDE 装配生效回执（已实时更新视图）</span>
                  </div>
                  <div className="space-y-2">
                    {m.appliedActions.map((act, idx) => {
                      const codeKey = `${m.id}-code-${idx}`;
                      return (
                        <div
                          key={codeKey}
                          className="rounded-lg border border-sky-200/80 bg-white px-2.5 py-2 text-[11px]"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-semibold text-slate-900">{act.summary}</span>
                            <span className="shrink-0 rounded bg-sky-100 px-1.5 py-0.5 text-[10px] font-medium text-sky-800">
                              {ACTION_KIND_LABEL[act.kind] || act.kind}
                            </span>
                          </div>
                          {act.code && (
                            <div className="mt-2 space-y-1.5">
                              <div className="flex items-center justify-between text-[10px] text-slate-500">
                                <span className="font-mono">{act.filename}</span>
                                <button
                                  type="button"
                                  onClick={() => copyCode(codeKey, act.code || '')}
                                  className="inline-flex items-center gap-1 rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[10px] text-slate-700 hover:bg-slate-100"
                                >
                                  {copiedKey === codeKey ? (
                                    <Check className="h-3 w-3 text-emerald-600" />
                                  ) : (
                                    <Copy className="h-3 w-3" />
                                  )}
                                  <span>{copiedKey === codeKey ? '已复制' : '复制骨架'}</span>
                                </button>
                              </div>
                              <pre className="max-h-40 overflow-auto rounded-lg bg-slate-900 p-2 font-mono text-[10px] text-slate-100">
                                {act.code}
                              </pre>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>
          ))}
          <div ref={streamEndRef} />
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            sendPrompt(input);
          }}
          className="border-t border-slate-200 bg-white px-4 py-3"
        >
          <div className="flex items-center gap-2">
            <input
              type="text"
              data-testid="fde-assistant-input"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="如：帮我挂一个领航实习 Agent，或给 ERP 系统生成驱动骨架…"
              className="flex-1 rounded-xl border border-slate-200 px-3 py-2 text-xs text-slate-800 placeholder:text-slate-400 focus:border-sky-400 focus:outline-none"
            />
            <button
              type="submit"
              data-testid="fde-assistant-send-btn"
              disabled={busy || !input.trim()}
              className="inline-flex items-center gap-1 rounded-xl bg-sky-700 px-3.5 py-2 text-xs font-medium text-white hover:bg-sky-800 disabled:opacity-50"
            >
              <Send className="h-3.5 w-3.5" />
              <span>发送</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
