import React, { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Cpu,
  Send,
  ShieldAlert,
  Sparkles,
  X,
} from 'lucide-react';
import type {
  AssistantToolTraceItem,
  BlueprintStaticCheckResponse,
  ConsoleMeta,
} from '../../../api/client';
import { consoleApi } from '../../../api/client';

interface ExpertChatMessage {
  id: string;
  sender: 'user' | 'assistant';
  text: string;
  toolTrace?: AssistantToolTraceItem[];
  staticReport?: BlueprintStaticCheckResponse | null;
}

interface OntologyExpertDrawerProps {
  open: boolean;
  meta: ConsoleMeta;
  onClose: () => void;
}

const EXPERT_QUICK_PROMPTS = [
  '执行静态健康体检并汇报全部状态机与外键绑定情况',
  '如何用原生 Python OverlayBuilder 为现有实体增加 x_tier 字段与自定义不变量？',
  '列出当前模型的受控治理动作与硬红线不变量',
];

export const OntologyExpertDrawer: React.FC<OntologyExpertDrawerProps> = ({
  open,
  meta,
  onClose,
}) => {
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [messages, setMessages] = useState<ExpertChatMessage[]>([
    {
      id: 'welcome-m1',
      sender: 'assistant',
      text: '您好，我是 M1 本体架构顾问（Code-First 副驾）。我可以只读解读当前模型实体、关系外键、状态机与红线不变量，执行确定性静态健康体检，并为您起草符合单调扩展规范的原生 Python 扩展代码片段供 Git PR 审核。',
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
    ? `Code-First 顾问 · ${meta.assistant_model || 'deepseek-flash'}`
    : '离线只读模式';

  const sendPrompt = async (textToSend: string) => {
    const trimmed = textToSend.trim();
    if (!trimmed || busy) return;
    const historyTurns = messages
      .filter((m) => m.id !== 'welcome-m1' && m.text.trim().length > 0)
      .slice(-8)
      .map((m) => ({ role: m.sender, content: m.text }));
    const userMsg: ExpertChatMessage = {
      id: `m1u-${Date.now()}`,
      sender: 'user',
      text: trimmed,
    };
    setMessages((prev) => [...prev, userMsg]);
    setInput('');
    setBusy(true);
    try {
      const res = await consoleApi.blueprintExpertChat(trimmed, {
        history: historyTurns,
      });
      setMessages((prev) => [
        ...prev,
        {
          id: `m1a-${Date.now()}`,
          sender: 'assistant',
          text: res.reply,
          toolTrace: res.tool_trace,
          staticReport: res.static_report,
        },
      ]);
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          id: `m1err-${Date.now()}`,
          sender: 'assistant',
          text: err instanceof Error ? err.message : 'M1 本体顾问服务暂时不可用',
        },
      ]);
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
                <h3 className="text-sm font-semibold text-slate-900">AI 本体架构顾问</h3>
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
                原生 Python 建模副驾 · 只读静态体检 · Git PR / CI 治理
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
            <span>常用 M1 咨询指令</span>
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

                <p className="whitespace-pre-wrap">{m.text}</p>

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
                          ? '静态体检通过 · HEALTHY'
                          : '静态体检发现异常 · ISSUES_FOUND'}
                      </span>
                      <span className="font-mono text-[10px]">
                        {m.staticReport.summary.passed_checks}/
                        {m.staticReport.summary.total_checks} 项 ·{' '}
                        {m.staticReport.summary.fsm_live_count}/
                        {m.staticReport.summary.fsm_checked_count} FSM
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
              placeholder="咨询本体契约、状态机，或生成原生 Python 扩展建议..."
              className="flex-1 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-xs text-slate-800 placeholder:text-slate-400 focus:border-violet-400 focus:bg-white focus:outline-none"
            />
            <button
              type="submit"
              data-testid="expert-send-btn"
              disabled={busy || !input.trim()}
              className="inline-flex items-center gap-1 rounded-xl bg-violet-700 px-3.5 py-2 text-xs font-semibold text-white shadow-sm hover:bg-violet-800 disabled:opacity-45"
            >
              <Send className="h-3.5 w-3.5" />
              <span>{busy ? '分析中' : '发送'}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
