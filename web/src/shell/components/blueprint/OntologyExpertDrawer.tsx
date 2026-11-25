import React, { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Cpu,
  RotateCcw,
  Send,
  ShieldAlert,
  Sparkles,
  X,
} from 'lucide-react';
import type {
  AssistantToolTraceItem,
  BlueprintStaticCheckResponse,
  BuilderOverlayAppliedOp,
  ConsoleMeta,
} from '../../../api/client';
import { consoleApi } from '../../../api/client';
import { LiteMarkdown } from '../LiteMarkdown';

interface ExpertChatMessage {
  id: string;
  sender: 'user' | 'assistant';
  text: string;
  streaming?: boolean;
  toolTrace?: AssistantToolTraceItem[];
  staticReport?: BlueprintStaticCheckResponse | null;
  appliedChanges?: BuilderOverlayAppliedOp[];
}

interface OntologyExpertDrawerProps {
  open: boolean;
  meta: ConsoleMeta;
  onClose: () => void;
  onModelMutated?: () => void;
}

const EXPERT_QUICK_PROMPTS = [
  '为当前模型做一次全面健康体检并通俗说明结果',
  '总结当前有哪些业务实体以及它们之间的关联',
  '列出当前模型的重要操作与核心业务规则',
];

export const OntologyExpertDrawer: React.FC<OntologyExpertDrawerProps> = ({
  open,
  meta,
  onClose,
  onModelMutated,
}) => {
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [undoBusy, setUndoBusy] = useState(false);
  const [messages, setMessages] = useState<ExpertChatMessage[]>([
    {
      id: 'welcome-m1',
      sender: 'assistant',
      text: '您好！直接告诉我您想在业务模型中补充哪些内容（例如给某类对象增加字段、建立业务关联或设置敏感字段脱敏），或者询问某条业务规则的含义，我可以直接帮您在线安排并实时生效。',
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
    ? `智能建模助手 · ${meta.assistant_model || 'deepseek-flash'}`
    : '离线体检模式';

  const patchAssistantMsg = (
    targetId: string,
    updater: (cur: ExpertChatMessage) => ExpertChatMessage
  ) => {
    setMessages((prev) => prev.map((m) => (m.id === targetId ? updater(m) : m)));
  };

  const handleInlineUndo = async () => {
    if (undoBusy) return;
    setUndoBusy(true);
    try {
      const res = await consoleApi.undoBuilderOverlay();
      onModelMutated?.();
      setMessages((prev) => [
        ...prev,
        {
          id: `m1undo-${Date.now()}`,
          sender: 'assistant',
          text: res.undone?.summary
            ? `已撤销上一步修改：${res.undone.summary}。模型已恢复先前状态。`
            : '已撤销最近一次在线扩展修改。',
        },
      ]);
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          id: `m1undoerr-${Date.now()}`,
          sender: 'assistant',
          text: err instanceof Error ? err.message : '撤销失败，请稍后重试',
        },
      ]);
    } finally {
      setUndoBusy(false);
    }
  };

  const sendPrompt = async (textToSend: string) => {
    const trimmed = textToSend.trim();
    if (!trimmed || busy) return;
    const historyTurns = messages
      .filter((m) => m.id !== 'welcome-m1' && m.text.trim().length > 0)
      .slice(-8)
      .map((m) => ({ role: m.sender, content: m.text }));
    const now = Date.now();
    const userMsg: ExpertChatMessage = {
      id: `m1u-${now}`,
      sender: 'user',
      text: trimmed,
    };
    const assistantMsgId = `m1a-${now}`;
    const placeholderMsg: ExpertChatMessage = {
      id: assistantMsgId,
      sender: 'assistant',
      text: '',
      streaming: true,
      toolTrace: [],
      appliedChanges: [],
    };
    setMessages((prev) => [...prev, userMsg, placeholderMsg]);
    setInput('');
    setBusy(true);

    try {
      let receivedDone = false;
      await consoleApi.streamBlueprintExpertChat(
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
              staticReport: res.static_report,
              appliedChanges: res.applied_changes || [],
            }));
            if (res.model_mutated) {
              onModelMutated?.();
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
        text: err instanceof Error ? err.message : '业务建模助手服务暂时不可用',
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
        data-testid="ontology-expert-drawer"
      >
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-200 bg-violet-50/40 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-violet-100 text-violet-700 ring-1 ring-violet-200">
              <Sparkles className="h-5 w-5" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-sm font-semibold text-slate-900">AI 业务建模助手</h3>
                <span
                  data-testid="expert-mode-badge"
                  className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                    isLlmMode
                      ? 'bg-violet-100 text-violet-800 ring-1 ring-violet-200'
                      : 'bg-slate-100 text-slate-600 ring-1 ring-slate-200'
                  }`}
                >
                  {modeBadgeLabel}
                </span>
              </div>
              <p className="mt-0.5 text-[11px] text-slate-500">
                自然语言添加字段与业务关联 · 实时生效可随时撤销
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            data-testid="close-ontology-expert-drawer"
            className="rounded-lg border border-slate-200 bg-white p-1.5 text-slate-500 hover:bg-slate-50"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Quick prompts */}
        <div className="border-b border-slate-100 bg-slate-50/70 px-5 py-3">
          <div className="mb-1.5 flex items-center gap-1 text-[11px] font-medium text-slate-500">
            <Cpu className="h-3 w-3 text-violet-600" />
            <span>常用建模与业务询问</span>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {EXPERT_QUICK_PROMPTS.map((q) => (
              <button
                key={q}
                type="button"
                onClick={() => sendPrompt(q)}
                className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-left text-[11px] text-slate-700 transition hover:border-violet-300 hover:text-violet-700"
              >
                {q}
              </button>
            ))}
          </div>
        </div>

        {/* Conversation stream */}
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
                {m.toolTrace && m.toolTrace.length > 0 && (
                  <div
                    data-testid="expert-tool-trace"
                    className="mb-2 flex flex-wrap gap-1 border-b border-slate-200/80 pb-2"
                  >
                    {m.toolTrace.map((trace, idx) => (
                      <span
                        key={`${m.id}-mtr-${idx}`}
                        className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                          trace.ok
                            ? 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200'
                            : 'bg-rose-50 text-rose-700 ring-1 ring-rose-200'
                        }`}
                      >
                        {trace.ok ? (
                          <CheckCircle2 className="h-2.5 w-2.5 shrink-0" />
                        ) : (
                          <AlertCircle className="h-2.5 w-2.5 shrink-0" />
                        )}
                        <span>{trace.summary}</span>
                      </span>
                    ))}
                  </div>
                )}

                {m.sender === 'assistant' ? (
                  <LiteMarkdown
                    text={m.text || (m.streaming ? '正在思考并核对模型...' : '')}
                    cursor={
                      m.streaming ? (
                        <span
                          data-testid="expert-streaming-cursor"
                          className="ml-1 inline-block h-3 w-1.5 animate-pulse rounded-sm bg-violet-600 align-middle"
                        />
                      ) : undefined
                    }
                  />
                ) : (
                  <p className="whitespace-pre-wrap">{m.text}</p>
                )}

                {m.appliedChanges && m.appliedChanges.length > 0 && (
                  <div
                    data-testid="expert-applied-changes"
                    className="mt-2.5 rounded-xl border border-emerald-200 bg-emerald-50/90 p-2.5 text-[11px] text-emerald-950"
                  >
                    <div className="flex items-center justify-between gap-2 font-semibold">
                      <span className="inline-flex items-center gap-1 text-emerald-800">
                        <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                        已在线生效 {m.appliedChanges.length} 项变更
                      </span>
                      <button
                        type="button"
                        data-testid="expert-inline-undo-btn"
                        disabled={undoBusy}
                        onClick={handleInlineUndo}
                        className="inline-flex items-center gap-1 rounded-lg border border-emerald-300 bg-white px-2 py-0.5 text-[10px] font-semibold text-emerald-800 transition hover:bg-emerald-100 disabled:opacity-50"
                      >
                        <RotateCcw className="h-2.5 w-2.5" />
                        <span>{undoBusy ? '撤销中' : '撤销'}</span>
                      </button>
                    </div>
                    <ul className="mt-1.5 space-y-1 text-[11px] text-emerald-900">
                      {m.appliedChanges.map((chg, idx) => (
                        <li key={`${m.id}-chg-${idx}`}>+ {chg.summary || chg.op}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {/* Inline Static Health Badge */}
                {m.staticReport && (
                  <div
                    data-testid="expert-static-badge"
                    className={`mt-2.5 rounded-xl border p-2.5 text-[11px] ${
                      m.staticReport.verdict === 'HEALTHY'
                        ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
                        : 'border-rose-200 bg-rose-50 text-rose-900'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2 font-semibold">
                      <span className="inline-flex items-center gap-1">
                        {m.staticReport.verdict === 'HEALTHY' ? (
                          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-700" />
                        ) : (
                          <ShieldAlert className="h-3.5 w-3.5 text-rose-700" />
                        )}
                        {m.staticReport.verdict === 'HEALTHY'
                          ? '模型体检全部通过 · HEALTHY'
                          : '模型体检发现异常 · ISSUES_FOUND'}
                      </span>
                      <span className="font-mono text-[10px]">
                        {m.staticReport.summary.passed_checks}/
                        {m.staticReport.summary.total_checks} 项 ·{' '}
                        {m.staticReport.summary.fsm_live_count}/
                        {m.staticReport.summary.fsm_checked_count} 流转闭环
                      </span>
                    </div>
                  </div>
                )}
              </div>
            </div>
          ))}
          <div ref={streamEndRef} />
        </div>

        {/* Prompt Input */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            sendPrompt(input);
          }}
          className="border-t border-slate-200 bg-white p-4"
        >
          <div className="flex items-center gap-2">
            <input
              type="text"
              data-testid="expert-input"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="例如：帮我在某类业务对象下新增一个「备注说明」字段..."
              className="flex-1 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-xs text-slate-800 placeholder:text-slate-400 focus:border-violet-400 focus:bg-white focus:outline-none"
            />
            <button
              type="submit"
              data-testid="expert-send-btn"
              disabled={busy || !input.trim()}
              className="inline-flex items-center gap-1 rounded-xl bg-violet-700 px-3.5 py-2 text-xs font-semibold text-white shadow-sm hover:bg-violet-800 disabled:opacity-45"
            >
              <Send className="h-3.5 w-3.5" />
              <span>{busy ? '处理中' : '发送'}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
