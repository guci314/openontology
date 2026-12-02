window.__ModuleLoader__.load({
  id: "dsh-openontology-builder",
  factory: (require) => {
    var module = { exports: {} };
    var exports = module.exports;
    Object.defineProperty(exports, Symbol.toStringTag, { value: "Module" });

    const react = require("react");
    const jsxRuntime = require("react/jsx-runtime");
    const { useCallback, useEffect, useMemo, useRef, useState } = react;
    const { jsx, jsxs, Fragment } = jsxRuntime;

    const PLUGIN_ID = "dsh-openontology-builder";
    const STYLE_ID = "dsh-openontology-builder-inline-styles";
    const DEFAULT_OO_BASE = "http://127.0.0.1:8765";
    const MCP_PREFIX = "mcp__openontology-builder__";

    const TURN_CARD_TOOLS = new Set([
      `${MCP_PREFIX}builder_present_view`,
      `${MCP_PREFIX}builder_roleplay`,
      `${MCP_PREFIX}builder_simtest_run`,
    ]);

    const ALL_OO_TOOLS = [
      "builder_create_ontology",
      "builder_list_ontologies",
      "builder_switch_ontology",
      "builder_manage_instances",
      "builder_migrate_m0",
      "builder_manage_actors",
      "builder_seed_sample",
      "builder_get_blueprint",
      "builder_query_objects",
      "builder_static_check",
      "builder_render_blueprint_html",
      "builder_present_view",
      "builder_get_overlay_state",
      "builder_apply_op",
      "builder_apply_batch",
      "builder_undo",
      "builder_reset",
      "builder_roleplay",
      "builder_sandbox_create",
      "builder_sandbox_run_sequence",
      "builder_sandbox_destroy",
      "builder_simtest_overview",
      "builder_simtest_run",
      "builder_list_feedback",
      "builder_triage_feedback",
      "builder_export_python",
      "builder_get_app_preview_info",
    ];

    const TOOL_LABELS_ZH = {
      builder_create_ontology: "新建模型目录",
      builder_list_ontologies: "查看模型目录列表",
      builder_switch_ontology: "切换活跃模型目录",
      builder_manage_instances: "管理世界模型实例账本",
      builder_migrate_m0: "原子迁移实例账本数据",
      builder_manage_actors: "配置岗位账号",
      builder_seed_sample: "注入样例领域对象实例",
      builder_get_blueprint: "读取当前世界模型",
      builder_query_objects: "受控检索领域对象",
      builder_static_check: "模型结构体检",
      builder_render_blueprint_html: "导出离线蓝图快照",
      builder_present_view: "生成对话内嵌视图",
      builder_get_overlay_state: "读取模型变更栈",
      builder_apply_op: "单项变更模型",
      builder_apply_batch: "原子批量构建模型",
      builder_undo: "撤销上一步模型变更",
      builder_reset: "重置模型变更",
      builder_roleplay: "柜面角色试跑与动作单",
      builder_sandbox_create: "创建推演沙盘",
      builder_sandbox_run_sequence: "执行沙盘多步推演",
      builder_sandbox_destroy: "回收推演沙盘",
      builder_simtest_overview: "查看仿真场景概览",
      builder_simtest_run: "运行全角色覆盖仿真",
      builder_list_feedback: "读取一线反馈账本",
      builder_triage_feedback: "裁决一线反馈",
      builder_export_python: "导出独立 Python 本体代码",
      builder_get_app_preview_info: "读取应用预览地址",
    };

    const CSS = `
.oo-inline-card {
  margin: 8px 0 12px;
  border: 1px solid var(--dsw-alias-border-l3, #cbd5e1);
  border-radius: 12px;
  background: var(--dsw-alias-bg-base, #ffffff);
  color: var(--dsw-alias-label-primary, #0f172a);
  box-shadow: 0 2px 10px rgba(15, 23, 42, 0.05);
  overflow: hidden;
  font-size: 13px;
  line-height: 1.5;
}
.oo-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding: 10px 14px;
  background: var(--dsw-alias-bg-layer-1, #f8fafc);
  border-bottom: 1px solid var(--dsw-alias-border-l3, #e2e8f0);
}
.oo-card-title-group {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  min-width: 0;
}
.oo-card-title {
  font-size: 14px;
  font-weight: 700;
  color: var(--dsw-alias-label-primary, #0f172a);
}
.oo-badge {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
}
.oo-badge-ok {
  background: #dcfce7;
  color: #166534;
}
.oo-badge-warn {
  background: #fef3c7;
  color: #92400e;
}
.oo-badge-err {
  background: #fee2e2;
  color: #991b1b;
}
.oo-badge-info {
  background: #eff6ff;
  color: #1d4ed8;
}
.oo-badge-neutral {
  background: #f1f5f9;
  color: #475569;
}
.oo-seg {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 2px;
  border-radius: 8px;
  background: var(--dsw-alias-bg-layer-2, #e2e8f0);
}
.oo-seg-btn {
  border: 0;
  background: transparent;
  color: var(--dsw-alias-label-secondary, #475569);
  font-size: 12px;
  font-weight: 600;
  padding: 4px 10px;
  border-radius: 6px;
  cursor: pointer;
}
.oo-seg-btn[data-active="true"] {
  background: var(--dsw-alias-bg-base, #ffffff);
  color: var(--dsw-alias-label-primary, #0f172a);
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.08);
}
.oo-btn {
  border: 1px solid #cbd5e1;
  background: #ffffff;
  color: #1e293b;
  font-size: 12px;
  font-weight: 600;
  padding: 5px 11px;
  border-radius: 7px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  white-space: nowrap;
  flex-shrink: 0;
}
.oo-btn:hover {
  background: #f8fafc;
}
.oo-btn-primary {
  border-color: #2563eb;
  background: #2563eb;
  color: #ffffff;
}
.oo-btn-primary:hover {
  background: #1d4ed8;
}
.oo-btn:disabled {
  opacity: 0.62;
  cursor: not-allowed;
}
.oo-btn-primary:disabled {
  opacity: 1;
  background: #cbd5e1;
  border-color: #cbd5e1;
  color: #475569;
  cursor: not-allowed;
}
.oo-svg-wrap {
  position: relative;
  background: radial-gradient(#e2e8f0 1px, transparent 1px) 0 0 / 18px 18px #fcfdff;
  min-height: 150px;
  max-height: 440px;
  overflow: auto;
  border-bottom: 1px solid #f1f5f9;
}
.oo-svg-wrap[data-fullscreen="true"] {
  max-height: calc(88vh - 110px);
  min-height: 280px;
}
.oo-zoom-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  padding: 6px 12px;
  background: #f8fafc;
  border-bottom: 1px solid #e2e8f0;
}
.oo-inspector {
  padding: 12px 14px;
  background: #ffffff;
  border-top: 1px solid #e2e8f0;
}
.oo-inspector-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
  flex-wrap: wrap;
}
.oo-pill-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 8px 14px;
  background: #f8fafc;
  border-bottom: 1px solid #e2e8f0;
}
.oo-pill-choice {
  border: 1px solid #cbd5e1;
  background: #ffffff;
  color: #334155;
  font-size: 12px;
  font-weight: 600;
  padding: 4px 10px;
  border-radius: 999px;
  cursor: pointer;
}
.oo-pill-choice[data-active="true"] {
  border-color: #2563eb;
  background: #eff6ff;
  color: #1d4ed8;
}
.oo-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
.oo-table th, .oo-table td {
  text-align: left;
  padding: 6px 8px;
  border-bottom: 1px solid #f1f5f9;
  vertical-align: top;
}
.oo-table th {
  color: #475569;
  font-weight: 600;
  background: #f8fafc;
  white-space: nowrap;
}
.oo-form-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(255px, 1fr));
  gap: 10px;
  margin: 10px 0;
}
.oo-field-box {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.oo-field-label {
  font-size: 12px;
  font-weight: 600;
  color: #334155;
}
.oo-input, .oo-select, .oo-textarea {
  width: 100%;
  box-sizing: border-box;
  border: 1px solid #cbd5e1;
  border-radius: 7px;
  padding: 6px 9px;
  font-size: 12.5px;
  background: #ffffff;
  color: #0f172a;
  font-family: inherit;
}
.oo-select {
  padding-right: 26px;
  text-overflow: ellipsis;
}
.oo-textarea {
  min-height: 68px;
  resize: vertical;
}
.oo-receipt {
  margin-top: 10px;
  padding: 10px 12px;
  border-radius: 9px;
  border: 1px solid #e2e8f0;
  background: #f8fafc;
}
.oo-receipt[data-accepted="true"] {
  border-color: #86efac;
  background: #f0fdf4;
}
.oo-receipt[data-accepted="false"] {
  border-color: #fca5a5;
  background: #fef2f2;
}
.oo-modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 9999;
  background: rgba(15, 23, 42, 0.78);
  backdrop-filter: blur(2px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
}
.oo-modal-box {
  width: min(1520px, 96vw);
  max-height: 94vh;
  background: #ffffff;
  border-radius: 14px;
  overflow: auto;
  box-shadow: 0 24px 60px rgba(15, 23, 42, 0.35);
}
.oo-proc-row {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--dsw-alias-label-tertiary, #64748b);
  padding: 2px 0;
}
.oo-proc-title {
  font-weight: 600;
  color: var(--dsw-alias-label-secondary, #475569);
}
.oo-code-pre {
  margin: 0;
  padding: 12px;
  background: #0f172a;
  color: #e2e8f0;
  font-size: 12px;
  overflow-x: auto;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
}
`;

    function installStyles() {
      if (typeof document === "undefined") return () => {};
      if (document.getElementById(STYLE_ID) !== null) return () => {};
      const style = document.createElement("style");
      style.id = STYLE_ID;
      style.dataset.plugin = PLUGIN_ID;
      style.textContent = CSS;
      document.head.appendChild(style);
      return () => style.remove();
    }

    function safeJsonParse(raw) {
      if (!raw || typeof raw !== "string") return null;
      const trimmed = raw.startsWith("Error: ") ? raw.slice(7).trim() : raw.trim();
      try {
        const val = JSON.parse(trimmed);
        return val && typeof val === "object" ? val : null;
      } catch {
        // Recover envelope when DSH spills >50KB MCP tool output inside "studio_snapshot"
        let cutIdx = trimmed.indexOf(', "studio_snapshot":');
        if (cutIdx < 0) cutIdx = trimmed.indexOf(',"studio_snapshot":');
        if (cutIdx > 0) {
          try {
            const recovered = JSON.parse(`${trimmed.slice(0, cutIdx)}}`);
            return recovered && typeof recovered === "object" ? recovered : null;
          } catch {}
        }
        return null;
      }
    }

    function extractToolResultJson(content) {
      if (!Array.isArray(content) || content.length === 0) return null;
      const first = content[0];
      if (!first || first.type !== "text" || typeof first.text !== "string") return null;
      return safeJsonParse(first.text);
    }

    function measureSvgTextPx(str, fontPx = 11) {
      let w = 0;
      for (const ch of String(str || "")) {
        const cp = ch.codePointAt(0) || 0;
        if (cp > 0x1f000 || (cp >= 0x2600 && cp <= 0x27bf)) {
          w += fontPx * 1.42;
        } else if (cp > 0x2e7f || (cp >= 0x2000 && cp <= 0x25ff)) {
          w += fontPx * 1.08;
        } else {
          w += fontPx * 0.68;
        }
      }
      return Math.ceil(w);
    }

    function resolveFieldLabelZh(snap, fieldName, otHint) {
      if (!fieldName) return "";
      if (otHint?.fields) {
        const f0 = otHint.fields.find((f) => f.name === fieldName);
        if (f0?.display_label && f0.display_label !== fieldName) return f0.display_label;
        if (f0?.is_primary_key && otHint.display_label) return `${otHint.display_label}编号`;
      }
      for (const o of snap?.object_types || []) {
        for (const f of o.fields || []) {
          if (f.name === fieldName) {
            if (f.display_label && f.display_label !== fieldName) return f0Label(f, o);
            if (f.is_primary_key && o.display_label) return `${o.display_label}编号`;
          }
        }
      }
      for (const a of snap?.actions || []) {
        const pl = a.param_labels?.[fieldName];
        if (pl && pl !== fieldName) return pl;
      }
      return fieldName;
    }

    function f0Label(f, o) {
      if (f.display_label && f.display_label !== f.name) return f.display_label;
      if (f.is_primary_key && o?.display_label) return `${o.display_label}编号`;
      return f.name;
    }

    function formatClearanceTagZh(snap, tag) {
      const raw = String(tag || "").trim();
      if (!raw) return "";
      if (raw === "*") return "全部业务行";
      const colonIdx = raw.indexOf(":");
      if (colonIdx > 0) {
        const dim = raw.slice(0, colonIdx);
        const val = raw.slice(colonIdx + 1);
        return `${resolveFieldLabelZh(snap, dim)}:${val}`;
      }
      return resolveFieldLabelZh(snap, raw);
    }

    function roleConfidentialityInfo(snap, roleName) {
      let totalMasked = 0;
      const visibleLabels = [];
      for (const ot of snap?.object_types || []) {
        if (ot.name === "WorkItem") continue;
        for (const f of ot.fields || []) {
          if (!f.masked) continue;
          totalMasked += 1;
          const allowed = Array.isArray(f.masked_allowed_roles) ? f.masked_allowed_roles : [];
          if (roleName === "admin" || allowed.includes(roleName)) {
            visibleLabels.push(String(f.display_label || f.name));
          }
        }
      }
      return {
        hasMasked: totalMasked > 0,
        totalMasked,
        visibleLabels,
        canViewAll: totalMasked > 0 && visibleLabels.length >= totalMasked,
        canViewPartial: visibleLabels.length > 0 && visibleLabels.length < totalMasked,
      };
    }

    function renderConfBadge(confInfo, keyStr, isCopilot = false) {
      if (isCopilot) {
        return jsx("span", { className: "oo-badge oo-badge-neutral", children: "👁 仅只读预审（不改单据）" }, keyStr);
      }
      if (!confInfo || !confInfo.hasMasked) return null;
      if (confInfo.canViewAll) {
        return jsx("span", { className: "oo-badge oo-badge-ok", children: "🔓 保密字段全可见" }, keyStr);
      }
      if (confInfo.canViewPartial) {
        return jsx(
          "span",
          { className: "oo-badge oo-badge-info", children: `🔓 部分保密（${confInfo.visibleLabels.join("、")}）` },
          keyStr
        );
      }
      return jsx("span", { className: "oo-badge oo-badge-neutral", children: "🔒 保密字段脱敏" }, keyStr);
    }

    function renderInlineMd(txt, keyPrefix) {
      const str = String(txt ?? "");
      const tokens = str.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
      return tokens.map((tok, idx) => {
        if (tok.startsWith("**") && tok.endsWith("**") && tok.length > 4) {
          return jsx("strong", { children: tok.slice(2, -2) }, `${keyPrefix}-b-${idx}`);
        }
        if (tok.startsWith("`") && tok.endsWith("`") && tok.length > 2) {
          return jsx(
            "code",
            {
              style: {
                padding: "1px 4px",
                borderRadius: "4px",
                background: "rgba(15, 23, 42, 0.08)",
                fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace",
                fontSize: "0.9em",
              },
              children: tok.slice(1, -1),
            },
            `${keyPrefix}-c-${idx}`
          );
        }
        return tok;
      });
    }

    function normalizeMdLines(rawText) {
      const pre = [];
      for (const rawLine0 of String(rawText ?? "").replace(/\r\n/g, "\n").split("\n")) {
        const rawLine = rawLine0.replace(/([：:。！？.!?,，;；）)])\s+([-*•]\s+)/g, "$1\n$2");
        for (const piece of rawLine.split("\n")) {
          if (/\|[-:\s]+\|/.test(piece) && !piece.trim().startsWith("|")) {
            const splitHdr = piece.replace(/([：:。！？.!?])\s+(\|)/g, "$1\n$2");
            for (const sub of splitHdr.split("\n")) {
              const splitRows = sub.replace(/\|\s+\|/g, "|\n|");
              for (const rowL of splitRows.split("\n")) pre.push(rowL);
            }
          } else {
            pre.push(piece);
          }
        }
      }
      const isSep = (s) => {
        const t = String(s || "").trim();
        return /^\|[\s:|-]+\|$/.test(t) && t.includes("---");
      };
      const out = [];
      for (let i = 0; i < pre.length; i++) {
        const line = pre[i];
        const t = line.trim();
        if (!t.startsWith("|") && i + 1 < pre.length && isSep(pre[i + 1])) {
          const firstBar = line.indexOf("|");
          if (firstBar > 0) {
            const headPart = line.slice(0, firstBar).trim();
            const tblPart = line.slice(firstBar).trim();
            if (headPart) out.push(headPart);
            if (tblPart) out.push(tblPart);
            continue;
          }
        }
        if (t.startsWith("|") && !t.endsWith("|")) {
          const lastBar = t.lastIndexOf("|");
          if (lastBar > 0) {
            out.push(t.slice(0, lastBar + 1).trim());
            const tail = t.slice(lastBar + 1).trim();
            if (tail) out.push(tail);
            continue;
          }
        }
        out.push(line);
      }
      return out;
    }

    function renderMarkdownLite(rawText, keyPrefix = "md") {
      const lines = normalizeMdLines(rawText);
      const blocks = [];
      let i = 0;
      const isPipeRow = (s) => {
        const t = String(s || "").trim();
        return t.startsWith("|") && t.endsWith("|") && t.length >= 2;
      };
      const isSepRow = (s) => {
        const t = String(s || "").trim();
        return /^\|[\s:|-]+\|$/.test(t) && t.includes("---");
      };
      const splitPipeCells = (s) =>
        String(s || "")
          .trim()
          .slice(1, -1)
          .split("|")
          .map((c) => c.trim());

      while (i < lines.length) {
        const line = lines[i];
        const trimmed = line.trim();
        if (!trimmed) {
          i += 1;
          continue;
        }
        if (isPipeRow(trimmed) && i + 1 < lines.length && isSepRow(lines[i + 1])) {
          const headers = splitPipeCells(trimmed);
          i += 2;
          const rows = [];
          while (i < lines.length && isPipeRow(lines[i])) {
            rows.push(splitPipeCells(lines[i]));
            i += 1;
          }
          blocks.push(
            jsx(
              "div",
              {
                style: { overflowX: "auto", margin: "4px 0" },
                children: jsxs("table", {
                  className: "oo-table",
                  style: { fontSize: "12px", background: "#ffffff", margin: 0 },
                  children: [
                    jsx("thead", {
                      children: jsx("tr", {
                        children: headers.map((h, hi) =>
                          jsx(
                            "th",
                            { style: { padding: "5px 8px", fontSize: "11.5px" }, children: renderInlineMd(h, `${keyPrefix}-th-${i}-${hi}`) },
                            `th-${hi}`
                          )
                        ),
                      }),
                    }),
                    jsx("tbody", {
                      children: rows.map((row, ri) =>
                        jsx(
                          "tr",
                          {
                            children: headers.map((_, ci) =>
                              jsx(
                                "td",
                                {
                                  style: { padding: "5px 8px", fontSize: "12px", whiteSpace: "normal" },
                                  children: renderInlineMd(row[ci] ?? "", `${keyPrefix}-td-${i}-${ri}-${ci}`),
                                },
                                `td-${ri}-${ci}`
                              )
                            ),
                          },
                          `tr-${ri}`
                        )
                      ),
                    }),
                  ],
                }),
              },
              `${keyPrefix}-tbl-${i}`
            )
          );
          continue;
        }
        const hMatch = trimmed.match(/^(#{1,3})\s+(.+)$/);
        if (hMatch) {
          blocks.push(
            jsx(
              "div",
              {
                style: {
                  fontWeight: 700,
                  fontSize: hMatch[1].length === 1 ? "13.5px" : "12.5px",
                  color: "#0f172a",
                  marginTop: blocks.length > 0 ? "6px" : "0px",
                  marginBottom: "2px",
                },
                children: renderInlineMd(hMatch[2], `${keyPrefix}-h-${i}`),
              },
              `${keyPrefix}-hb-${i}`
            )
          );
          i += 1;
          continue;
        }
        const ulMatch = trimmed.match(/^[-*•]\s+(.+)$/);
        if (ulMatch) {
          const listItems = [];
          const startIdx = i;
          while (i < lines.length) {
            const m = lines[i].trim().match(/^[-*•]\s+(.+)$/);
            if (!m) break;
            listItems.push(m[1]);
            i += 1;
          }
          blocks.push(
            jsx(
              "ul",
              {
                style: {
                  margin: "3px 0",
                  paddingLeft: "18px",
                  listStyleType: "disc",
                  lineHeight: 1.55,
                },
                children: listItems.map((itTxt, liIdx) =>
                  jsx(
                    "li",
                    {
                      style: { margin: "1px 0" },
                      children: renderInlineMd(itTxt, `${keyPrefix}-ul-${startIdx}-${liIdx}`),
                    },
                    `li-${liIdx}`
                  )
                ),
              },
              `${keyPrefix}-ul-${startIdx}`
            )
          );
          continue;
        }
        const olMatch = trimmed.match(/^\d+[.)、]\s+(.+)$/);
        if (olMatch) {
          const listItems = [];
          const startIdx = i;
          while (i < lines.length) {
            const m = lines[i].trim().match(/^\d+[.)、]\s+(.+)$/);
            if (!m) break;
            listItems.push(m[1]);
            i += 1;
          }
          blocks.push(
            jsx(
              "ol",
              {
                style: {
                  margin: "3px 0",
                  paddingLeft: "20px",
                  listStyleType: "decimal",
                  lineHeight: 1.55,
                },
                children: listItems.map((itTxt, liIdx) =>
                  jsx(
                    "li",
                    {
                      style: { margin: "1px 0" },
                      children: renderInlineMd(itTxt, `${keyPrefix}-ol-${startIdx}-${liIdx}`),
                    },
                    `li-${liIdx}`
                  )
                ),
              },
              `${keyPrefix}-ol-${startIdx}`
            )
          );
          continue;
        }
        blocks.push(
          jsx(
            "div",
            {
              style: { lineHeight: 1.55, marginBottom: "2px" },
              children: renderInlineMd(line, `${keyPrefix}-p-${i}`),
            },
            `${keyPrefix}-pb-${i}`
          )
        );
        i += 1;
      }
      if (blocks.length === 0) return String(rawText ?? "");
      return jsx("div", { style: { display: "flex", flexDirection: "column", gap: "2px" }, children: blocks });
    }

    function formatMaskedBadgeText(val) {
      if (typeof val === "string" && val && val !== "***" && !/^\*+(?:masked)?\*+$/i.test(val.trim())) {
        return `🔒 ${val}（仅授权可见）`;
      }
      return "🔒 仅授权可见";
    }

    function statusBadgeClass(otDef, rawStatus, labelZh) {
      const lbl = String(labelZh || rawStatus || "");
      const raw = String(rawStatus || "");
      const trans = otDef?.transitions || {};
      const noOut = Array.isArray(trans[raw]) ? trans[raw].length === 0 : false;
      const isAbort = /(取消|作废|驳回|拒绝|放弃|报废|终止|关闭|流失|撤回|撤单|退单|失败|失效|超时|cancel|reject|void|abort|abandon|fail)/i.test(
        `${lbl} ${raw}`
      );
      if (isAbort) return "oo-badge oo-badge-neutral";
      if (
        noOut ||
        /(已交车|已提车|已完成|已完工|已结案|已通过|已批准|已签收|已归档|正常|delivered|completed|done|approved|closed|normal)/i.test(
          `${lbl} ${raw}`
        )
      ) {
        return "oo-badge oo-badge-ok";
      }
      if (
        /(待|已报价|审核|审批|确认|返工|退回|pending|wait|quoted|review|rework)/i.test(
          `${lbl} ${raw}`
        )
      ) {
        return "oo-badge oo-badge-warn";
      }
      return "oo-badge oo-badge-info";
    }

    function resolveLinkedRecordLabel(snap, targetOtName, refId, currentActor, includeId = false) {
      const idStr = String(refId ?? "").trim();
      if (!idStr || !targetOtName || !snap) return idStr;
      const otDef = (snap.object_types || []).find((o) => o.name === targetOtName);
      const rows = snap.visible_records_by_type?.[targetOtName] || [];
      if (!otDef || !Array.isArray(rows) || rows.length === 0) return idStr;
      const pk = otDef.primary_key || "id";
      const match = rows.find((r) => String(r?.[pk] ?? "") === idStr);
      if (!match) return idStr;
      const fields = otDef.fields || [];
      const isFieldMasked = (f) =>
        Boolean(
          f.masked &&
            currentActor &&
            currentActor.role !== "admin" &&
            !(f.masked_allowed_roles || []).includes(currentActor.role)
        );
      const candidateFields = fields.filter(
        (f) =>
          f.name !== pk &&
          !f.is_status_field &&
          !f.link_target &&
          !isFieldMasked(f) &&
          (f.type === "string" || f.type === "str") &&
          !/(^|_)(id|code|no|num)$/i.test(String(f.name || "")) &&
          !/(编号|单号|代码|编码)/.test(String(f.display_label || ""))
      );
      const nonIdCandidates = candidateFields.filter((f) => {
        const v = String(match[f.name] ?? "").trim();
        return Boolean(v) && v !== idStr && v !== "***" && !/^[A-Z]{2,8}[-_]\d+$/i.test(v);
      });
      const preferred =
        nonIdCandidates.find((f) =>
          /(name|title|label|desc|summary|model|姓名|名称|称谓|标题|故障|车牌|品名|型号|描述|事由)/i.test(
            `${f.name} ${f.display_label || ""}`
          )
        ) || nonIdCandidates[0];
      if (!preferred) return idStr;
      const rawName = String(match[preferred.name] ?? "").trim();
      if (!rawName || rawName === idStr || rawName === "***") return idStr;
      const shortName = rawName.length > 20 ? `${rawName.slice(0, 20)}…` : rawName;
      // When the primary key itself is human-meaningful (e.g. a Chinese license plate like 京A12345), lead with it so it never gets truncated
      if (/[\u4e00-\u9fa5]/.test(idStr)) {
        return `${idStr} · ${shortName}`;
      }
      if (includeId) {
        return `${shortName} (${idStr})`;
      }
      const sameNameCount = rows.filter(
        (r) => String(r?.[preferred.name] ?? "").trim() === rawName
      ).length;
      return sameNameCount > 1 ? `${shortName} (${idStr})` : shortName;
    }

    function computeLayeredDomainLayout(objectTypes, links) {
      const visible = (objectTypes || []).filter((o) => o.name !== "WorkItem");
      const list = visible.length > 0 ? visible : objectTypes || [];
      if (list.length === 0) {
        return {
          nodes: [],
          coords: {},
          layer: {},
          width: 680,
          height: 260,
          numCols: 1,
          boxW: 176,
          boxH: 58,
          topBypassStartY: 52,
          botBypassStartY: 220,
        };
      }
      const byName = {};
      const names = [];
      for (const o of list) {
        byName[o.name] = o;
        names.push(o.name);
      }
      const children = {};
      const parents = {};
      for (const n of names) {
        children[n] = [];
        parents[n] = [];
      }
      for (const lnk of links || []) {
        const src = lnk.source;
        const dst = lnk.target;
        if (byName[src] && byName[dst] && src !== dst) {
          if (!children[dst].includes(src)) children[dst].push(src);
          if (!parents[src].includes(dst)) parents[src].push(dst);
        }
      }
      const inDeg = {};
      const layer = {};
      const ready = [];
      for (const n of names) {
        inDeg[n] = parents[n].length;
        layer[n] = 0;
        if (inDeg[n] === 0) ready.push(n);
      }
      const visited = new Set();
      while (visited.size < names.length) {
        if (ready.length === 0) {
          const fb = names.find((n) => !visited.has(n));
          if (fb) ready.push(fb);
        }
        const cur = ready.shift();
        if (!cur || visited.has(cur)) continue;
        visited.add(cur);
        for (const ch of children[cur]) {
          if (!visited.has(ch)) {
            layer[ch] = Math.min(4, Math.max(layer[ch], layer[cur] + 1));
            inDeg[ch] -= 1;
            if (inDeg[ch] <= 0) ready.push(ch);
          }
        }
      }
      const used = Array.from(new Set(Object.values(layer))).sort((a, b) => a - b);
      const remap = {};
      used.forEach((oldV, idx) => {
        remap[oldV] = idx;
      });
      const cols = {};
      for (let i = 0; i < used.length; i++) cols[i] = [];
      for (const n of names) {
        layer[n] = remap[layer[n]];
        cols[layer[n]].push(n);
      }

      // Smart intra-column node ordering:
      // 1) For 3+ node columns, seed long-span nodes toward outer rows
      // 2) Run 2-pass Sugiyama barycenter sweeps (forward + backward) across ALL 2+ node columns
      //    so adjacent-column links stay parallel with minimal X-crossings!
      const nodeSpans = {};
      const adjPrev = {};
      const adjNext = {};
      for (const n of names) {
        nodeSpans[n] = [];
        adjPrev[n] = [];
        adjNext[n] = [];
      }
      for (const lnk of links || []) {
        const src = lnk.source;
        const dst = lnk.target;
        if (!byName[src] || !byName[dst] || src === dst) continue;
        const sp = Math.abs(layer[src] - layer[dst]);
        nodeSpans[dst].push(sp);
        nodeSpans[src].push(sp);
        if (layer[dst] < layer[src]) {
          adjNext[dst].push(src);
          adjPrev[src].push(dst);
        } else if (layer[src] < layer[dst]) {
          adjNext[src].push(dst);
          adjPrev[dst].push(src);
        }
      }
      for (let c = 0; c < used.length; c++) {
        if (cols[c].length >= 3) {
          const ranked = [...cols[c]].sort((a, b) => {
            const sa = nodeSpans[a] || [];
            const sb = nodeSpans[b] || [];
            const maxA = sa.length ? Math.max(...sa) : 0;
            const maxB = sb.length ? Math.max(...sb) : 0;
            if (maxB !== maxA) return maxB - maxA;
            const avgA = sa.length ? sa.reduce((x, y) => x + y, 0) / sa.length : 0;
            const avgB = sb.length ? sb.reduce((x, y) => x + y, 0) / sb.length : 0;
            if (avgB !== avgA) return avgB - avgA;
            return cols[c].indexOf(a) - cols[c].indexOf(b);
          });
          const arranged = new Array(ranked.length);
          let lo = 0;
          let hi = ranked.length - 1;
          ranked.forEach((nm, i) => {
            if (i % 2 === 0) arranged[lo++] = nm;
            else arranged[hi--] = nm;
          });
          cols[c] = arranged;
        }
      }
      const getRowIdxMap = () => {
        const rm = {};
        for (let c = 0; c < used.length; c++) {
          (cols[c] || []).forEach((nm, idx) => {
            const len = cols[c].length;
            rm[nm] = len > 1 ? idx / (len - 1) : 0.5;
          });
        }
        return rm;
      };
      for (let pass = 0; pass < 2; pass++) {
        // Forward sweep (left -> right)
        for (let c = 1; c < used.length; c++) {
          if (cols[c].length < 2) continue;
          const rm = getRowIdxMap();
          const curOrder = [...cols[c]];
          cols[c] = [...cols[c]].sort((a, b) => {
            const na = (adjPrev[a] || []).filter((x) => rm[x] !== undefined);
            const nb = (adjPrev[b] || []).filter((x) => rm[x] !== undefined);
            const ba = na.length ? na.reduce((s, x) => s + rm[x], 0) / na.length : rm[a];
            const bb = nb.length ? nb.reduce((s, x) => s + rm[x], 0) / nb.length : rm[b];
            if (Math.abs(ba - bb) > 1e-6) return ba - bb;
            return curOrder.indexOf(a) - curOrder.indexOf(b);
          });
        }
        // Backward sweep (right -> left)
        for (let c = used.length - 2; c >= 0; c--) {
          if (cols[c].length < 2) continue;
          const rm = getRowIdxMap();
          const curOrder = [...cols[c]];
          cols[c] = [...cols[c]].sort((a, b) => {
            const na = (adjNext[a] || []).filter((x) => rm[x] !== undefined);
            const nb = (adjNext[b] || []).filter((x) => rm[x] !== undefined);
            const ba = na.length ? na.reduce((s, x) => s + rm[x], 0) / na.length : rm[a];
            const bb = nb.length ? nb.reduce((s, x) => s + rm[x], 0) / nb.length : rm[b];
            if (Math.abs(ba - bb) > 1e-6) return ba - bb;
            return curOrder.indexOf(a) - curOrder.indexOf(b);
          });
        }
      }

      const colPosMap = {};
      for (let c = 0; c < used.length; c++) {
        const arr = cols[c] || [];
        arr.forEach((nm, rIdx) => {
          colPosMap[nm] = { rowIdx: rIdx, colLen: arr.length };
        });
      }

      // Pre-classify colSpan >= 2 bypass links into top vs bottom lanes using source row position
      let topBypassCount = 0;
      let botBypassCount = 0;
      let maxEdgePillW = 84;
      for (const lnk of links || []) {
        const src = lnk.source;
        const dst = lnk.target;
        if (!byName[src] || !byName[dst] || src === dst) continue;
        const lbl = String(lnk.display_label || lnk.field || "");
        const pw = Math.max(52, measureSvgTextPx(lbl, 11) + 22);
        if (pw > maxEdgePillW) maxEdgePillW = pw;
        if (Math.abs(layer[src] - layer[dst]) >= 2) {
          const cp = colPosMap[dst] || { rowIdx: 0, colLen: 1 };
          const mid = (cp.colLen - 1) / 2;
          if (cp.rowIdx < mid - 0.01) topBypassCount += 1;
          else if (cp.rowIdx > mid + 0.01) botBypassCount += 1;
          else if (topBypassCount <= botBypassCount) topBypassCount += 1;
          else botBypassCount += 1;
        }
      }

      const numCols = Math.max(1, used.length);
      const maxRows = Math.max(1, ...Object.values(cols).map((arr) => arr.length));
      const maxTitleW = Math.max(
        136,
        ...list.map((o) => measureSvgTextPx(o.display_label || o.name || "", 13) + 34)
      );
      const boxW = Math.max(176, Math.min(284, maxTitleW));
      const boxH = 58;
      const colGap = Math.max(276, boxW + maxEdgePillW + 58);
      const rowGap = 92;
      const padX = Math.max(128, Math.ceil(boxW / 2 + 38));

      const headerBottom = numCols >= 2 ? 36 : 8;
      const topBypassStartY = headerBottom + 24;
      const minNodeTop =
        topBypassCount > 0
          ? topBypassStartY + (topBypassCount - 1) * 32 + 28
          : headerBottom + 22;

      const width = Math.max(660, padX * 2 + (numCols - 1) * colGap);
      const nodesSpanH = (maxRows - 1) * rowGap;
      const firstColCenterMin = minNodeTop + boxH / 2;
      const coords = {};
      for (let c = 0; c < numCols; c++) {
        const cNodes = cols[c] || [];
        const x = numCols === 1 ? width / 2 : padX + c * colGap;
        const colSpan = (cNodes.length - 1) * rowGap;
        const startY = firstColCenterMin + (nodesSpanH - colSpan) / 2;
        cNodes.forEach((nm, rIdx) => {
          coords[nm] = { x, y: startY + rIdx * rowGap };
        });
      }
      const maxNodeBottom = Math.max(
        firstColCenterMin + boxH / 2,
        ...Object.values(coords).map((pt) => pt.y + boxH / 2)
      );
      const botBypassStartY = maxNodeBottom + 36;
      const height = Math.max(
        250,
        botBypassCount > 0
          ? botBypassStartY + (botBypassCount - 1) * 38 + 34
          : maxNodeBottom + 28
      );
      return {
        nodes: list,
        coords,
        layer,
        colPosMap,
        width,
        height,
        numCols,
        boxW,
        boxH,
        topBypassStartY,
        botBypassStartY,
      };
    }

    function DomainGraphSvg({ snapshot, selectedOt, onSelectOt, scale = 1 }) {
      const {
        nodes,
        coords,
        layer,
        colPosMap = {},
        width,
        height: baseHeight,
        numCols,
        boxW = 176,
        boxH = 58,
        topBypassStartY = 60,
        botBypassStartY = 220,
      } = useMemo(
        () => computeLayeredDomainLayout(snapshot?.object_types, snapshot?.links),
        [snapshot]
      );
      if (nodes.length === 0) {
        return jsx("div", {
          style: { padding: "24px", color: "#64748b", textAlign: "center" },
          children: "当前暂无业务对象，直接用自然语言告诉 Builder 即可创建。",
        });
      }

      const occupiedBoxes = nodes.map((ot) => {
        const pt = coords[ot.name];
        return {
          left: pt.x - boxW / 2 - 4,
          right: pt.x + boxW / 2 + 4,
          top: pt.y - boxH / 2 - 4,
          bottom: pt.y + boxH / 2 + 4,
        };
      });

      const colHeaders = [];
      if (numCols >= 2) {
        const seenCols = {};
        const colNodesByIdx = {};
        for (const ot of nodes) {
          const cIdx = layer[ot.name];
          if (seenCols[cIdx] === undefined && coords[ot.name]) seenCols[cIdx] = coords[ot.name].x;
          if (!colNodesByIdx[cIdx]) colNodesByIdx[cIdx] = [];
          colNodesByIdx[cIdx].push(ot);
        }
        const sortedColIdxs = Object.keys(seenCols)
          .map(Number)
          .sort((a, b) => a - b);
        // Find the single richest stateful column (preferring cIdx >= 1) as the "核心业务流转" column
        let coreColIdx = -1;
        let coreScore = 0;
        for (const cIdx of sortedColIdxs) {
          const cNodes = colNodesByIdx[cIdx] || [];
          const score = cNodes.reduce(
            (sum, o) => sum + Object.keys(o.transitions || {}).length,
            0
          );
          if (score > coreScore && (cIdx >= 1 || sortedColIdxs.length <= 2)) {
            coreScore = score;
            coreColIdx = cIdx;
          }
        }
        const usedColLabels = new Set();
        const pickUniqueLabel = (candidates) => {
          for (const cand of candidates) {
            if (!usedColLabels.has(cand)) {
              usedColLabels.add(cand);
              return cand;
            }
          }
          return candidates[candidates.length - 1];
        };
        sortedColIdxs.forEach((cIdx) => {
          const cx = seenCols[cIdx];
          const cNodes = colNodesByIdx[cIdx] || [];
          const workflowCnt = cNodes.filter(
            (o) => Object.keys(o.transitions || {}).length >= 4
          ).length;
          const statefulCnt = cNodes.filter(
            (o) => Object.keys(o.transitions || {}).length >= 2
          ).length;
          const masterCnt = cNodes.length - workflowCnt;
          let lbl = "基础档案";
          if (cIdx === 0) {
            lbl =
              workflowCnt > 0 && masterCnt > 0
                ? pickUniqueLabel(["档案与入口", "基础档案"])
                : workflowCnt > 0
                  ? pickUniqueLabel(["发起与入口", "基础档案"])
                  : pickUniqueLabel(["基础档案"]);
          } else if (cIdx === coreColIdx) {
            lbl = pickUniqueLabel(["核心业务流转"]);
          } else if (statefulCnt === 0) {
            lbl =
              cIdx === sortedColIdxs[sortedColIdxs.length - 1]
                ? pickUniqueLabel(["衍生记录", "关联档案"])
                : pickUniqueLabel(["关联档案", "明细档案"]);
          } else if (cIdx > coreColIdx) {
            lbl = pickUniqueLabel(["下游执行", "衍生流转", "结果沉淀"]);
          } else {
            lbl = pickUniqueLabel(["关联对象", "关联档案", "前序对象"]);
          }
          occupiedBoxes.push({ left: cx - 78, right: cx + 78, top: 10, bottom: 36 });
            colHeaders.push(
              jsxs(
                "g",
                {
                  children: [
                    jsx("rect", {
                      x: cx - 74,
                      y: 12,
                      width: 148,
                      height: 22,
                      rx: 11,
                      fill: "#f1f5f9",
                      stroke: "#e2e8f0",
                    }),
                    jsx("text", {
                      x: cx,
                      y: 27,
                      textAnchor: "middle",
                      fontSize: "11",
                      fontWeight: "600",
                      fill: "#475569",
                      children: lbl,
                    }),
                  ],
                },
                `col-${cIdx}`
              )
            );
          });
      }

      const boxIntersects = (a, b) =>
        !(a.right <= b.left || a.left >= b.right || a.bottom <= b.top || a.top >= b.bottom);

      const placeFreePill = (cx, idealCy, pw, ph = 21) => {
        let chosenY = idealCy;
        for (let step = 0; step <= 14; step++) {
          const candidates =
            step === 0
              ? [idealCy]
              : [idealCy - step * 25, idealCy + step * 25];
          let found = null;
          for (const cy of candidates) {
            if (cy - ph / 2 < 12) continue;
            const box = {
              left: cx - pw / 2 - 3,
              right: cx + pw / 2 + 3,
              top: cy - ph / 2 - 3,
              bottom: cy + ph / 2 + 3,
            };
            if (!occupiedBoxes.some((ob) => boxIntersects(box, ob))) {
              found = { cy, box };
              break;
            }
          }
          if (found) {
            occupiedBoxes.push(found.box);
            chosenY = found.cy;
            return chosenY;
          }
        }
        occupiedBoxes.push({
          left: cx - pw / 2 - 3,
          right: cx + pw / 2 + 3,
          top: chosenY - ph / 2 - 3,
          bottom: chosenY + ph / 2 + 3,
        });
        return chosenY;
      };

      const cubicPt = (t, p0, p1, p2, p3) => {
        const u = 1 - t;
        return u * u * u * p0 + 3 * u * u * t * p1 + 3 * u * t * t * p2 + t * t * t * p3;
      };

      const placePillOnCubic = (sx, sy, c1x, c1y, c2x, c2y, ex, ey, pw, ph = 21, preferredTs) => {
        const tList = preferredTs || [0.5, 0.42, 0.58, 0.34, 0.66, 0.28, 0.72];
        for (const t of tList) {
          const cx = cubicPt(t, sx, c1x, c2x, ex);
          const cy = cubicPt(t, sy, c1y, c2y, ey);
          if (cy - ph / 2 < 12) continue;
          const box = {
            left: cx - pw / 2 - 4,
            right: cx + pw / 2 + 4,
            top: cy - ph / 2 - 3,
            bottom: cy + ph / 2 + 3,
          };
          if (!occupiedBoxes.some((ob) => boxIntersects(box, ob))) {
            occupiedBoxes.push(box);
            return { lx: cx, ly: cy };
          }
        }
        const midX = cubicPt(0.5, sx, c1x, c2x, ex);
        const midY = cubicPt(0.5, sy, c1y, c2y, ey);
        const freeY = placeFreePill(midX, midY, pw, ph);
        return { lx: midX, ly: freeY };
      };

      const pairCount = {};
      let maxRenderedBottom = baseHeight;
      const edgeEls = [];

      // Pre-classify colSpan >= 2 bypass links into top vs bottom concentric lanes
      const validLinks = (snapshot?.links || [])
        .map((lnk, idx) => ({ lnk, idx }))
        .filter(({ lnk }) => coords[lnk.source] && coords[lnk.target] && lnk.source !== lnk.target);

      const topBypassItems = [];
      const botBypassItems = [];
      const bypassLaneAssign = {};
      validLinks.forEach(({ lnk, idx }) => {
        const u = lnk.target;
        const v = lnk.source;
        const colSpan = Math.abs((layer[v] ?? 0) - (layer[u] ?? 0));
        if (colSpan < 2) return;
        const cp = colPosMap[u] || { rowIdx: 0, colLen: 1 };
        const mid = (cp.colLen - 1) / 2;
        if (cp.rowIdx < mid - 0.01) {
          topBypassItems.push({ idx, colSpan });
        } else if (cp.rowIdx > mid + 0.01) {
          botBypassItems.push({ idx, colSpan });
        } else if (topBypassItems.length <= botBypassItems.length) {
          topBypassItems.push({ idx, colSpan });
        } else {
          botBypassItems.push({ idx, colSpan });
        }
      });
      // Outer top arch gets longest colSpan (smallest laneIdx => highest Y), inner gets shorter span
      topBypassItems.sort((a, b) => b.colSpan - a.colSpan || a.idx - b.idx);
      topBypassItems.forEach((it, laneIdx) => {
        bypassLaneAssign[it.idx] = { useTop: true, laneIdx };
      });
      // Inner bottom arch gets shorter colSpan (laneIdx 0), outer gets longest span (below it)
      botBypassItems.sort((a, b) => a.colSpan - b.colSpan || a.idx - b.idx);
      botBypassItems.forEach((it, laneIdx) => {
        bypassLaneAssign[it.idx] = { useTop: false, laneIdx };
      });

      validLinks.forEach(({ lnk, idx }) => {
        const src = lnk.source;
        const dst = lnk.target;
        const u = dst;
        const v = src;
        const p1 = coords[u];
        const p2 = coords[v];
        const colSpan = Math.abs((layer[v] ?? 0) - (layer[u] ?? 0));
        const pKey = u < v ? `${u}:${v}` : `${v}:${u}`;
        const k = pairCount[pKey] || 0;
        pairCount[pKey] = k + 1;
        const rawLbl = String(lnk.display_label || lnk.field || "");
        const srcOtObj = (snapshot?.object_types || []).find((o) => o.name === u);
        const dstOtObj = (snapshot?.object_types || []).find((o) => o.name === v);
        // Since the visual arrow flows upstream (target u) -> downstream (source v),
        // flip child-to-parent possessive/redundant labels (like 「所属车主」 or 「客户」) into natural left-to-right 「关联车辆」
        const lbl =
          dstOtObj?.display_label &&
          (/^所属/.test(rawLbl) ||
            (srcOtObj?.display_label && rawLbl === srcOtObj.display_label))
            ? `关联${dstOtObj.display_label}`
            : rawLbl;
        const pillW = Math.max(52, measureSvgTextPx(lbl, 11) + 22);
        const pillH = 21;

        let dAttr = "";
        let lx = 0;
        let ly = 0;

        if (colSpan >= 2) {
          // Concentric outer/inner arches with exact inverse-Bezier curve-pinned pills
          const sign = p2.x >= p1.x ? 1 : -1;
          const assign = bypassLaneAssign[idx] || { useTop: true, laneIdx: 0 };
          const { useTop, laneIdx } = assign;
          const laneY = useTop
            ? topBypassStartY + laneIdx * 34
            : botBypassStartY + laneIdx * 38;
          const cpU = colPosMap[u] || { rowIdx: 0, colLen: 1 };
          const cpV = colPosMap[v] || { rowIdx: 0, colLen: 1 };
          const uBlockedEdge = useTop ? cpU.rowIdx > 0 : cpU.rowIdx < cpU.colLen - 1;
          const vBlockedEdge = useTop ? cpV.rowIdx > 0 : cpV.rowIdx < cpV.colLen - 1;
          // Stagger port X slightly by laneIdx so multiple concentric arches on the same node leave/arrive cleanly without tangling
          const portSpread = Math.max(8, Math.min(boxW / 2 - 18, 44 - laneIdx * 16));
          const sx = uBlockedEdge
            ? p1.x + sign * (boxW / 2)
            : p1.x + sign * portSpread;
          const sy = uBlockedEdge
            ? p1.y + (useTop ? -14 : 14)
            : p1.y + (useTop ? -boxH / 2 : boxH / 2);
          const ex = vBlockedEdge
            ? p2.x - sign * (boxW / 2 + 4)
            : p2.x - sign * portSpread;
          const ey = vBlockedEdge
            ? p2.y + (useTop ? -14 : 14)
            : p2.y + (useTop ? -(boxH / 2 + 2) : boxH / 2 + 2);
          const c1x = sx + (ex - sx) * 0.18;
          const c2x = ex - (ex - sx) * 0.18;
          // Exact inverse cubic Bezier: y(0.5) = 0.125*(sy+ey) + 0.75*ctrlY == laneY
          const ctrlY = (laneY - 0.125 * (sy + ey)) / 0.75;
          dAttr = `M ${sx} ${sy} C ${c1x} ${ctrlY}, ${c2x} ${ctrlY}, ${ex} ${ey}`;
          if (lbl) {
            const placed = placePillOnCubic(sx, sy, c1x, ctrlY, c2x, ctrlY, ex, ey, pillW, pillH);
            lx = placed.lx;
            ly = placed.ly;
          } else {
            lx = (sx + ex) / 2;
            ly = laneY;
          }
        } else if (Math.abs(p2.x - p1.x) > 36) {
          const sign = p2.x > p1.x ? 1 : -1;
          const yOff = k > 0 ? (k % 2 === 1 ? -1 : 1) * Math.ceil(k / 2) * 16 : 0;
          const sx = p1.x + sign * (boxW / 2);
          const sy = p1.y + yOff;
          const ex = p2.x - sign * (boxW / 2 + 4);
          const ey = p2.y + yOff;
          const bend = Math.max(44, Math.abs(ex - sx) * 0.42);
          const c1x = sx + sign * bend;
          const c2x = ex - sign * bend;
          dAttr = `M ${sx} ${sy} C ${c1x} ${sy}, ${c2x} ${ey}, ${ex} ${ey}`;
          if (lbl) {
            const placed = placePillOnCubic(
              sx,
              sy,
              c1x,
              sy,
              c2x,
              ey,
              ex,
              ey,
              pillW,
              pillH,
              [0.5, 0.38, 0.62, 0.30, 0.70]
            );
            lx = placed.lx;
            ly = placed.ly;
          } else {
            lx = (sx + ex) / 2;
            ly = (sy + ey) / 2;
          }
        } else {
          // Same-column vertical edge: route cleanly to the right of the column node boxes
          const dirY = p2.y >= p1.y ? 1 : -1;
          const sx = p1.x + boxW / 2;
          const sy = p1.y + dirY * 10;
          const ex = p2.x + boxW / 2 + 4;
          const ey = p2.y - dirY * 10;
          const outX = Math.max(p1.x, p2.x) + boxW / 2 + 46;
          dAttr = `M ${sx} ${sy} C ${outX} ${sy}, ${outX} ${ey}, ${ex} ${ey}`;
          lx = outX - 6;
          ly = lbl ? placeFreePill(lx, (sy + ey) / 2, pillW, pillH) : (sy + ey) / 2;
        }

        if (ly + pillH / 2 + 16 > maxRenderedBottom) {
          maxRenderedBottom = Math.ceil(ly + pillH / 2 + 16);
        }

        const active = selectedOt && (selectedOt === src || selectedOt === dst);
        edgeEls.push(
          jsxs(
            "g",
            {
              style: { opacity: selectedOt && !active ? 0.32 : 1 },
              children: [
                jsx("path", {
                  d: dAttr,
                  fill: "none",
                  stroke: active ? "#2563eb" : "#94a3b8",
                  strokeWidth: active ? 2.2 : 1.6,
                  markerEnd: active ? "url(#oo-arr-act)" : "url(#oo-arr)",
                }),
                lbl
                  ? jsxs(Fragment, {
                      children: [
                        jsx("rect", {
                          x: lx - pillW / 2,
                          y: ly - 10.5,
                          width: pillW,
                          height: pillH,
                          rx: 10.5,
                          fill: active ? "#eff6ff" : "#ffffff",
                          fillOpacity: 0.98,
                          stroke: active ? "#2563eb" : "#cbd5e1",
                          strokeWidth: active ? 1.5 : 1,
                        }),
                        jsx("text", {
                          x: lx,
                          y: ly + 3.8,
                          textAnchor: "middle",
                          fontSize: "11",
                          fontWeight: active ? "700" : "600",
                          fill: active ? "#1d4ed8" : "#334155",
                          children: lbl,
                        }),
                      ],
                    })
                  : null,
              ],
            },
            `edge-${idx}`
          )
        );
      });

      const height = Math.max(baseHeight, maxRenderedBottom);

      const nodeEls = nodes.map((ot) => {
        const pt = coords[ot.name];
        const isSel = selectedOt === ot.name;
        const stCnt = Object.keys(ot.transitions || {}).length;
        const transEdgeCnt = Object.values(ot.transitions || {}).reduce(
          (acc, arr) => acc + (Array.isArray(arr) ? arr.length : 0),
          0
        );
        const fldCnt = (ot.fields || []).length;
        const otCol = layer[ot.name] ?? 0;
        const isSmallResourceState = otCol === 0 && stCnt <= 3 && transEdgeCnt <= 4;
        const sub =
          stCnt >= 2
            ? isSmallResourceState
              ? `资源状态 · ${stCnt}个状态 · ${fldCnt}项字段`
              : `业务流程 · ${stCnt}个状态 · ${fldCnt}项字段`
            : otCol === 0
              ? `基础档案 · ${fldCnt}项字段`
              : otCol >= numCols - 1 && numCols >= 3
                ? `衍生记录 · ${fldCnt}项字段`
                : `关联记录 · ${fldCnt}项字段`;
        return jsxs(
          "g",
          {
            "data-oo-domain-node": ot.name,
            style: { cursor: "pointer" },
            onClick: () => onSelectOt(isSel ? "" : ot.name),
            children: [
              jsx("rect", {
                x: pt.x - boxW / 2,
                y: pt.y - boxH / 2,
                width: boxW,
                height: boxH,
                rx: 12,
                fill: isSel ? "#eff6ff" : "#ffffff",
                stroke: isSel ? "#2563eb" : "#cbd5e1",
                strokeWidth: isSel ? 2.5 : 1.5,
              }),
              jsx("text", {
                x: pt.x,
                y: pt.y - 4,
                textAnchor: "middle",
                fontSize: "13",
                fontWeight: "700",
                fill: "#0f172a",
                children: ot.display_label || ot.name,
              }),
              jsx("text", {
                x: pt.x,
                y: pt.y + 15,
                textAnchor: "middle",
                fontSize: "11",
                fill: "#64748b",
                children: sub,
              }),
            ],
          },
          ot.name
        );
      });

      return jsxs("svg", {
        viewBox: `0 0 ${width} ${height}`,
        width: `${Math.round(width * scale)}`,
        height: `${Math.round(height * scale)}`,
        style:
          scale === 1
            ? { display: "block", margin: "0 auto", maxWidth: "100%", height: "auto" }
            : { display: "block", margin: "0 auto" },
        role: "img",
        "aria-label": "业务对象关系图",
        children: [
          jsxs("defs", {
            children: [
              jsx("marker", {
                id: "oo-arr",
                viewBox: "0 0 10 10",
                refX: "8.5",
                refY: "5",
                markerWidth: "6",
                markerHeight: "6",
                orient: "auto-start-reverse",
                children: jsx("path", { d: "M 0 1.2 L 9.5 5 L 0 8.8 z", fill: "#64748b" }),
              }),
              jsx("marker", {
                id: "oo-arr-act",
                viewBox: "0 0 10 10",
                refX: "8.5",
                refY: "5",
                markerWidth: "6",
                markerHeight: "6",
                orient: "auto-start-reverse",
                children: jsx("path", { d: "M 0 1.2 L 9.5 5 L 0 8.8 z", fill: "#2563eb" }),
              }),
            ],
          }),
          ...colHeaders,
          ...edgeEls,
          ...nodeEls,
        ],
      });
    }

    function StateFlowSvg({
      ot,
      actions,
      statusLabels,
      selectedAction,
      onSelectAction,
      scale = 1,
      showAbortEdges = true,
    }) {
      const trans = ot?.transitions || {};
      const inits = new Set(ot?.initial_statuses || []);
      const terms = new Set(ot?.terminal_statuses || []);
      const allRawStates = [];
      for (const s of ot?.initial_statuses || []) {
        if (!allRawStates.includes(s)) allRawStates.push(s);
      }
      for (const [src, dsts] of Object.entries(trans)) {
        if (!allRawStates.includes(src)) allRawStates.push(src);
        for (const dst of dsts || []) {
          if (!allRawStates.includes(dst)) allRawStates.push(dst);
        }
      }
      const isAbortState = (s) => {
        const lbl = String((statusLabels && statusLabels[s]) || s);
        const noOut = (trans[s] || []).length === 0;
        return (
          noOut &&
          /(取消|驳回|作废|拒绝|报废|终止|放弃|关闭|流失|撤回|撤单|退单|失败|失效|超时|cancel|reject|void|abort|abandon|close|fail|withdraw|expire)/i.test(
            lbl
          )
        );
      };
      const isNormalTerminal = (s) => (trans[s] || []).length === 0 && !isAbortState(s);
      // Order states by DAG longest-path topological depth (excluding abort edges & rework back-edges)
      // so branching flows (e.g. 已报价 -> 待审批 -> 已批准 -> 维修中 vs 已报价 -> 维修中) always stay left-to-right!
      const bfsDepth = {};
      const bfsQ = [];
      for (const s of ot?.initial_statuses || []) {
        bfsDepth[s] = 0;
        bfsQ.push(s);
      }
      while (bfsQ.length > 0) {
        const cur = bfsQ.shift();
        const d = bfsDepth[cur] ?? 0;
        for (const nxt of trans[cur] || []) {
          if (isAbortState(nxt)) continue;
          if (bfsDepth[nxt] === undefined) {
            bfsDepth[nxt] = d + 1;
            bfsQ.push(nxt);
          }
        }
      }
      const canReachNonAbort = (start, target) => {
        if (start === target) return true;
        const seen = new Set([start]);
        const q = [start];
        while (q.length > 0) {
          const cur = q.shift();
          for (const nxt of trans[cur] || []) {
            if (isAbortState(nxt)) continue;
            if (nxt === target) return true;
            if (!seen.has(nxt)) {
              seen.add(nxt);
              q.push(nxt);
            }
          }
        }
        return false;
      };
      const nonAbortStates = allRawStates.filter((s) => !isAbortState(s));
      const dagOut = {};
      const dagInDeg = {};
      for (const s of nonAbortStates) {
        dagOut[s] = [];
        dagInDeg[s] = 0;
      }
      for (const src of nonAbortStates) {
        for (const dst of trans[src] || []) {
          if (src === dst || isAbortState(dst) || dagOut[dst] === undefined) continue;
          // Exclude genuine rework/reject cycle back-edges (dst can reach src and dst is closer to start)
          const dSrc = bfsDepth[src] ?? 99;
          const dDst = bfsDepth[dst] ?? 99;
          const isMutualSameDepth =
            dDst === dSrc &&
            (trans[dst] || []).includes(src) &&
            allRawStates.indexOf(dst) < allRawStates.indexOf(src);
          if ((dDst < dSrc && canReachNonAbort(dst, src)) || isMutualSameDepth) continue;
          if (!dagOut[src].includes(dst)) {
            dagOut[src].push(dst);
            dagInDeg[dst] += 1;
          }
        }
      }
      const depthMap = {};
      const topoQ = [];
      for (const s of nonAbortStates) {
        if (dagInDeg[s] === 0) {
          depthMap[s] = inits.has(s) ? 0 : bfsDepth[s] ?? 0;
          topoQ.push(s);
        }
      }
      while (topoQ.length > 0) {
        const u = topoQ.shift();
        const du = depthMap[u] ?? 0;
        for (const v of dagOut[u] || []) {
          if (depthMap[v] === undefined || du + 1 > depthMap[v]) {
            depthMap[v] = du + 1;
          }
          dagInDeg[v] -= 1;
          if (dagInDeg[v] === 0) topoQ.push(v);
        }
      }
      for (const s of nonAbortStates) {
        if (depthMap[s] === undefined) depthMap[s] = bfsDepth[s] ?? 99;
      }
      const isReworkSideState = (s) =>
        !inits.has(s) &&
        !isNormalTerminal(s) &&
        !isAbortState(s) &&
        Array.isArray(dagOut[s]) &&
        dagOut[s].length === 0;
      const sortedAllStates = [...allRawStates].sort((a, b) => {
        const rank = (s) =>
          inits.has(s)
            ? 0
            : isAbortState(s)
              ? 4
              : isReworkSideState(s)
                ? 3
                : isNormalTerminal(s)
                  ? 2
                  : 1;
        const ra = rank(a);
        const rb = rank(b);
        if (ra !== rb) return ra - rb;
        const da = depthMap[a] ?? 99;
        const db = depthMap[b] ?? 99;
        if (da !== db) return da - db;
        return allRawStates.indexOf(a) - allRawStates.indexOf(b);
      });
      const states = showAbortEdges
        ? sortedAllStates
        : sortedAllStates.filter((s) => !isAbortState(s));
      if (states.length === 0) {
        return jsx("div", {
          style: { padding: "18px", color: "#64748b" },
          children: `业务对象「${ot?.display_label || ""}」暂未设置流转状态。`,
        });
      }

      const otActions = (actions || []).filter((a) => a.primary_object_type === ot.name);
      const createActs = otActions.filter((a) => a.action_kind === "create");
      const transActs = otActions.filter((a) => a.action_kind === "transition");

      // Group transition actions by (from, to) so parallel actions render distinct non-overlapping curves!
      const pairGroups = {};
      for (const ta of transActs) {
        const toSt = ta.to_status;
        for (const fromSt of ta.from_statuses || []) {
          const k = `${fromSt}=>${toSt}`;
          if (!pairGroups[k]) pairGroups[k] = [];
          pairGroups[k].push(ta);
        }
      }
      // Also project cross-object `transition_linked` effects targeting this object type
      // so states advanced via linked objects (e.g. Quote -> Order) NEVER appear as disconnected islands!
      for (const otherAct of actions || []) {
        if (!otherAct || otherAct.primary_object_type === ot.name || otherAct.action_kind === "work_item") {
          continue;
        }
        for (const eff of otherAct.linked_effects || []) {
          if (eff.kind !== "transition_linked" || eff.target_object_type !== ot.name || !eff.to_status) {
            continue;
          }
          const toSt = eff.to_status;
          const candidateFroms =
            Array.isArray(eff.allowed_from_statuses) && eff.allowed_from_statuses.length > 0
              ? eff.allowed_from_statuses
              : Object.entries(trans)
                  .filter(([, dsts]) => Array.isArray(dsts) && dsts.includes(toSt))
                  .map(([src]) => src);
          for (const fromSt of candidateFroms) {
            if (!fromSt || fromSt === toSt) continue;
            const k = `${fromSt}=>${toSt}`;
            if (!pairGroups[k]) pairGroups[k] = [];
            if (!pairGroups[k].some((x) => x.name === otherAct.name)) {
              pairGroups[k].push({ ...otherAct, _isLinkedDrive: true });
            }
          }
        }
      }
      // Include raw FSM edges for passive objects (no direct/linked actions) OR any edge bridging an otherwise isolated state
      const connectedStates = new Set();
      Object.keys(pairGroups).forEach((k) => {
        const [s, d] = k.split("=>");
        if (s) connectedStates.add(s);
        if (d) connectedStates.add(d);
      });
      const hasAnyExplicitEdge = Object.keys(pairGroups).length > 0;
      for (const [src, dsts] of Object.entries(trans)) {
        for (const dst of dsts || []) {
          const k = `${src}=>${dst}`;
          if (pairGroups[k]) continue;
          const bridgesIsland =
            !hasAnyExplicitEdge || (!isAbortState(dst) && (!connectedStates.has(src) || !connectedStates.has(dst)));
          if (bridgesIsland) {
            pairGroups[k] = [{ name: "", display_label: "", allowed_role_labels: [], guards: [] }];
          }
        }
      }

      const stateIdxMap = {};
      const stateHalfWMap = {};
      states.forEach((st, idx) => {
        stateIdxMap[st] = idx;
        const stZh = (statusLabels && statusLabels[st]) || st;
        stateHalfWMap[st] = Math.max(52, Math.ceil((measureSvgTextPx(stZh, 12.5) + 32) / 2));
      });

      const formatEdgeBadge = (act) => {
        const cleanRoles = (act.allowed_role_labels || []).filter((r) => r && r !== "系统管理员");
        const rolesTxt = cleanRoles.slice(0, 2).join("/");
        const guardsArr = act.guards || [];
        const fullGuardTxt = guardsArr.map((g) => `🔒${g.summary_zh || g.kind}`).join("；");
        const fullLinkTxt = (act.linked_effects || []).map(fmtLinkedEffect).join("；");
        if (act._isLinkedDrive) {
          const badgeText = `🔗 ${act.display_label || "联动推进"}（联动）`;
          const fullTitle = [`跨对象联动推进`, act.primary_object_label, act.display_label, rolesTxt, fullGuardTxt]
            .filter(Boolean)
            .join(" · ");
          const pillW = Math.max(82, measureSvgTextPx(badgeText, 11) + 22);
          return { badgeText, fullTitle, pillW };
        }
        const iconTags = `${guardsArr.length ? " 🔒" : ""}${act.linked_effects?.length ? " 🔗" : ""}`;
        const shortRole =
          cleanRoles.length === 1
            ? ` · ${cleanRoles[0]}`
            : cleanRoles.length === 2
              ? ` · ${cleanRoles.join("/")}`
              : cleanRoles.length > 2
                ? ` · ${cleanRoles[0]}等`
                : "";
        const badgeText = `${act.display_label || "流转"}${shortRole}${iconTags}`;
        const fullTitle = [act.display_label, rolesTxt, fullGuardTxt, fullLinkTxt]
          .filter(Boolean)
          .join(" · ");
        const pillW = Math.max(72, measureSvgTextPx(badgeText, 11) + 22);
        return { badgeText, fullTitle, pillW };
      };

      const twoRows = states.length > 5;
      const row1Len = twoRows ? Math.ceil(states.length / 2) : states.length;
      const maxCols = row1Len;
      const rowOfIdx = (idx) => (twoRows && idx >= row1Len ? 1 : 0);

      const maxParallel = Math.max(1, ...Object.values(pairGroups).map((g) => g.length));
      let skipUpCount = 0;
      let row1SkipDownCount = 0;
      let skipDownCount = 0;
      let crossRowEdgeCount = 0;
      const adjMaxPillWBySrcIdx = {};
      let maxAdjPillW = 0;

      // Pre-group abort edges into clean converging outer buses (top-right for Row 1 -> Abort, bottom for Row 2/1-row -> Abort)
      const topAbortBusMap = {};
      const botAbortBusMap = {};
      Object.entries(pairGroups).forEach(([pairKey, groupList]) => {
        const [src, dst] = pairKey.split("=>");
        const sIdx = stateIdxMap[src];
        const dIdx = stateIdxMap[dst];
        if (sIdx === undefined || dIdx === undefined) return;
        const groupMaxW = Math.max(...groupList.map((a) => formatEdgeBadge(a).pillW));
        const sRow = rowOfIdx(sIdx);
        const dRow = rowOfIdx(dIdx);
        if (isAbortState(dst)) {
          groupList.forEach((act) => {
            const busKey = `${act.name || "__raw__"}=>${dst}`;
            if (twoRows && sRow === 0) {
              if (!topAbortBusMap[busKey]) {
                topAbortBusMap[busKey] = { key: busKey, act, dst, srcs: [] };
              }
              if (!topAbortBusMap[busKey].srcs.includes(src)) {
                topAbortBusMap[busKey].srcs.push(src);
              }
            } else {
              if (!botAbortBusMap[busKey]) {
                botAbortBusMap[busKey] = { key: busKey, act, dst, srcs: [] };
              }
              if (!botAbortBusMap[busKey].srcs.includes(src)) {
                botAbortBusMap[busKey].srcs.push(src);
              }
            }
          });
        } else if (sRow === dRow && dIdx === sIdx + 1) {
          adjMaxPillWBySrcIdx[sIdx] = Math.max(adjMaxPillWBySrcIdx[sIdx] || 0, groupMaxW);
          if (groupMaxW > maxAdjPillW) maxAdjPillW = groupMaxW;
        } else if (sRow !== dRow) {
          crossRowEdgeCount += groupList.length;
        } else {
          // Same-row skip/rework: in 2-row layouts, Row 1 ALWAYS arches UP (open sky) and Row 2 ALWAYS arches DOWN!
          if (twoRows) {
            if (sRow === 0) skipUpCount += groupList.length;
            else skipDownCount += groupList.length;
          } else if (dIdx >= sIdx) {
            skipUpCount += groupList.length;
          } else {
            skipDownCount += groupList.length;
          }
        }
      });

      const topAbortGroups = showAbortEdges ? Object.values(topAbortBusMap) : [];
      const botAbortGroups = showAbortEdges ? Object.values(botAbortBusMap) : [];

      const maxNodeW = Math.max(104, ...Object.values(stateHalfWMap).map((hw) => hw * 2));
      let stepX = Math.max(216, maxNodeW + 108, Math.min(284, maxAdjPillW + 34));
      for (let i = 0; i < states.length - 2; i++) {
        if (twoRows && (i === row1Len - 1 || i + 1 === row1Len - 1)) continue;
        const w1 = Math.min(240, adjMaxPillWBySrcIdx[i] || 0);
        const w2 = Math.min(240, adjMaxPillWBySrcIdx[i + 1] || 0);
        if (w1 > 0 && w2 > 0) {
          stepX = Math.max(stepX, Math.min(292, Math.ceil((w1 + w2) / 2 + 28)));
        }
      }

      const firstHalfW = states[0] ? stateHalfWMap[states[0]] : 52;
      const lastHalfW = states[states.length - 1] ? stateHalfWMap[states[states.length - 1]] : 52;
      const createLabelW =
        createActs.length > 0
          ? measureSvgTextPx(`✦ ${createActs[0].display_label || ""}`, 11) + 28
          : 0;
      const startX =
        createActs.length > 0
          ? Math.max(152, createLabelW + firstHalfW + 26, firstHalfW + 26)
          : Math.max(90, firstHalfW + 26);

      // Compute rightmost node right edge across both rows to place the clean outer-right return corridor
      let rightmostNodeEdge = startX + (maxCols - 1) * stepX + lastHalfW;
      states.forEach((st, idx) => {
        const col = twoRows && idx >= row1Len ? idx - row1Len : idx;
        const edge = startX + col * stepX + (stateHalfWMap[st] || 52);
        if (edge > rightmostNodeEdge) rightmostNodeEdge = edge;
      });
      const rightOuterBaseX = rightmostNodeEdge + 34;
      const rightPad =
        topAbortGroups.length > 0
          ? Math.max(108, rightmostNodeEdge - (startX + (maxCols - 1) * stepX) + 56 + topAbortGroups.length * 18)
          : Math.max(108, lastHalfW + 32);
      const baseW = Math.max(
        620,
        startX + (maxCols - 1) * stepX + rightPad,
        topAbortGroups.length > 0 ? rightOuterBaseX + topAbortGroups.length * 18 + 26 : 0
      );

      const maxUpperAdjTier = Math.floor((maxParallel - 1) / 2);
      const maxLowerAdjTier = maxParallel >= 2 ? Math.floor((maxParallel - 2) / 2) : -1;
      const maxUpperAdjOffset = 38 + maxUpperAdjTier * 30;
      const maxLowerAdjOffset = maxLowerAdjTier >= 0 ? 38 + maxLowerAdjTier * 30 : 22;
      const skipUpBaseOffset = maxUpperAdjOffset + 74;
      const skipDownBaseOffset = twoRows
        ? Math.max(82, maxLowerAdjOffset + 48)
        : maxLowerAdjTier >= 0
          ? maxLowerAdjOffset + 68
          : 62;

      // Strict 3-corridor vertical hierarchy above Row 1:
      // Corridor C (topAbortBus at y=20) -> Corridor B (skipUp arches) -> Corridor A (adjacent pills at row1Y-38) -> Row 1
      const topBusStartY = 20;
      const topBusStepY = 32;
      const topBusBottomY =
        topAbortGroups.length > 0 ? topBusStartY + (topAbortGroups.length - 1) * topBusStepY : 0;
      const maxSkipUpAboveRow1 =
        skipUpCount > 0 ? skipUpBaseOffset + Math.min(skipUpCount - 1, 2) * 40 : maxUpperAdjOffset;
      const topBusNeededRow1Y =
        topAbortGroups.length > 0 ? topBusBottomY + 52 + maxSkipUpAboveRow1 : 0;
      // Place bottom abort buses strictly BELOW all Row 2 skip/rework curves so they never collide!
      const botSkipMaxY =
        skipDownCount > 0 ? skipDownBaseOffset + Math.min(skipDownCount, 3) * 38 : maxLowerAdjOffset;
      const botBusOffset = Math.max(84, botSkipMaxY + 26);
      const botBusExtra =
        botAbortGroups.length > 0 ? botBusOffset + (botAbortGroups.length - 1) * 30 + 28 : 0;
      const maxBotOffset = Math.max(
        botSkipMaxY,
        botBusExtra,
        twoRows ? 68 : 44
      );

      const row1Y = Math.max(92, maxSkipUpAboveRow1 + 26, topBusNeededRow1Y);
      const rowGapY = twoRows
        ? Math.max(198, 162 + crossRowEdgeCount * 32)
        : 178;
      const row2Y = row1Y + rowGapY;
      const svgH = twoRows
        ? Math.max(360, row2Y + maxBotOffset + 24)
        : Math.max(182, row1Y + maxBotOffset + 24);
      const pos = {};
      const placedPills = [];
      states.forEach((st, idx) => {
        if (!twoRows) {
          pos[st] = { x: startX + idx * stepX, y: row1Y, row: 0, col: idx };
        } else if (idx < row1Len) {
          pos[st] = { x: startX + idx * stepX, y: row1Y, row: 0, col: idx };
        } else {
          const col2 = idx - row1Len;
          pos[st] = { x: startX + col2 * stepX, y: row2Y, row: 1, col: col2 };
        }
        // Pre-seed every state node as an obstacle so no edge label pill can ever cover a state box
        const hw = stateHalfWMap[st] || 52;
        placedPills.push({ x: pos[st].x, y: pos[st].y, w: hw * 2 + 10, h: 38 });
      });

      const edgePathEls = [];
      const edgePillEls = [];
      // Entry arrow for create action
      if (createActs.length > 0 && states[0]) {
        const p0 = pos[states[0]];
        const ca = createActs[0];
        const isAct = selectedAction === ca.name;
        edgePathEls.push(
          jsxs(
            "g",
            {
              style: { cursor: "pointer" },
              onClick: () => onSelectAction(isAct ? "" : ca.name),
              children: [
                jsx("line", {
                  x1: 24,
                  y1: p0.y,
                  x2: p0.x - firstHalfW - 4,
                  y2: p0.y,
                  stroke: "#16a34a",
                  strokeWidth: 2,
                  markerEnd: "url(#oo-fsm-green)",
                }),
                jsx("circle", { cx: 20, cy: p0.y, r: 5, fill: "#16a34a" }),
                jsx("text", {
                  x: (24 + p0.x - firstHalfW - 4) / 2,
                  y: p0.y - 20,
                  textAnchor: "middle",
                  fontSize: "11",
                  fontWeight: "600",
                  fill: "#15803d",
                  children: `✦ ${ca.display_label}`,
                }),
              ],
            },
            "create-entry"
          )
        );
      }

      let curSkipUpIdx = 0;
      let curSkipDownIdx = 0;
      let curGapLaneIdx = 0;
      const placePill2D = (idealX, idealY, pw, ph, minY = 16, maxY = svgH - 16) => {
        const minX = Math.min(baseW / 2, pw / 2 + 8);
        const maxX = Math.max(baseW / 2, baseW - pw / 2 - 8);
        const clampX = (x) => Math.max(minX, Math.min(maxX, x));
        const clampY = (y) => Math.max(minY, Math.min(maxY, y));
        const collides = (cx, cy) =>
          placedPills.some(
            (b) => Math.abs(b.x - cx) < (b.w + pw) / 2 + 10 && Math.abs(b.y - cy) < (b.h + ph) / 2 + 6
          );
        const dyList = [0, -26, 26, -52, 52, -78, 78, -104, 104];
        const dxList = [0, -72, 72, -144, 144, -216, 216];
        for (const dx of dxList) {
          const cx = clampX(idealX + dx);
          for (const dy of dyList) {
            const cy = clampY(idealY + dy);
            if (!collides(cx, cy)) {
              placedPills.push({ x: cx, y: cy, w: pw, h: ph });
              return { x: cx, y: cy };
            }
          }
        }
        const fx = clampX(idealX);
        const fy = clampY(idealY);
        placedPills.push({ x: fx, y: fy, w: pw, h: ph });
        return { x: fx, y: fy };
      };
      const clampLabelY = (lx, idealY, pw, ph) => placePill2D(lx, idealY, pw, ph).y;

      const pushEdgePill = (key, act, labelX, labelY, pillW, pillH, badgeText, fullTitle, isSel, isBackEdge = false) => {
        if (!act?.name) return;
        const isLinkedDrive = Boolean(act._isLinkedDrive);
        const pillFill = isBackEdge
          ? isSel
            ? "#ffedd5"
            : "#fff7ed"
          : isLinkedDrive
            ? isSel
              ? "#ccfbf1"
              : "#f0fdfa"
            : isSel
              ? "#eff6ff"
              : "#ffffff";
        const pillStroke = isBackEdge
          ? isSel
            ? "#c2410c"
            : "#fb923c"
          : isLinkedDrive
            ? isSel
              ? "#0f766e"
              : "#5eead4"
            : isSel
              ? "#2563eb"
              : act.guards?.length
                ? "#fcd34d"
                : "#cbd5e1";
        const pillTextCol = isBackEdge
          ? isSel
            ? "#9a3412"
            : "#c2410c"
          : isLinkedDrive
            ? "#0f766e"
            : isSel
              ? "#1d4ed8"
              : "#1e293b";
        const pillOpacity = selectedAction && !isSel ? 0.24 : 1;
        edgePillEls.push(
          jsxs(
            "g",
            {
              "data-oo-fsm-action": act.name || undefined,
              style: { cursor: "pointer", opacity: pillOpacity },
              onClick: () => onSelectAction(isSel ? "" : act.name),
              children: [
                fullTitle ? jsx("title", { children: fullTitle }) : null,
                jsx("rect", {
                  x: labelX - pillW / 2,
                  y: labelY - pillH / 2,
                  width: pillW,
                  height: pillH,
                  rx: pillH / 2,
                  fill: pillFill,
                  stroke: pillStroke,
                  strokeWidth: isSel ? 1.6 : 1,
                }),
                jsx("text", {
                  x: labelX,
                  y: labelY + 3.8,
                  textAnchor: "middle",
                  fontSize: "11",
                  fontWeight: "600",
                  fill: pillTextCol,
                  children: badgeText,
                }),
              ],
            },
            key
          )
        );
      };

      const sampleCubicPts = (x0, y0, c1x, c1y, c2x, c2y, x1, y1, steps = 32) => {
        const pts = [];
        for (let i = 0; i <= steps; i++) {
          const t = i / steps;
          const u = 1 - t;
          const uu = u * u;
          const tt = t * t;
          const x = uu * u * x0 + 3 * uu * t * c1x + 3 * u * tt * c2x + tt * t * x1;
          const y = uu * u * y0 + 3 * uu * t * c1y + 3 * u * tt * c2y + tt * t * y1;
          pts.push({ t, x, y });
        }
        return pts;
      };
      const pendingCrossRowPills = [];

      // Sort non-abort pairGroups so adjacent-forward edges claim their exact close pill slots FIRST,
      // then wrap edges, then any other skip/loop edges (abort edges are rendered via clean outer buses below)
      const nonAbortPairs = Object.entries(pairGroups)
        .filter(([pairKey]) => {
          const [src, dst] = pairKey.split("=>");
          return pos[src] && pos[dst] && !isAbortState(dst);
        })
        .sort(([kA], [kB]) => {
          const prio = (pairKey) => {
            const [s, d] = pairKey.split("=>");
            const pA = pos[s];
            const pB = pos[d];
            const sI = stateIdxMap[s];
            const dI = stateIdxMap[d];
            if (pA.row === pB.row && pB.x > pA.x && pB.x - pA.x <= stepX + 6) return 0;
            if (twoRows && sI === row1Len - 1 && dI === row1Len) return 1;
            return 2;
          };
          return prio(kA) - prio(kB);
        });

      nonAbortPairs.forEach(([pairKey, groupList]) => {
        const [src, dst] = pairKey.split("=>");
        const p1 = pos[src];
        const p2 = pos[dst];
        const sIdx = stateIdxMap[src];
        const dIdx = stateIdxMap[dst];
        const hw1 = stateHalfWMap[src] || 52;
        const hw2 = stateHalfWMap[dst] || 52;
        const sameRow = p1.row === p2.row;
        const isAdjacentForward =
          sameRow && p2.x > p1.x && p2.x - p1.x <= stepX + 6;
        const isWrapStep =
          twoRows && sIdx === row1Len - 1 && dIdx === row1Len;

        groupList.forEach((act, gIdx) => {
          const total = groupList.length;
          const isSel = act.name && selectedAction === act.name;
          const actLblForBack = `${act.display_label || ""} ${act.name || ""}`;
          const isExplicitApproveForward =
            /(审批通过|审核通过|核准通过|批准通过|复核通过|approve)/i.test(actLblForBack) &&
            !/(驳回|拒绝|退回|不通过|reject|deny|return)/i.test(actLblForBack);
          const isBackEdge = dIdx < sIdx && !isExplicitApproveForward;
          const rawBadge = formatEdgeBadge(act);
          const badgeText =
            isBackEdge && act.name && !rawBadge.badgeText.startsWith("↩")
              ? `↩ ${rawBadge.badgeText}`
              : rawBadge.badgeText;
          const fullTitle = rawBadge.fullTitle;
          const pillW = isBackEdge ? Math.max(78, measureSvgTextPx(badgeText, 11) + 22) : rawBadge.pillW;
          const pillH = 21;
          let pathD = "";
          let labelX = (p1.x + p2.x) / 2;
          let labelY = p1.y - 30;
          let crossPts = null;

          if (total === 1 && isAdjacentForward) {
            pathD = `M ${p1.x + hw1 + 2} ${p1.y} L ${p2.x - hw2 - 5} ${p2.y}`;
            const adjIdealY = twoRows && p1.row === 1 ? p1.y + 38 : p1.y - 38;
            labelY = act.name ? clampLabelY(labelX, adjIdealY, pillW, pillH) : adjIdealY;
          } else if (isAdjacentForward) {
            const isUpper = gIdx % 2 === 0;
            const tier = Math.floor(gIdx / 2);
            const dir = isUpper ? -1 : 1;
            const labelOff = isUpper ? 35 + tier * 30 : 30 + tier * 26;
            const curvePeak = dir * (56 + tier * 44);
            const sy = p1.y + dir * 12;
            const ey = p2.y + dir * 12;
            const cy = p1.y + curvePeak;
            pathD = `M ${p1.x + hw1 - 2} ${sy} Q ${(p1.x + p2.x) / 2} ${cy} ${p2.x - hw2 - 2} ${ey}`;
            labelY = act.name ? clampLabelY(labelX, p1.y + dir * labelOff, pillW, pillH) : p1.y + dir * labelOff;
          } else if (isWrapStep) {
            const hasReverseWrap = Boolean(pairGroups[`${dst}=>${src}`]);
            const midGapY = hasReverseWrap
              ? Math.round(row1Y + rowGapY * 0.24)
              : Math.round(row1Y + rowGapY * 0.42);
            const sxWrap = hasReverseWrap ? p1.x - 18 : p1.x;
            const exWrap = hasReverseWrap ? p2.x - 14 : p2.x;
            const sy = p1.y + 19;
            const ey = p2.y - 21;
            pathD = `M ${sxWrap} ${sy} C ${sxWrap} ${midGapY}, ${exWrap} ${midGapY}, ${exWrap} ${ey}`;
            crossPts = sampleCubicPts(sxWrap, sy, sxWrap, midGapY, exWrap, midGapY, exWrap, ey);
          } else if (!sameRow) {
            const hasReversePair = Boolean(pairGroups[`${dst}=>${src}`]);
            const goingDown = p2.row > p1.row;
            const sy = p1.y + (goingDown ? 19 : -19);
            const ey = p2.y + (goingDown ? -21 : 21);
            if (hasReversePair && Math.abs(p1.x - p2.x) > stepX) {
              // Wide diagonal wrap-back pair: separate upper/lower lanes cleanly and sample curve for Pass 2 pill placement
              const xOff = goingDown ? -16 : 18;
              const sxDiag = p1.x + xOff;
              const exDiag = p2.x + xOff;
              const midGapY = goingDown
                ? Math.round(row1Y + rowGapY * 0.22)
                : Math.round(row1Y + rowGapY * 0.78);
              pathD = `M ${sxDiag} ${sy} C ${sxDiag} ${midGapY}, ${exDiag} ${midGapY}, ${exDiag} ${ey}`;
              crossPts = sampleCubicPts(sxDiag, sy, sxDiag, midGapY, exDiag, midGapY, exDiag, ey);
            } else if (hasReversePair) {
              // Near-vertical opposite-direction cross-row pair: bow cleanly into an open lens
              const bowX = goingDown ? -54 : 54;
              const midY = Math.round((sy + ey) / 2);
              const c1x = p1.x + bowX;
              const c2x = p2.x + bowX;
              pathD = `M ${p1.x} ${sy} C ${c1x} ${midY}, ${c2x} ${midY}, ${p2.x} ${ey}`;
              crossPts = sampleCubicPts(p1.x, sy, c1x, midY, c2x, midY, p2.x, ey);
            } else {
              const laneSlots = [0.32, 0.56, 0.24];
              const laneFrac = laneSlots[curGapLaneIdx++ % laneSlots.length];
              const midGapY = Math.round(row1Y + rowGapY * laneFrac);
              pathD = `M ${p1.x} ${sy} C ${p1.x} ${midGapY}, ${p2.x} ${midGapY}, ${p2.x} ${ey}`;
              crossPts = sampleCubicPts(p1.x, sy, p1.x, midGapY, p2.x, midGapY, p2.x, ey);
            }
          } else {
            // In a 2-row layout, Row 1 same-row skips/reworks ALWAYS arch UP (open sky above Row 1),
            // and Row 2 same-row skips/reworks ALWAYS arch DOWN below Row 2, keeping the middle corridor 100% clean!
            const archDir = twoRows ? (p1.row === 0 ? -1 : 1) : p2.x >= p1.x ? -1 : 1;
            const spanDir = p2.x >= p1.x ? 1 : -1;
            const slotIdx = archDir < 0 ? curSkipUpIdx++ : curSkipDownIdx++;
            const oppParallelCount = (pairGroups[`${dst}=>${src}`] || []).length;
            const extraParallelClear =
              !twoRows && archDir > 0 && oppParallelCount >= 2 ? 14 : 0;
            const labelOff =
              (archDir < 0 ? skipUpBaseOffset : skipDownBaseOffset) +
              extraParallelClear +
              (slotIdx % 3) * 40;
            const minSafeY = topAbortGroups.length > 0 ? topBusBottomY + 34 : 22;
            let laneY = Math.max(minSafeY, Math.min(svgH - 22, p1.y + archDir * labelOff));
            const spanMinX = Math.min(p1.x, p2.x) + 14;
            const spanMaxX = Math.max(p1.x, p2.x) - 14;
            // Ensure the horizontal crown of the skip/rework curve clears every already-placed pill within its X span
            for (let attempt = 0; attempt < 4; attempt++) {
              const hitsPill = placedPills.some(
                (b) =>
                  b.x + b.w / 2 > spanMinX &&
                  b.x - b.w / 2 < spanMaxX &&
                  laneY >= b.y - b.h / 2 - 12 &&
                  laneY <= b.y + b.h / 2 + 12
              );
              if (!hitsPill) break;
              const nextY = laneY + archDir * 30;
              if (nextY < minSafeY || nextY > svgH - 22) break;
              laneY = nextY;
            }
            const sxSkip = p1.x;
            const sy = p1.y + archDir * 19;
            const ey = p2.y + archDir * 19;
            // Exact inverse cubic Bezier: y(0.5) = 0.125*(sy+ey) + 0.75*ctrlY == laneY
            const ctrlY = (laneY - 0.125 * (sy + ey)) / 0.75;
            pathD = `M ${sxSkip} ${sy} C ${sxSkip + spanDir * 36} ${ctrlY}, ${
              p2.x - spanDir * 36
            } ${ctrlY}, ${p2.x} ${ey}`;
            if (act.name) {
              const placed = placePill2D(labelX, laneY, pillW, pillH);
              labelX = placed.x;
              labelY = placed.y;
            } else {
              labelY = laneY;
            }
          }

          const isLinkedDrive = Boolean(act._isLinkedDrive);
          edgePathEls.push(
            jsx(
              "path",
              {
                d: pathD,
                fill: "none",
                stroke: !act.name
                  ? "#cbd5e1"
                  : isBackEdge
                    ? isSel
                      ? "#c2410c"
                      : "#ea580c"
                    : isLinkedDrive
                      ? isSel
                        ? "#0f766e"
                        : "#0d9488"
                      : isSel
                        ? "#1d4ed8"
                        : act.guards?.length
                          ? "#d97706"
                          : "#2563eb",
                strokeWidth: !act.name ? 1.2 : isSel ? 2.6 : 1.75,
                strokeDasharray:
                  !act.name || isBackEdge || isLinkedDrive
                    ? "5 3"
                    : undefined,
                markerEnd: !act.name
                  ? "url(#oo-fsm-slate)"
                  : isBackEdge
                    ? "url(#oo-fsm-orange)"
                    : isLinkedDrive
                      ? "url(#oo-fsm-teal)"
                      : isSel
                        ? "url(#oo-fsm-blue)"
                        : act.guards?.length
                          ? "url(#oo-fsm-amber)"
                          : "url(#oo-fsm-blue)",
                style: {
                  cursor: act.name ? "pointer" : "default",
                  opacity: selectedAction && !isSel ? 0.22 : 1,
                },
                onClick: () => {
                  if (act.name) onSelectAction(isSel ? "" : act.name);
                },
              },
              `path-${pairKey}-${gIdx}`
            )
          );
          if (crossPts) {
            pendingCrossRowPills.push({
              key: `pill-${pairKey}-${gIdx}`,
              act,
              pillW,
              pillH,
              badgeText,
              fullTitle,
              isSel,
              isBackEdge,
              pts: crossPts,
            });
          } else {
            pushEdgePill(`pill-${pairKey}-${gIdx}`, act, labelX, labelY, pillW, pillH, badgeText, fullTitle, isSel, isBackEdge);
          }
        });
      });

      // Pass 2: Place cross-row pills strictly along their own curve at the t with zero/minimal crossing against OTHER curves
      if (pendingCrossRowPills.length > 0) {
        const minCrossY = row1Y + 44;
        const maxCrossY = row2Y - 44;
        pendingCrossRowPills.forEach((item, itemIdx) => {
          if (!item.act?.name) return;
          const minCx = Math.min(baseW / 2, item.pillW / 2 + 8);
          const maxCx = Math.max(baseW / 2, baseW - item.pillW / 2 - 8);
          const otherCurves = pendingCrossRowPills.filter((_, j) => j !== itemIdx);
          const candidates = item.pts.filter(
            (pt) => pt.t >= 0.16 && pt.t <= 0.84 && pt.y >= minCrossY && pt.y <= maxCrossY
          );
          const pool = candidates.length > 0 ? candidates : [item.pts[Math.floor(item.pts.length / 2)]];
          let bestPt = pool[0];
          let bestScore = Infinity;
          let bestPillHit = 1;
          for (const pt of pool) {
            const cx = Math.max(minCx, Math.min(maxCx, pt.x));
            const cy = Math.max(minCrossY, Math.min(maxCrossY, pt.y));
            const pillHit = placedPills.filter(
              (b) => Math.abs(b.x - cx) < (b.w + item.pillW) / 2 + 10 && Math.abs(b.y - cy) < (b.h + item.pillH) / 2 + 6
            ).length;
            let otherHits = 0;
            const halfW = item.pillW / 2 + 12;
            const halfH = item.pillH / 2 + 10;
            for (const oc of otherCurves) {
              for (const op of oc.pts) {
                if (op.x >= cx - halfW && op.x <= cx + halfW && op.y >= cy - halfH && op.y <= cy + halfH) {
                  otherHits += 1;
                }
              }
            }
            const score = pillHit * 1000 + otherHits * 80 + Math.abs(pt.t - 0.5) * 12;
            if (score < bestScore) {
              bestScore = score;
              bestPt = { x: cx, y: cy };
              bestPillHit = pillHit;
            }
          }
          const finalPos =
            bestPillHit === 0
              ? { x: Math.round(bestPt.x), y: Math.round(bestPt.y) }
              : placePill2D(bestPt.x, bestPt.y, item.pillW, item.pillH, minCrossY, maxCrossY);
          if (bestPillHit === 0) {
            placedPills.push({ x: finalPos.x, y: finalPos.y, w: item.pillW, h: item.pillH });
          }
          pushEdgePill(
            item.key,
            item.act,
            finalPos.x,
            finalPos.y,
            item.pillW,
            item.pillH,
            item.badgeText,
            item.fullTitle,
            item.isSel,
            item.isBackEdge
          );
        });
      }

      // Render Row 1 -> Abort converging top-right outer buses (ZERO vertical stems cross any pill!)
      const orderedTopAbortGroups = [...topAbortGroups].sort((a, b) => {
        if (b.srcs.length !== a.srcs.length) return b.srcs.length - a.srcs.length;
        const spanOf = (g) => {
          const xs = g.srcs.map((s) => pos[s]?.x ?? 0);
          return Math.max(...xs) - Math.min(...xs);
        };
        return spanOf(b) - spanOf(a);
      });
      // Compute non-overlapping vertical stub X positions when multiple abort actions share a Row 1 source state
      const topStubCountBySrc = {};
      orderedTopAbortGroups.forEach((grp) => {
        grp.srcs.forEach((s) => {
          topStubCountBySrc[s] = (topStubCountBySrc[s] || 0) + 1;
        });
      });
      const topStubCursorBySrc = {};
      const topBusMeta = orderedTopAbortGroups.map((grp, gLane) => {
        const sortedSrcs = [...grp.srcs].sort((a, b) => pos[a].x - pos[b].x);
        const stubXs = sortedSrcs.map((s) => {
          const totalOnState = topStubCountBySrc[s] || 1;
          const idxOnState = topStubCursorBySrc[s] || 0;
          topStubCursorBySrc[s] = idxOnState + 1;
          const offset = totalOnState > 1 ? (idxOnState - (totalOnState - 1) / 2) * 20 : 0;
          return pos[s].x + offset;
        });
        return {
          grp,
          gLane,
          sortedSrcs,
          stubXs,
          railY: topBusStartY + gLane * topBusStepY,
          outerX: rightOuterBaseX + gLane * 18,
        };
      });

      topBusMeta.forEach(({ grp, gLane, sortedSrcs, stubXs, railY, outerX }) => {
        const { act, dst, srcs } = grp;
        const p2 = pos[dst];
        if (!p2 || srcs.length === 0) return;
        const hw2 = stateHalfWMap[dst] || 52;
        const isSel = Boolean(act.name && selectedAction === act.name);
        const { badgeText, fullTitle, pillW } = formatEdgeBadge(act);
        const pillH = 21;
        const minSrcX = stubXs[0];
        const r = 10;
        const strokeCol = !act.name
          ? "#cbd5e1"
          : isSel
            ? "#1d4ed8"
            : "#94a3b8";
        const marker = !act.name
          ? undefined
          : isSel
            ? "url(#oo-fsm-blue)"
            : "url(#oo-fsm-slate)";

        // Vertical stubs from each Row 1 source state straight up to the shared top rail
        sortedSrcs.forEach((srcSt, sIdx) => {
          const p1 = pos[srcSt];
          const sx = stubXs[sIdx];
          const stubD = `M ${sx} ${p1.y - 19} L ${sx} ${railY + r} Q ${sx} ${railY} ${sx + r} ${railY}`;
          edgePathEls.push(
            jsx(
              "path",
              {
                d: stubD,
                fill: "none",
                stroke: strokeCol,
                strokeOpacity: isSel ? 1 : 0.65,
                strokeWidth: !act.name ? 1.2 : isSel ? 2.2 : 1.35,
                strokeDasharray: "4 3",
                style: { cursor: act.name ? "pointer" : "default" },
                onClick: () => {
                  if (act.name) onSelectAction(isSel ? "" : act.name);
                },
              },
              `top-abort-stub-${gLane}-${sIdx}`
            )
          );
        });

        // Shared horizontal top rail -> outer right corridor -> clean entry into Abort node (never crosses sibling Row 2 nodes!)
        const hasSiblingToRight = states.some(
          (st) => st !== dst && pos[st] && pos[st].row === p2.row && pos[st].x > p2.x + 10
        );
        const botReturnY = Math.min(svgH - 16, row2Y + 46 + gLane * 22);
        const trunkD = hasSiblingToRight
          ? `M ${minSrcX + r} ${railY} ` +
            `L ${outerX - 12} ${railY} ` +
            `Q ${outerX} ${railY} ${outerX} ${railY + 12} ` +
            `L ${outerX} ${botReturnY - 12} ` +
            `Q ${outerX} ${botReturnY} ${outerX - 12} ${botReturnY} ` +
            `L ${p2.x + 10} ${botReturnY} ` +
            `Q ${p2.x} ${botReturnY} ${p2.x} ${botReturnY - 10} ` +
            `L ${p2.x} ${p2.y + 22}`
          : `M ${minSrcX + r} ${railY} ` +
            `L ${outerX - 12} ${railY} ` +
            `Q ${outerX} ${railY} ${outerX} ${railY + 12} ` +
            `L ${outerX} ${p2.y - 12} ` +
            `Q ${outerX} ${p2.y} ${outerX - 12} ${p2.y} ` +
            `L ${p2.x + hw2 + 5} ${p2.y}`;
        edgePathEls.push(
          jsx(
            "path",
            {
              d: trunkD,
              fill: "none",
              stroke: strokeCol,
              strokeOpacity: isSel ? 1 : 0.65,
              strokeWidth: !act.name ? 1.2 : isSel ? 2.2 : 1.35,
              strokeDasharray: "4 3",
              markerEnd: marker,
              style: { cursor: act.name ? "pointer" : "default" },
              onClick: () => {
                if (act.name) onSelectAction(isSel ? "" : act.name);
              },
            },
            `top-abort-trunk-${gLane}`
          )
        );

        // Place pill strictly inside a stem-free horizontal interval along [minSrcX, outerX]
        const blockingXs = [];
        topBusMeta.forEach((other) => {
          if (other.gLane <= gLane) {
            other.stubXs.forEach((xVal) => {
              if (xVal > minSrcX + 4 && xVal < outerX - 4) blockingXs.push(xVal);
            });
          }
        });
        const cuts = [minSrcX, ...blockingXs.sort((a, b) => a - b), outerX];
        const segs = [];
        for (let i = 0; i < cuts.length - 1; i++) {
          const left = cuts[i] + 10;
          const right = cuts[i + 1] - 10;
          if (right > left) {
            segs.push({ left, right, width: right - left, mid: (left + right) / 2 });
          }
        }
        const idealMid = (minSrcX + outerX) / 2;
        const fittingSegs = segs.filter((sg) => sg.width >= pillW + 4);
        let rawLabelX = Math.max(
          minSrcX + pillW / 2 + 14,
          Math.min(outerX - pillW / 2 - 14, idealMid)
        );
        if (fittingSegs.length > 0) {
          // Prefer a fitting interval whose center doesn't stack directly under an already-placed top pill
          fittingSegs.sort((a, b) => {
            const penalty = (sg) =>
              placedPills.some(
                (p) => Math.abs(p.y - railY) <= topBusStepY + 4 && Math.abs(p.x - sg.mid) < (p.w + pillW) * 0.42
              )
                ? 1
                : 0;
            const pa = penalty(a);
            const pb = penalty(b);
            if (pa !== pb) return pa - pb;
            return Math.abs(a.mid - idealMid) - Math.abs(b.mid - idealMid);
          });
          rawLabelX = fittingSegs[0].mid;
        } else if (segs.length > 0) {
          segs.sort((a, b) => b.width - a.width);
          rawLabelX = segs[0].mid;
        }
        placedPills.push({ x: rawLabelX, y: railY, w: pillW, h: pillH });
        pushEdgePill(
          `pill-top-abort-${gLane}`,
          act,
          rawLabelX,
          railY,
          pillW,
          pillH,
          badgeText,
          fullTitle,
          isSel
        );
      });

      // Render Row 2 (or 1-row) -> Abort converging bottom outer buses (below Row 2 pills, zero crossings!)
      botAbortGroups.forEach((grp, bLane) => {
        const { act, dst, srcs } = grp;
        const p2 = pos[dst];
        if (!p2 || srcs.length === 0) return;
        const isSel = Boolean(act.name && selectedAction === act.name);
        const { badgeText, fullTitle, pillW } = formatEdgeBadge(act);
        const pillH = 21;
        const botBusY = (twoRows ? row2Y : row1Y) + botBusOffset + bLane * 30;
        const sortedSrcs = [...srcs].sort((a, b) => pos[a].x - pos[b].x);
        const minSrcX = pos[sortedSrcs[0]].x;
        const r = 10;
        const strokeCol = !act.name
          ? "#cbd5e1"
          : isSel
            ? "#1d4ed8"
            : "#94a3b8";
        const marker = !act.name
          ? undefined
          : isSel
            ? "url(#oo-fsm-blue)"
            : "url(#oo-fsm-slate)";

        sortedSrcs.forEach((srcSt, sIdx) => {
          const p1 = pos[srcSt];
          const dir = p2.x >= p1.x ? 1 : -1;
          const stubD = `M ${p1.x} ${p1.y + 19} L ${p1.x} ${botBusY - r} Q ${p1.x} ${botBusY} ${p1.x + dir * r} ${botBusY}`;
          edgePathEls.push(
            jsx(
              "path",
              {
                d: stubD,
                fill: "none",
                stroke: strokeCol,
                strokeOpacity: isSel ? 1 : 0.65,
                strokeWidth: !act.name ? 1.2 : isSel ? 2.2 : 1.35,
                strokeDasharray: "4 3",
                style: { cursor: act.name ? "pointer" : "default" },
                onClick: () => {
                  if (act.name) onSelectAction(isSel ? "" : act.name);
                },
              },
              `bot-abort-stub-${bLane}-${sIdx}`
            )
          );
        });

        const dir = p2.x >= minSrcX ? 1 : -1;
        const trunkD =
          `M ${minSrcX + dir * r} ${botBusY} ` +
          `L ${p2.x - dir * r} ${botBusY} ` +
          `Q ${p2.x} ${botBusY} ${p2.x} ${botBusY - r} ` +
          `L ${p2.x} ${p2.y + 22}`;
        edgePathEls.push(
          jsx(
            "path",
            {
              d: trunkD,
              fill: "none",
              stroke: strokeCol,
              strokeOpacity: isSel ? 1 : 0.65,
              strokeWidth: !act.name ? 1.2 : isSel ? 2.2 : 1.35,
              strokeDasharray: "4 3",
              markerEnd: marker,
              style: { cursor: act.name ? "pointer" : "default" },
              onClick: () => {
                if (act.name) onSelectAction(isSel ? "" : act.name);
              },
            },
            `bot-abort-trunk-${bLane}`
          )
        );

        const rawLabelX = (minSrcX + p2.x) / 2;
        placedPills.push({ x: rawLabelX, y: botBusY, w: pillW, h: pillH });
        pushEdgePill(
          `pill-bot-abort-${bLane}`,
          act,
          rawLabelX,
          botBusY,
          pillW,
          pillH,
          badgeText,
          fullTitle,
          isSel
        );
      });

      const stateNodes = states.map((st) => {
        const pt = pos[st];
        const hw = stateHalfWMap[st] || 52;
        const isInit = inits.has(st);
        const isTerm = terms.has(st) || (trans[st] || []).length === 0;
        const stZh = (statusLabels && statusLabels[st]) || st;
        return jsxs(
          "g",
          {
            children: [
              jsx("rect", {
                x: pt.x - hw,
                y: pt.y - 19,
                width: hw * 2,
                height: 38,
                rx: 19,
                fill: isInit ? "#dcfce7" : isTerm ? "#f1f5f9" : "#ffffff",
                stroke: isInit ? "#16a34a" : isTerm ? "#475569" : "#2563eb",
                strokeWidth: 1.9,
              }),
              jsx("text", {
                x: pt.x,
                y: pt.y + 4,
                textAnchor: "middle",
                fontSize: "12.5",
                fontWeight: "700",
                fill: "#0f172a",
                children: stZh,
              }),
            ],
          },
          `st-${st}`
        );
      });

      return jsxs("svg", {
        viewBox: `0 0 ${baseW} ${svgH}`,
        width: `${Math.round(baseW * scale)}`,
        height: `${Math.round(svgH * scale)}`,
        style:
          scale === 1
            ? {
                display: "block",
                margin: "0 auto",
                width: "100%",
                maxWidth: `${baseW}px`,
                maxHeight: "430px",
                height: "auto",
              }
            : { display: "block", margin: "0 auto" },
        role: "img",
        "aria-label": `${ot.display_label}状态与动作流转图`,
        children: [
          jsxs("defs", {
            children: [
              jsx("marker", {
                id: "oo-fsm-blue",
                viewBox: "0 0 10 10",
                refX: "8.5",
                refY: "5",
                markerWidth: "6",
                markerHeight: "6",
                orient: "auto-start-reverse",
                children: jsx("path", { d: "M 0 1.2 L 9.5 5 L 0 8.8 z", fill: "#2563eb" }),
              }),
              jsx("marker", {
                id: "oo-fsm-amber",
                viewBox: "0 0 10 10",
                refX: "8.5",
                refY: "5",
                markerWidth: "6",
                markerHeight: "6",
                orient: "auto-start-reverse",
                children: jsx("path", { d: "M 0 1.2 L 9.5 5 L 0 8.8 z", fill: "#d97706" }),
              }),
              jsx("marker", {
                id: "oo-fsm-green",
                viewBox: "0 0 10 10",
                refX: "8.5",
                refY: "5",
                markerWidth: "6",
                markerHeight: "6",
                orient: "auto-start-reverse",
                children: jsx("path", { d: "M 0 1.2 L 9.5 5 L 0 8.8 z", fill: "#16a34a" }),
              }),
              jsx("marker", {
                id: "oo-fsm-orange",
                viewBox: "0 0 10 10",
                refX: "8.5",
                refY: "5",
                markerWidth: "6",
                markerHeight: "6",
                orient: "auto-start-reverse",
                children: jsx("path", { d: "M 0 1.2 L 9.5 5 L 0 8.8 z", fill: "#ea580c" }),
              }),
              jsx("marker", {
                id: "oo-fsm-teal",
                viewBox: "0 0 10 10",
                refX: "8.5",
                refY: "5",
                markerWidth: "6",
                markerHeight: "6",
                orient: "auto-start-reverse",
                children: jsx("path", { d: "M 0 1.2 L 9.5 5 L 0 8.8 z", fill: "#0d9488" }),
              }),
              jsx("marker", {
                id: "oo-fsm-slate",
                viewBox: "0 0 10 10",
                refX: "8.5",
                refY: "5",
                markerWidth: "6",
                markerHeight: "6",
                orient: "auto-start-reverse",
                children: jsx("path", { d: "M 0 1.2 L 9.5 5 L 0 8.8 z", fill: "#64748b" }),
              }),
            ],
          }),
          ...edgePathEls,
          ...stateNodes,
          ...edgePillEls,
        ],
      });
    }

    function DomainObjectInspector({ ot, snapshot, onClose }) {
      const [subTab, setSubTab] = useState("actions");
      if (!ot) return null;
      const transMap = ot?.transitions || {};
      const stLabels = snapshot?.status_labels || {};
      const stDepth = {};
      const q = [];
      for (const s of ot?.initial_statuses || []) {
        stDepth[s] = 0;
        q.push(s);
      }
      while (q.length > 0) {
        const cur = q.shift();
        const d = stDepth[cur] ?? 0;
        for (const nxt of transMap[cur] || []) {
          if (stDepth[nxt] === undefined) {
            stDepth[nxt] = d + 1;
            q.push(nxt);
          }
        }
      }
      const isAbortAction = (a) => {
        const toLbl = String(stLabels[a.to_status] || a.to_status || a.display_label || "");
        return /(取消|驳回|作废|拒绝|报废|终止|cancel|reject|void|abort)/i.test(toLbl);
      };
      const relatedActions = (snapshot?.actions || [])
        .filter((a) => (a.touched_object_types || []).includes(ot.name))
        .sort((a, b) => {
          const rank = (act) => {
            if (act.primary_object_type !== ot.name) return 4;
            if (act.action_kind === "create") return 0;
            if (act.action_kind === "transition") return isAbortAction(act) ? 3 : 1;
            if (act.action_kind === "update") return 2;
            return 3;
          };
          const ra = rank(a);
          const rb = rank(b);
          if (ra !== rb) return ra - rb;
          if (ra === 1) {
            const da = Math.min(...(a.from_statuses || []).map((s) => stDepth[s] ?? 99), 99);
            const db = Math.min(...(b.from_statuses || []).map((s) => stDepth[s] ?? 99), 99);
            if (da !== db) return da - db;
          }
          return String(a.display_label || "").localeCompare(String(b.display_label || ""), "zh-CN");
        });
      const outLinks = (snapshot?.links || []).filter((l) => l.source === ot.name);
      const inLinks = (snapshot?.links || []).filter((l) => l.target === ot.name);
      const otLabels = {};
      for (const o of snapshot?.object_types || []) otLabels[o.name] = o.display_label;

      return jsxs("div", {
        className: "oo-inspector",
        "data-oo-domain-inspector": ot.name,
        children: [
          jsxs("div", {
            className: "oo-inspector-head",
            children: [
              jsxs("div", {
                className: "oo-card-title-group",
                children: [
                  jsx("span", {
                    className: "oo-card-title",
                    children: `业务对象详情 · ${ot.display_label}`,
                  }),
                  ot.security_tag_fields?.length
                    ? jsx("span", {
                        className: "oo-badge oo-badge-info",
                        children: `可见数据范围按：${ot.security_tag_fields
                          .map((sf) => resolveFieldLabelZh(snapshot, sf, ot))
                          .join("、")}`,
                      })
                    : null,
                ],
              }),
              jsxs("div", {
                className: "oo-card-title-group",
                children: [
                  jsxs("div", {
                    className: "oo-seg",
                    children: [
                      jsx("button", {
                        type: "button",
                        className: "oo-seg-btn",
                        "data-active": String(subTab === "actions"),
                        onClick: () => setSubTab("actions"),
                        children: `关联业务动作 (${relatedActions.length})`,
                      }),
                      jsx("button", {
                        type: "button",
                        className: "oo-seg-btn",
                        "data-active": String(subTab === "fields"),
                        onClick: () => setSubTab("fields"),
                        children: `属性字段 (${(ot.fields || []).length})`,
                      }),
                      jsx("button", {
                        type: "button",
                        className: "oo-seg-btn",
                        "data-active": String(subTab === "links"),
                        onClick: () => setSubTab("links"),
                        children: `关联关系 (${outLinks.length + inLinks.length})`,
                      }),
                    ],
                  }),
                  jsx("button", {
                    type: "button",
                    className: "oo-btn",
                    onClick: onClose,
                    children: "收起",
                  }),
                ],
              }),
            ],
          }),
          subTab === "actions"
            ? relatedActions.length === 0
              ? jsx("div", {
                  style: { color: "#64748b", padding: "6px 0" },
                  children: "该业务对象暂无相关操作。",
                })
              : jsx("table", {
                  className: "oo-table",
                  children: [
                    jsx("thead", {
                      children: jsxs("tr", {
                        children: [
                          jsx("th", { children: "业务动作" }),
                          jsx("th", { children: "类型 / 状态流转" }),
                          jsx("th", { children: "办理条件与联动更新" }),
                          jsx("th", { children: "允许执行岗位" }),
                        ],
                      }),
                    }),
                    jsx("tbody", {
                      children: relatedActions.map((act) =>
                        jsxs(
                          "tr",
                          {
                            children: [
                              jsx("td", {
                                children: jsxs("div", {
                                  style: { display: "flex", alignItems: "center", flexWrap: "wrap", gap: "5px" },
                                  children: [
                                    jsx("strong", { children: act.display_label }),
                                    act.primary_object_type && act.primary_object_type !== ot.name
                                      ? jsx("span", {
                                          className: "oo-badge oo-badge-neutral",
                                          style: { fontSize: "10.5px" },
                                          children: act.primary_object_label || act.primary_object_type,
                                        })
                                      : null,
                                  ],
                                }),
                              }),
                              jsx("td", {
                                children:
                                  act.action_kind === "create"
                                    ? jsx("span", {
                                        className: "oo-badge oo-badge-ok",
                                        children: `✦ 创建${
                                          act.initial_status
                                            ? ` → ${(snapshot.status_labels && snapshot.status_labels[act.initial_status]) || act.initial_status}`
                                            : ""
                                        }`,
                                      })
                                    : act.action_kind === "transition"
                                      ? jsx("span", {
                                          className: "oo-badge oo-badge-info",
                                          children: `${(act.from_statuses || [])
                                            .map((s) => (snapshot.status_labels && snapshot.status_labels[s]) || s)
                                            .join("/")} → ${(snapshot.status_labels && snapshot.status_labels[act.to_status]) || act.to_status}`,
                                        })
                                      : act.action_kind === "update" && act.allowed_statuses?.length
                                        ? jsx("span", {
                                            className: "oo-badge oo-badge-ok",
                                            children: `✎ 修订（限 ${act.allowed_statuses
                                              .map((s) => (snapshot.status_labels && snapshot.status_labels[s]) || s)
                                              .join("/")}）`,
                                          })
                                        : jsx("span", {
                                            className: "oo-badge oo-badge-neutral",
                                            children: "✎ 属性修订",
                                          }),
                              }),
                              jsx("td", {
                                children:
                                  act.guards?.length || act.linked_effects?.length
                                    ? jsxs("div", {
                                        style: { display: "flex", flexWrap: "wrap", gap: "4px" },
                                        children: [
                                          ...(act.guards || []).map((g, gi) =>
                                            jsx(
                                              "span",
                                              {
                                                className: "oo-badge oo-badge-warn",
                                                children: `🔒 ${g.summary_zh || g.message}`,
                                              },
                                              `g-${gi}`
                                            )
                                          ),
                                          ...(act.linked_effects || []).map((eff, ei) =>
                                            jsx(
                                              "span",
                                              {
                                                className: "oo-badge oo-badge-info",
                                                "data-oo-linked-effects": "true",
                                                children: `🔗 ${fmtLinkedEffect(eff)}`,
                                              },
                                              `le-${ei}`
                                            )
                                          ),
                                        ],
                                      })
                                    : jsx("span", { style: { color: "#94a3b8" }, children: "无额外限制" }),
                              }),
                              jsx("td", {
                                children:
                                  (act.allowed_role_labels || []).length > 0
                                    ? jsx("div", {
                                        style: { display: "flex", flexWrap: "wrap", gap: "4px" },
                                        children: act.allowed_role_labels.map((rl, ri) =>
                                          jsx(
                                            "span",
                                            {
                                              className: "oo-badge oo-badge-neutral",
                                              style: { whiteSpace: "nowrap" },
                                              children: rl,
                                            },
                                            `dr-${act.name}-${ri}`
                                          )
                                        ),
                                      })
                                    : "内部岗位",
                              }),
                            ],
                          },
                          act.name
                        )
                      ),
                    }),
                  ],
                })
            : null,
          subTab === "fields"
            ? jsx("table", {
                className: "oo-table",
                children: [
                  jsx("thead", {
                    children: jsxs("tr", {
                      children: [
                        jsx("th", { children: "字段名称" }),
                        jsx("th", { children: "数据类型" }),
                        jsx("th", { children: "保护与标记" }),
                      ],
                    }),
                  }),
                  jsx("tbody", {
                    children: (ot.fields || []).map((f) =>
                      jsxs(
                        "tr",
                        {
                          children: [
                            jsx("td", {
                              children: jsx("strong", {
                                children:
                                  f.is_primary_key && (!f.display_label || f.display_label === f.name)
                                    ? `${ot.display_label}编号`
                                    : resolveFieldLabelZh(snapshot, f.name, ot),
                              }),
                            }),
                            jsx("td", {
                              children: f.link_target
                                ? `关联 → ${otLabels[f.link_target] || f.link_target}`
                                : { str: "文本", int: "整数", float: "数值", bool: "是/否" }[f.type] || f.type,
                            }),
                            jsxs("td", {
                              children: [
                                f.is_primary_key
                                  ? jsx("span", {
                                      className: "oo-badge oo-badge-neutral",
                                      style: { marginRight: "4px" },
                                      children: "唯一编号",
                                    })
                                  : null,
                                f.is_status_field
                                  ? jsx("span", {
                                      className: "oo-badge oo-badge-info",
                                      style: { marginRight: "4px" },
                                      children: "状态字段",
                                    })
                                  : null,
                                f.masked
                                  ? jsx("span", {
                                      className: "oo-badge oo-badge-warn",
                                      children: `🔒 仅 ${(f.masked_allowed_labels || []).join("、")} 可见完整内容`,
                                    })
                                  : null,
                              ],
                            }),
                          ],
                        },
                        f.name
                      )
                    ),
                  }),
                ],
              })
            : null,
          subTab === "links"
            ? outLinks.length + inLinks.length === 0
              ? jsx("div", {
                  style: { color: "#64748b", padding: "6px 0" },
                  children: "该业务对象暂无关联关系。",
                })
              : jsx("table", {
                  className: "oo-table",
                  children: [
                    jsx("thead", {
                      children: jsxs("tr", {
                        children: [
                          jsx("th", { children: "方向" }),
                          jsx("th", { children: "关联名称" }),
                          jsx("th", { children: "关联业务对象" }),
                        ],
                      }),
                    }),
                    jsx("tbody", {
                      children: [
                        ...outLinks.map((l, i) =>
                          jsxs(
                            "tr",
                            {
                              children: [
                                jsx("td", { children: "引用上游" }),
                                jsx("td", { children: jsx("strong", { children: l.display_label }) }),
                                jsx("td", { children: otLabels[l.target] || l.target }),
                              ],
                            },
                            `out-${i}`
                          )
                        ),
                        ...inLinks.map((l, i) =>
                          jsxs(
                            "tr",
                            {
                              children: [
                                jsx("td", { children: "被下游引用" }),
                                jsx("td", { children: jsx("strong", { children: l.display_label }) }),
                                jsx("td", { children: otLabels[l.source] || l.source }),
                              ],
                            },
                            `in-${i}`
                          )
                        ),
                      ],
                    }),
                  ],
                })
            : null,
        ],
      });
    }

    function fmtLinkedEffect(eff) {
      if (!eff) return "";
      if (eff.summary_zh) return eff.summary_zh;
      if (eff.kind === "transition_linked") {
        return `联动「${eff.target_object_label || eff.target_object_type || eff.link_field || ""}」→ ${eff.to_status || ""}`;
      }
      if (eff.kind === "adjust_linked_number") {
        const modeZh = eff.mode === "increment" ? "增加" : eff.mode === "set" ? "设为" : "扣减";
        return `联动${modeZh}「${eff.target_object_label || eff.target_object_type || eff.link_field || ""}·${eff.target_field || ""}」`;
      }
      return String(eff.kind || "跨对象联动");
    }

    function OoInstanceBadgeAndSwitcher({ snap, baseUrl, onSwitched }) {
      const [switching, setSwitching] = useState(false);
      const activeInst = snap?.active_instance || null;
      const activeInstId = activeInst?.instance_id || "main";
      const fmtInstLabel = (inst) => {
        const iid = inst?.instance_id || "";
        const rawT = String(inst?.title_zh || "");
        if (iid === "main" || rawT === "默认主业务账本") return "正式账本";
        if (iid === "scratch" || /演练|试验库/.test(rawT)) return "演练账本";
        return rawT || iid || "正式账本";
      };
      const activeInstTitle = fmtInstLabel(activeInst || { instance_id: activeInstId });
      const activeInstKind =
        activeInst?.kind || (activeInstId === "scratch" ? "scratch" : "business");
      const instList = Array.isArray(snap?.instances) ? snap.instances : [];

      return jsxs("span", {
        style: { display: "inline-flex", alignItems: "center", gap: "6px", flexWrap: "wrap" },
        children: [
          instList.length > 1
            ? jsx("select", {
                className: "oo-select",
                style: {
                  width: "auto",
                  minWidth: "160px",
                  fontSize: "12px",
                  padding: "3px 8px",
                  background: activeInstKind === "scratch" ? "#fef3c7" : "#ffffff",
                  borderColor: activeInstKind === "scratch" ? "#f59e0b" : "#cbd5e1",
                  fontWeight: 600,
                },
                "data-oo-instance-select": "true",
                "data-oo-instance-badge": activeInstId,
                disabled: switching,
                value: activeInstId,
                onChange: async (e) => {
                  const nextId = e.target.value;
                  if (!nextId || nextId === activeInstId) return;
                  setSwitching(true);
                  try {
                    const resp = await fetch(`${baseUrl}/api/builder/studio/instances`, {
                      method: "POST",
                      headers: { "Content-Type": "application/json" },
                      body: JSON.stringify({ op: "switch", instance_id: nextId }),
                    });
                    if (resp.ok && typeof onSwitched === "function") {
                      await onSwitched(nextId);
                    }
                  } catch {} finally {
                    setSwitching(false);
                  }
                },
                children: instList.map((inst) =>
                  jsx(
                    "option",
                    {
                      value: inst.instance_id,
                      children: `📁 ${fmtInstLabel(inst)}`,
                    },
                    inst.instance_id
                  )
                ),
              })
            : jsx("span", {
                className:
                  activeInstKind === "scratch" ? "oo-badge oo-badge-warn" : "oo-badge oo-badge-neutral",
                "data-oo-instance-badge": activeInstId,
                children: `📁 ${activeInstTitle}`,
              }),
        ],
      });
    }

    function OoReceiptBanner({ receipt, actions, snap, onSwitchActor, onSwitchAction }) {
      if (!receipt) return null;
      const accepted = Boolean(receipt.accepted);
      if (receipt.mode === "send_work_item") {
        return jsxs("div", {
          className: "oo-receipt",
          "data-accepted": String(accepted),
          "data-oo-receipt": "work_item",
          children: [
            jsxs("div", {
              style: { fontWeight: 700, marginBottom: "4px" },
              children: [
                accepted ? "✅ 外部诉求已送达对应岗位待办" : "🛑 该岗位不对外开放，已自动拦截",
                ` · 身份：${receipt.external_role_label || receipt.external_role} → 目标岗位：${receipt.target_role_label || receipt.target_role}`,
              ],
            }),
            jsx("div", {
              style: { fontSize: "12px", color: "#334155" },
              children: `提交内容：「${receipt.message || ""}」`,
            }),
            accepted && receipt.work_item
              ? jsx("div", {
                  style: { fontSize: "12px", color: "#166534", marginTop: "4px" },
                  children: `已送达「${receipt.target_role_label || receipt.target_role}」待办收件箱，工作人员核实后会为您跟进处理（当前状态：待处理）`,
                })
              : jsx("div", {
                  style: { fontSize: "12px", color: "#991b1b", marginTop: "4px", fontWeight: 600 },
                  children: receipt.business_hint || receipt.detail,
                }),
          ],
        });
      }

      const effSnap = snap || receipt.studio_snapshot || null;
      const matchedAction = (actions || effSnap?.actions || []).find(
        (a) => a.name === receipt.action_name
      );
      const paramLabelMap = matchedAction?.param_labels || receipt.param_labels || {};
      const requiredParamSet = new Set(matchedAction?.params_schema?.required || []);
      const paramPairs = Object.entries(receipt.submitted_params || {}).filter(([k, v]) => {
        if (v === null || v === undefined || v === "") return false;
        if (matchedAction?.action_kind === "create" && v === 0 && !requiredParamSet.has(k)) {
          return false;
        }
        return true;
      });
      const touchedTotal = (receipt.created?.length || 0) + (receipt.updated?.length || 0);
      return jsxs("div", {
        className: "oo-receipt",
        "data-accepted": String(accepted),
        "data-oo-receipt": "action",
        children: [
          jsxs("div", {
            style: {
              fontWeight: 700,
              marginBottom: "4px",
              display: "flex",
              alignItems: "center",
              flexWrap: "wrap",
              gap: "6px",
            },
            children: [
              jsx("span", {
                children: `${
                  accepted
                    ? receipt.dry_run
                      ? "🧪 试跑通过（未改动正式数据）"
                      : "✅ 已办理成功"
                    : "🛑 未能办理（不符合业务规则）"
                } · 🎭 ${receipt.actor_display_name || receipt.actor_id}（${
                  receipt.actor_role_label || receipt.actor_role
                }） · ⚡ ${receipt.action_label_zh || receipt.action_name}`,
              }),
              accepted && touchedTotal >= 2
                ? jsx("span", {
                    className: "oo-badge oo-badge-info",
                    children: `🔗 同时自动更新 ${touchedTotal} 项关联记录`,
                  })
                : null,
            ],
          }),
          paramPairs.length > 0
            ? jsx("div", {
                style: { fontSize: "12px", color: "#475569", marginBottom: "4px" },
                children: `填写内容：${paramPairs
                  .map(([k, v]) => {
                    const pZh =
                      (paramLabelMap[k] && paramLabelMap[k] !== k ? paramLabelMap[k] : "") ||
                      resolveFieldLabelZh(effSnap, k);
                    const linkOt = matchedAction?.param_links?.[k];
                    const isCreatePk =
                      matchedAction?.action_kind === "create" &&
                      linkOt === matchedAction?.primary_object_type;
                    const primaryOtObj = matchedAction?.primary_object_type
                      ? (effSnap?.object_types || []).find(
                          (o) => o.name === matchedAction.primary_object_type
                        )
                      : null;
                    const isSelfPk = Boolean(primaryOtObj && primaryOtObj.primary_key === k);
                    const valStr =
                      v === null || v === undefined || v === ""
                        ? "空"
                        : typeof v === "boolean"
                          ? v
                            ? "是"
                            : "否"
                          : linkOt && !isCreatePk && !isSelfPk
                            ? resolveLinkedRecordLabel(effSnap, linkOt, String(v), null)
                            : String(v);
                    return `${pZh}：${valStr}`;
                  })
                  .join("，")}`,
              })
            : null,
          accepted
            ? jsxs("div", {
                style: { fontSize: "12px", color: "#166534" },
                children: [
                  ...(receipt.created || []).map((c, i) =>
                    jsx(
                      "div",
                      {
                        children: `✦ 新增「${c.object_label_zh}」(${c.object_id})`,
                      },
                      `c-${i}`
                    )
                  ),
                  ...(receipt.updated || []).map((u, i) => {
                    const uOtDef = (effSnap?.object_types || []).find(
                      (o) => o.name === u.object_type
                    );
                    const uDisplayName = u.object_type
                      ? resolveLinkedRecordLabel(effSnap, u.object_type, String(u.object_id), null)
                      : String(u.object_id);
                    const uTitleRef =
                      uDisplayName && uDisplayName !== String(u.object_id)
                        ? `${uDisplayName}`
                        : String(u.object_id);
                    return jsx(
                      "div",
                      {
                        children: `↻ 更新「${u.object_label_zh} · ${uTitleRef}」：${(u.field_deltas || [])
                          .map((d) => {
                            const stMap = effSnap?.status_labels || {};
                            const fldDef = (uOtDef?.fields || []).find((f) => f.name === d.field);
                            const fmtV = (x) => {
                              if (x === null || x === undefined || x === "") return "空";
                              if (typeof x === "boolean") return x ? "是" : "否";
                              const s = String(x);
                              if (fldDef?.link_target) {
                                return resolveLinkedRecordLabel(effSnap, fldDef.link_target, s, null);
                              }
                              return stMap[s] || s;
                            };
                            return `${d.field_label} ${fmtV(d.before)} → ${fmtV(d.after)}`;
                          })
                          .join("；")}`,
                      },
                      `u-${i}`
                    );
                  }),
                ],
              })
            : jsxs("div", {
                style: { display: "flex", flexDirection: "column", gap: "6px" },
                children: [
                  jsx("div", {
                    style: { fontSize: "12px", color: "#991b1b", fontWeight: 600 },
                    children: receipt.business_hint || receipt.detail,
                  }),
                  Array.isArray(receipt.extra_guard_reasons) && receipt.extra_guard_reasons.length > 0
                    ? jsx("div", {
                        style: { fontSize: "11.5px", color: "#b91c1c" },
                        children: `同时还需满足：${receipt.extra_guard_reasons.join("；")}`,
                      })
                    : null,
                  (() => {
                    const hintTxt = String(receipt.business_hint || receipt.detail || "");
                    const allActs = actions || effSnap?.actions || [];
                    const actorRole = receipt.actor_role || "";
                    const bypRoleNames = [];
                    for (const g of matchedAction?.guards || []) {
                      for (const br of g.bypass_roles || []) {
                        if (br && br !== "admin" && !bypRoleNames.includes(br)) bypRoleNames.push(br);
                      }
                    }
                    const actorCanRunMatched = (a) =>
                      !matchedAction?.allowed_roles?.length ||
                      matchedAction.allowed_roles.includes(a.role);

                    // 1) If no direct bypass exists on this action, check if the CURRENT actor has an eligible
                    //    sibling workflow action from the same starting status (e.g. 「提交老板审批」)!
                    if (
                      bypRoleNames.length === 0 &&
                      matchedAction?.primary_object_type &&
                      matchedAction?.from_statuses?.length > 0 &&
                      typeof onSwitchAction === "function"
                    ) {
                      const matchedFromSet = new Set(matchedAction.from_statuses);
                      const isAbortLbl = (s) => /(取消|作废|驳回|拒绝|终止|报废|放弃)/.test(String(s || ""));
                      const siblingActs = allActs.filter(
                        (a) =>
                          a.name !== matchedAction.name &&
                          a.action_kind === "transition" &&
                          a.primary_object_type === matchedAction.primary_object_type &&
                          (!a.allowed_roles?.length || a.allowed_roles.includes(actorRole)) &&
                          (a.from_statuses || []).some((st) => matchedFromSet.has(st)) &&
                          !isAbortLbl(a.display_label) &&
                          !isAbortLbl(a.to_status)
                      );
                      const bestAlt =
                        siblingActs.find((a) => {
                          const toZh = effSnap?.status_labels?.[a.to_status] || a.to_status || "";
                          const tokens = [a.display_label || "", toZh].join(" ");
                          return (
                            (/(审批|审核|核准|批准|复核|报批|上报)/.test(hintTxt) &&
                              /(审批|审核|核准|批准|复核|报批|上报)/.test(tokens)) ||
                            (a.display_label && hintTxt.includes(a.display_label))
                          );
                        }) || (siblingActs.length === 1 ? siblingActs[0] : null);
                      if (bestAlt) {
                        return jsxs("div", {
                          style: {
                            display: "flex",
                            alignItems: "center",
                            gap: "8px",
                            flexWrap: "wrap",
                            paddingTop: "4px",
                            borderTop: "1px dashed #fca5a5",
                          },
                          children: [
                            jsx("span", {
                              style: { fontSize: "11.5px", color: "#7f1d1d" },
                              children: `💡 当前状态可先改走「${bestAlt.display_label}」流程：`,
                            }),
                            jsx("button", {
                              type: "button",
                              className: "oo-btn",
                              "data-oo-switch-alt-action": bestAlt.name,
                              style: {
                                padding: "2px 9px",
                                fontSize: "11.5px",
                                background: "#ffffff",
                                borderColor: "#f87171",
                                color: "#991b1b",
                                fontWeight: 600,
                              },
                              onClick: () => onSwitchAction(bestAlt.name),
                              children: `➡️ 改用「${bestAlt.display_label}」办理`,
                            }),
                          ],
                        });
                      }
                    }

                    // 2) Otherwise ONLY recommend switching actor if that actor is ACTUALLY authorized to run matchedAction!
                    const actors = (effSnap?.demo_actors || []).filter(
                      (a) =>
                        a.actor_id !== "act-admin" &&
                        a.role !== "admin" &&
                        a.actor_id !== receipt.actor_id &&
                        actorCanRunMatched(a)
                    );
                    let targetActor = null;
                    if (bypRoleNames.length > 0) {
                      targetActor = actors.find((a) => bypRoleNames.includes(a.role)) || null;
                    }
                    const isRoleDenied =
                      matchedAction?.allowed_roles?.length > 0 &&
                      !matchedAction.allowed_roles.includes(actorRole);
                    if (!targetActor && isRoleDenied) {
                      targetActor =
                        actors.find((a) => a.role_label && hintTxt.includes(a.role_label)) ||
                        actors[0] ||
                        null;
                    }
                    if (!targetActor || typeof onSwitchActor !== "function") return null;
                    return jsxs("div", {
                      style: {
                        display: "flex",
                        alignItems: "center",
                        gap: "8px",
                        flexWrap: "wrap",
                        paddingTop: "4px",
                        borderTop: "1px dashed #fca5a5",
                      },
                      children: [
                        jsx("span", {
                          style: { fontSize: "11.5px", color: "#7f1d1d" },
                          children: `💡 此项需由「${targetActor.role_label}」处理：`,
                        }),
                        jsx("button", {
                          type: "button",
                          className: "oo-btn",
                          "data-oo-escalate-switch-actor": targetActor.actor_id,
                          style: {
                            padding: "2px 9px",
                            fontSize: "11.5px",
                            background: "#ffffff",
                            borderColor: "#f87171",
                            color: "#991b1b",
                            fontWeight: 600,
                          },
                          onClick: () => onSwitchActor(targetActor.actor_id),
                          children: `🔄 切换为「${targetActor.display_name} · ${targetActor.role_label}」立即办理`,
                        }),
                      ],
                    });
                  })(),
                ],
              }),
        ],
      });
    }

    function OoInlineCounterWorkbench({
      initialData,
      onActionCommitted,
      onInstanceSwitched,
      onSwitchActor,
      onSwitchAction,
      embedded = false,
    }) {
      const baseUrl = initialData?.studio_snapshot?.base_url || initialData?.base_url || DEFAULT_OO_BASE;
      const [snap, setSnap] = useState(initialData?.studio_snapshot || null);
      const [personaKey, setPersonaKey] = useState(() => {
        if (initialData?.selected_actor_id) return `int:${initialData.selected_actor_id}`;
        const firstAct = initialData?.studio_snapshot?.demo_actors?.[0]?.actor_id;
        return firstAct ? `int:${firstAct}` : "";
      });
      const [selectedAction, setSelectedAction] = useState(initialData?.selected_action || "");
      const [formValues, setFormValues] = useState(initialData?.prefill_params || {});
      const [extTargetRole, setExtTargetRole] = useState("");
      const [extMessage, setExtMessage] = useState("");
      const [selectedRecordOt, setSelectedRecordOt] = useState("");
      const [busy, setBusy] = useState(false);
      const [confirmDestructive, setConfirmDestructive] = useState(false);
      const [invalidFields, setInvalidFields] = useState([]);
      const [invalidReasons, setInvalidReasons] = useState({});
      const [showOptionalCreateFields, setShowOptionalCreateFields] = useState(false);
      const [receipts, setReceipts] = useState([]);
      const [justCommittedInfo, setJustCommittedInfo] = useState(null);
      const [switchedActorNotice, setSwitchedActorNotice] = useState(null);
      const [paramSearchQueries, setParamSearchQueries] = useState({});
      const [paramSearchRows, setParamSearchRows] = useState({});
      const [cachedRemoteRowsByOt, setCachedRemoteRowsByOt] = useState({});
      const [inlineInboxBusyId, setInlineInboxBusyId] = useState("");
      const [inlineInboxNotice, setInlineInboxNotice] = useState(null);
      const paramAbortRefs = useRef({});
      const lastActorRef = useRef("");
      const lastHydratedRef = useRef("");
      const lastHydratedScopeRef = useRef("");
      const initialPrefillUsedRef = useRef(false);
      const receiptWrapRef = useRef(null);
      const switchCarryDraftRef = useRef(null);

      useEffect(() => {
        if (embedded && initialData?.selected_actor_id) {
          const nextKey = `int:${initialData.selected_actor_id}`;
          setPersonaKey((prev) => (prev === nextKey ? prev : nextKey));
        }
      }, [embedded, initialData?.selected_actor_id]);

      useEffect(() => {
        if (embedded && initialData?.selected_action) {
          setSelectedAction((prev) =>
            prev === initialData.selected_action ? prev : initialData.selected_action
          );
        }
      }, [embedded, initialData?.selected_action]);

      useEffect(() => {
        if (embedded && initialData?.studio_snapshot) {
          setSnap(initialData.studio_snapshot);
        }
      }, [embedded, initialData?.studio_snapshot]);

      useEffect(() => {
        if (receipts.length > 0 && receiptWrapRef.current && typeof receiptWrapRef.current.scrollIntoView === "function") {
          try {
            receiptWrapRef.current.scrollIntoView({ behavior: "auto", block: "nearest" });
          } catch {}
        }
      }, [receipts]);

      const refreshState = useCallback(
        async (overrideActorId) => {
          const aid =
            overrideActorId !== undefined
              ? overrideActorId
              : personaKey.startsWith("int:")
                ? personaKey.slice(4)
                : "";
          try {
            const q = aid ? `?actor_id=${encodeURIComponent(aid)}` : "";
            const resp = await fetch(`${baseUrl}/api/builder/studio/state${q}`, { cache: "no-store" });
            if (resp.ok) {
              const next = await resp.json();
              setSnap(next);
            }
          } catch {}
        },
        [baseUrl, personaKey]
      );

      useEffect(() => {
        refreshState();
      }, [refreshState]);

      const domainOts = useMemo(() => {
        const list = (snap?.object_types || []).filter((o) => o.name !== "WorkItem");
        const acts = snap?.actions || [];
        const scoreOt = (o) => {
          const stCnt = Object.keys(o.transitions || {}).length;
          const actCnt = acts.filter(
            (a) => a.action_kind !== "work_item" && a.primary_object_type === o.name
          ).length;
          return stCnt * 10 + actCnt;
        };
        return [...list].sort((a, b) => scoreOt(b) - scoreOt(a));
      }, [snap]);

      useEffect(() => {
        if (!personaKey && snap?.demo_actors?.length > 0) {
          setPersonaKey(`int:${snap.demo_actors[0].actor_id}`);
        }
      }, [personaKey, snap]);

      useEffect(() => {
        if (!selectedRecordOt && domainOts.length > 0) {
          setSelectedRecordOt(domainOts[0].name);
        }
      }, [domainOts, selectedRecordOt]);

      const isExternal = personaKey.startsWith("ext:");
      const currentExtRole = isExternal
        ? (snap?.external_roles || []).find((r) => `ext:${r.name}` === personaKey)
        : null;
      const currentActor = !isExternal
        ? (snap?.demo_actors || []).find((a) => `int:${a.actor_id}` === personaKey) ||
          snap?.demo_actors?.[0]
        : null;

      useEffect(() => {
        if (currentExtRole && !extTargetRole) {
          const defaultTgt =
            currentExtRole.allowed_target_roles?.[0] ||
            snap?.window_roles?.[0]?.name ||
            snap?.roles?.find((r) => r.kind === "internal")?.name ||
            "";
          setExtTargetRole(defaultTgt);
        }
      }, [currentExtRole, extTargetRole, snap]);

      const isDestructiveAction = useCallback(
        (act) => {
          if (!act) return false;
          const stLabels = snap?.status_labels || {};
          const toLbl = String((act.to_status && stLabels[act.to_status]) || act.to_status || "");
          const hay = `${act.display_label || ""} ${act.name || ""} ${toLbl}`;
          return /(取消|作废|驳回|拒绝|撤销|终止|删除|报废|退回|cancel|reject|void|abort)/i.test(hay);
        },
        [snap]
      );

      const hasEligibleRowForAction = useCallback(
        (act) => {
          if (!snap || !act?.primary_object_type) return false;
          const otDef = (snap.object_types || []).find((o) => o.name === act.primary_object_type);
          const rows = snap.visible_records_by_type?.[act.primary_object_type] || [];
          if (!otDef || rows.length === 0) return false;
          const stFld = otDef.status_field || "status";
          if (act.action_kind === "transition" && act.from_statuses?.length) {
            return rows.some((r) => act.from_statuses.includes(r[stFld]));
          }
          if (act.action_kind === "update" && act.allowed_statuses?.length) {
            return rows.some((r) => act.allowed_statuses.includes(r[stFld]));
          }
          return rows.length > 0;
        },
        [snap]
      );

      const allowedActions = useMemo(() => {
        if (!snap || isExternal || !currentActor) return [];
        const raw = (snap.actions || []).filter((a) => {
          if (a.action_kind === "work_item") return false;
          if (!a.allowed_roles || a.allowed_roles.length === 0) return true;
          return a.allowed_roles.includes(currentActor.role);
        });
        // Compute FSM workflow depth per object type so action pills always follow chronological business order!
        const otStageDepth = {};
        const otRichness = {};
        for (const ot of snap.object_types || []) {
          const trans = ot.transitions || {};
          otRichness[ot.name] = Object.keys(trans).length;
          const dMap = {};
          const q = [];
          for (const s of ot.initial_statuses || []) {
            dMap[s] = 0;
            q.push(s);
          }
          while (q.length > 0) {
            const cur = q.shift();
            const d = dMap[cur] ?? 0;
            for (const nxt of trans[cur] || []) {
              if (dMap[nxt] === undefined) {
                dMap[nxt] = d + 1;
                q.push(nxt);
              }
            }
          }
          otStageDepth[ot.name] = dMap;
        }
        const workflowOrderKey = (act) => {
          const destr = isDestructiveAction(act) ? 1 : 0;
          const otScore = -(otRichness[act.primary_object_type] || 0);
          let stage = 50;
          if (destr) {
            stage = 99;
          } else if (act.action_kind === "create") {
            stage = 0;
          } else if (act.action_kind === "transition") {
            const dm = otStageDepth[act.primary_object_type] || {};
            const minD = Math.min(...(act.from_statuses || []).map((s) => dm[s] ?? 40), 40);
            stage = 1 + minD;
          } else if (act.action_kind === "update") {
            stage = 60;
          }
          return [destr, otScore, stage, raw.indexOf(act)];
        };
        return [...raw].sort((a, b) => {
          const ka = workflowOrderKey(a);
          const kb = workflowOrderKey(b);
          for (let i = 0; i < ka.length; i++) {
            if (ka[i] !== kb[i]) return ka[i] - kb[i];
          }
          return 0;
        });
      }, [snap, isExternal, currentActor, isDestructiveAction]);

      useEffect(() => {
        setConfirmDestructive(false);
        setInvalidFields([]);
        setInvalidReasons({});
        setShowOptionalCreateFields(false);
        setReceipts([]);
        setSwitchedActorNotice((prev) =>
          prev && `int:${prev.actorId}` === personaKey ? prev : null
        );
      }, [selectedAction, personaKey]);

      useEffect(() => {
        setSwitchedActorNotice(null);
      }, [selectedAction]);

      useEffect(() => {
        if (!isExternal && allowedActions.length > 0) {
          if (!selectedAction || !allowedActions.some((a) => a.name === selectedAction)) {
            const bestDefault =
              allowedActions.find((a) => !isDestructiveAction(a) && hasEligibleRowForAction(a)) ||
              allowedActions.find((a) => !isDestructiveAction(a)) ||
              allowedActions[0];
            setSelectedAction(bestDefault.name);
          }
        }
      }, [isExternal, allowedActions, selectedAction, isDestructiveAction, hasEligibleRowForAction]);

      const activeActionDef = useMemo(
        () => allowedActions.find((a) => a.name === selectedAction) || null,
        [allowedActions, selectedAction]
      );

      useEffect(() => {
        if (activeActionDef?.primary_object_type) {
          setSelectedRecordOt(activeActionDef.primary_object_type);
        }
      }, [activeActionDef?.name]);

      const fmtSt = useCallback(
        (st) => (snap?.status_labels && snap.status_labels[st]) || String(st ?? ""),
        [snap]
      );

      const getLinkParamEligibility = useCallback(
        (actDef, paramName, linkOtDef) => {
          if (!actDef || !linkOtDef || !linkOtDef.status_field) {
            return { allowedStatuses: null, toStatus: null };
          }
          let allowed = null;
          let toStatus = null;
          const intersect = (arr) => {
            if (!Array.isArray(arr) || arr.length === 0) return;
            const s = new Set(arr.map((x) => String(x)));
            allowed = allowed ? new Set([...allowed].filter((x) => s.has(x))) : s;
          };
          for (const g of actDef.guards || []) {
            if (g.kind === "linked_status" && g.link_field === paramName && g.required_statuses?.length) {
              intersect(g.required_statuses);
            }
          }
          for (const eff of actDef.linked_effects || []) {
            if (eff.kind === "transition_linked" && eff.link_field === paramName) {
              if (eff.to_status) toStatus = String(eff.to_status);
              if (eff.allowed_from_statuses?.length) {
                intersect(eff.allowed_from_statuses);
              } else if (eff.to_status && linkOtDef.transitions) {
                const legal = new Set([String(eff.to_status)]);
                for (const [st, dsts] of Object.entries(linkOtDef.transitions || {})) {
                  if (Array.isArray(dsts) && dsts.includes(eff.to_status)) legal.add(st);
                }
                if (legal.size > 0) intersect([...legal]);
              }
            }
          }
          return { allowedStatuses: allowed, toStatus };
        },
        []
      );

      const primaryOtDef = useMemo(
        () =>
          activeActionDef?.primary_object_type
            ? (snap?.object_types || []).find((o) => o.name === activeActionDef.primary_object_type) || null
            : null,
        [snap, activeActionDef]
      );
      const pkField = primaryOtDef?.primary_key || "";
      const isExistingTargetAction = Boolean(
        activeActionDef && activeActionDef.action_kind !== "create" && primaryOtDef && pkField
      );
      const currentTargetPkVal = pkField ? formValues[pkField] : undefined;

      useEffect(() => {
        const activeInstId = snap?.active_instance?.instance_id || "main";
        const scopeKey = `${activeInstId}::${currentActor?.actor_id || ""}`;
        if (lastActorRef.current && lastActorRef.current !== scopeKey) {
          Object.values(paramAbortRefs.current || {}).forEach((ctrl) => {
            try {
              ctrl.abort();
            } catch {}
          });
          paramAbortRefs.current = {};
          setParamSearchQueries({});
          setParamSearchRows({});
          setCachedRemoteRowsByOt({});
        }
        lastActorRef.current = scopeKey;
      }, [currentActor?.actor_id, snap?.active_instance?.instance_id]);

      const cacheFetchedRows = useCallback((otName, pkKey, items) => {
        if (!otName || !pkKey || !Array.isArray(items) || items.length === 0) return;
        setCachedRemoteRowsByOt((prev) => {
          const bucket = { ...(prev[otName] || {}) };
          for (const row of items) {
            const rid = String(row?.[pkKey] ?? "");
            if (rid) bucket[rid] = row;
          }
          return { ...prev, [otName]: bucket };
        });
      }, []);

      const handleParamSearch = useCallback(
        (pName, linkOt, linkPkKey, rawQ) => {
          setParamSearchQueries((prev) => ({ ...prev, [pName]: rawQ }));
          const prevCtrl = paramAbortRefs.current[pName];
          if (prevCtrl) {
            try {
              prevCtrl.abort();
            } catch {}
          }
          const q = rawQ.trim();
          if (!q) {
            setParamSearchRows((prev) => {
              const next = { ...prev };
              delete next[pName];
              return next;
            });
            return;
          }
          const ctrl = new AbortController();
          paramAbortRefs.current[pName] = ctrl;
          const aid = currentActor?.actor_id || "";
          const url =
            `${baseUrl}/api/builder/studio/query` +
            `?object_type=${encodeURIComponent(linkOt)}` +
            `&actor_id=${encodeURIComponent(aid)}` +
            `&q=${encodeURIComponent(q)}` +
            `&limit=30`;
          fetch(url, { cache: "no-store", signal: ctrl.signal })
            .then((r) => (r.ok ? r.json() : null))
            .then((res) => {
              if (ctrl.signal.aborted) return;
              const rows = Array.isArray(res?.items) ? res.items : [];
              setParamSearchRows((prev) => ({ ...prev, [pName]: rows }));
              cacheFetchedRows(linkOt, linkPkKey, rows);
            })
            .catch(() => {});
        },
        [baseUrl, currentActor?.actor_id, cacheFetchedRows]
      );

      const mergedTargetRows = useMemo(() => {
        if (!isExistingTargetAction || !snap || !primaryOtDef || !pkField) return [];
        const baseRows = snap.visible_records_by_type?.[primaryOtDef.name] || [];
        const searchRows =
          pkField && Array.isArray(paramSearchRows[pkField]) ? paramSearchRows[pkField] : [];
        const cachedList = Object.values(cachedRemoteRowsByOt[primaryOtDef.name] || {});
        const seen = new Set();
        const merged = [];
        for (const src of [searchRows, cachedList, baseRows]) {
          for (const r of src) {
            const id = String(r?.[pkField] ?? "");
            if (id && !seen.has(id)) {
              seen.add(id);
              merged.push(r);
            }
          }
        }
        return merged;
      }, [
        isExistingTargetAction,
        snap,
        primaryOtDef,
        pkField,
        paramSearchRows,
        cachedRemoteRowsByOt,
      ]);

      // Fetch target record beyond [:40] if prefilled or selected directly
      useEffect(() => {
        if (!isExistingTargetAction || !primaryOtDef || !pkField) return;
        const tid = String(currentTargetPkVal ?? "").trim();
        if (!tid) return;
        if (mergedTargetRows.some((r) => String(r[pkField]) === tid)) return;
        let cancelled = false;
        const aid = currentActor?.actor_id || "";
        const qs =
          `object_type=${encodeURIComponent(primaryOtDef.name)}` +
          `&object_id=${encodeURIComponent(tid)}` +
          `&actor_id=${encodeURIComponent(aid)}` +
          `&limit=1`;
        fetch(`${baseUrl}/api/builder/studio/query?${qs}`, { cache: "no-store" })
          .then((r) => (r.ok ? r.json() : null))
          .then((res) => {
            if (cancelled || !Array.isArray(res?.items) || res.items.length === 0) return;
            cacheFetchedRows(primaryOtDef.name, pkField, res.items);
          })
          .catch(() => {});
        return () => {
          cancelled = true;
        };
      }, [
        isExistingTargetAction,
        primaryOtDef,
        pkField,
        currentTargetPkVal,
        mergedTargetRows,
        baseUrl,
        currentActor?.actor_id,
        cacheFetchedRows,
      ]);

      // Hydrate form fields from the selected live instance (original-value echo for update/transition actions)
      useEffect(() => {
        if (!activeActionDef || !snap) return;
        const props = activeActionDef.params_schema?.properties || {};
        const targetRows = isExistingTargetAction ? mergedTargetRows : [];
        const stFld = primaryOtDef?.status_field || "status";
        const reqStatuses =
          activeActionDef.action_kind === "transition" && activeActionDef.from_statuses?.length
            ? activeActionDef.from_statuses
            : activeActionDef.action_kind === "update" && activeActionDef.allowed_statuses?.length
              ? activeActionDef.allowed_statuses
              : [];
        const isRowEligible = (r) =>
          !reqStatuses.length || !primaryOtDef?.status_field || reqStatuses.includes(r[stFld]);
        const firstEligibleRow = targetRows.find(isRowEligible) || null;

        let effectiveTargetId = "__CREATE__";
        if (isExistingTargetAction) {
          const curStr = currentTargetPkVal !== undefined ? String(currentTargetPkVal) : "";
          const lockedInitPk = isLockedSingle
            ? String(initialData?.prefill_params?.[pkField] ?? "").trim()
            : "";
          if (lockedInitPk) {
            // In single-record embedded dossier mode, NEVER silently jump to a different record after commit!
            effectiveTargetId = lockedInitPk;
          } else {
            const curRow = curStr ? targetRows.find((r) => String(r[pkField]) === curStr) || null : null;
            const useInitPrefillNow = !initialPrefillUsedRef.current && Boolean(initialData?.prefill_params?.[pkField]);
            if (curStr && (useInitPrefillNow || (curRow && (isRowEligible(curRow) || !firstEligibleRow)))) {
              effectiveTargetId = curStr;
            } else if (firstEligibleRow) {
              effectiveTargetId = String(firstEligibleRow[pkField] ?? "");
            } else if (targetRows.length > 0) {
              effectiveTargetId = String(targetRows[0][pkField] ?? "");
            } else {
              effectiveTargetId = "";
            }
          }
        }
        const targetRow =
          isExistingTargetAction && effectiveTargetId
            ? targetRows.find((r) => String(r[pkField]) === effectiveTargetId) || null
            : null;
        const activeInstId = snap?.active_instance?.instance_id || "main";
        const scopeKey = `${activeInstId}::${activeActionDef.name}::${effectiveTargetId}`;
        const hydKey = `${scopeKey}::${currentActor?.actor_id || ""}::${
          targetRow ? "row" : "norow"
        }`;
        if (lastHydratedRef.current === hydKey) return;
        const isActorOnlySwitch =
          Boolean(lastHydratedScopeRef.current) && lastHydratedScopeRef.current === scopeKey;
        lastHydratedRef.current = hydKey;
        if (!isExistingTargetAction || Boolean(targetRow)) {
          lastHydratedScopeRef.current = scopeKey;
        }

        const useInitPrefill = !initialPrefillUsedRef.current;
        if (!isExistingTargetAction || Boolean(targetRow) || !effectiveTargetId) {
          initialPrefillUsedRef.current = true;
        }

        setFormValues((prev) => {
          const carried =
            switchCarryDraftRef.current &&
            (!isExistingTargetAction || switchCarryDraftRef.current.targetId === String(effectiveTargetId))
              ? switchCarryDraftRef.current.values
              : null;
          if (switchCarryDraftRef.current) {
            switchCarryDraftRef.current = null;
          }
          // When ONLY the actor switched on the exact same instance/action/target record (e.g. escalating to supervisor),
          // preserve the user's filled form values instead of wiping them! Only unmask previously "***" fields.
          if (isActorOnlySwitch) {
            const next = { ...prev };
            if (isExistingTargetAction && targetRow) {
              for (const k of Object.keys(props)) {
                if (
                  next[k] === "***" &&
                  targetRow[k] !== undefined &&
                  targetRow[k] !== null &&
                  String(targetRow[k]).trim() !== "" &&
                  targetRow[k] !== "***"
                ) {
                  next[k] = Array.isArray(targetRow[k]) ? targetRow[k].join(",") : targetRow[k];
                }
              }
            }
            return next;
          }
          const next = { ...prev };
          if (isExistingTargetAction && effectiveTargetId) {
            next[pkField] = effectiveTargetId;
          }
          for (const [k, schema] of Object.entries(props)) {
            if (isExistingTargetAction && k === pkField) continue;
            if (
              carried &&
              carried[k] !== undefined &&
              carried[k] !== null &&
              String(carried[k]).trim() !== ""
            ) {
              next[k] = carried[k];
            } else if (
              useInitPrefill &&
              initialData?.prefill_params &&
              initialData.prefill_params[k] !== undefined &&
              initialData.prefill_params[k] !== null
            ) {
              next[k] = initialData.prefill_params[k];
            } else if (
              isExistingTargetAction &&
              targetRow &&
              targetRow[k] !== undefined &&
              targetRow[k] !== null &&
              String(targetRow[k]).trim() !== ""
            ) {
              next[k] = Array.isArray(targetRow[k]) ? targetRow[k].join(",") : targetRow[k];
            } else if (isExistingTargetAction || next[k] === undefined || next[k] === "") {
              const linkOt = activeActionDef.param_links?.[k];
              const isCreatePk =
                activeActionDef.action_kind === "create" &&
                (k === primaryOtDef?.primary_key ||
                  (!primaryOtDef && linkOt === activeActionDef.primary_object_type));
              const linkRows =
                linkOt && !isCreatePk ? snap.visible_records_by_type?.[linkOt] || [] : [];
              const targetOtDef = linkOt
                ? (snap.object_types || []).find((o) => o.name === linkOt)
                : null;
              if (linkRows.length > 0 && targetOtDef) {
                if (isExistingTargetAction && k !== pkField && linkRows.length > 1) {
                  // For non-PK assignments on existing records (e.g. assigning a specialist),
                  // require explicit choice instead of silently picking the first row!
                  next[k] = "";
                } else {
                  const { allowedStatuses, toStatus } = getLinkParamEligibility(
                    activeActionDef,
                    k,
                    targetOtDef
                  );
                  const tStFld = targetOtDef.status_field || "status";
                  const bestRow =
                    (allowedStatuses
                      ? linkRows.find(
                          (r) =>
                            allowedStatuses.has(String(r[tStFld] ?? "")) &&
                            (!toStatus || String(r[tStFld] ?? "") !== toStatus)
                        ) ||
                        linkRows.find((r) => allowedStatuses.has(String(r[tStFld] ?? "")))
                      : null) || linkRows[0];
                  next[k] = bestRow[targetOtDef.primary_key] || "";
                }
              } else if (schema.default !== undefined && schema.default !== null) {
                next[k] = schema.default;
              } else if (schema.type === "integer" || schema.type === "number") {
                next[k] = 0;
              } else if (schema.type === "boolean") {
                next[k] = false;
              } else {
                const rawPl = activeActionDef.param_labels?.[k];
                const fLbl =
                  (rawPl && rawPl !== k ? rawPl : "") ||
                  resolveFieldLabelZh(snap, k, primaryOtDef) ||
                  schema.title ||
                  "";
                const actorRoleLbl = String(currentActor?.role_label || "").trim();
                const actorName = String(currentActor?.display_name || "").trim();
                const matchesCurActor =
                  !isCreatePk &&
                  actorName &&
                  fLbl &&
                  ((actorRoleLbl && (fLbl === actorRoleLbl || fLbl.includes(actorRoleLbl))) ||
                    /^(经办人|操作人|处理人|操作员|办理人|登记人|负责人)$/.test(fLbl));
                next[k] = matchesCurActor ? actorName : "";
              }
            }
          }
          // Auto-align sibling linked fields during create hydration (e.g. selected Vehicle -> its linked Customer)
          if (activeActionDef.action_kind === "create" && activeActionDef.param_links) {
            for (const [k, lOt] of Object.entries(activeActionDef.param_links)) {
              const lOtDef = (snap.object_types || []).find((o) => o.name === lOt);
              const val = String(next[k] ?? "");
              if (!lOtDef || !val) continue;
              const lRow = (snap.visible_records_by_type?.[lOt] || []).find(
                (r) => String(r[lOtDef.primary_key]) === val
              );
              if (!lRow) continue;
              for (const f of lOtDef.fields || []) {
                if (!f.link_target) continue;
                const refVal = lRow[f.name];
                if (!refVal) continue;
                for (const [otherK, otherOt] of Object.entries(activeActionDef.param_links)) {
                  if (otherK !== k && otherOt === f.link_target) {
                    next[otherK] = String(refVal);
                  }
                }
              }
            }
          }
          return next;
        });
      }, [
        activeActionDef,
        snap,
        isExistingTargetAction,
        primaryOtDef,
        pkField,
        currentTargetPkVal,
        currentActor?.actor_id,
        initialData?.prefill_params,
        mergedTargetRows,
      ]);

      const selectedTargetRow = useMemo(() => {
        if (!isExistingTargetAction || !snap || !primaryOtDef || !pkField) return null;
        const tid = String(formValues[pkField] ?? "");
        if (!tid) return null;
        return mergedTargetRows.find((r) => String(r[pkField]) === tid) || null;
      }, [isExistingTargetAction, snap, primaryOtDef, pkField, formValues, mergedTargetRows]);

      const submitExternalWorkItem = async () => {
        if (!currentExtRole || !extTargetRole || !extMessage.trim()) return;
        setBusy(true);
        try {
          const resp = await fetch(`${baseUrl}/api/builder/studio/roleplay`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              mode: "send_work_item",
              external_role: currentExtRole.name,
              target_role: extTargetRole,
              message: extMessage.trim(),
            }),
          });
          const res = await resp.json();
          setReceipts((prev) => [res, ...prev].slice(0, 2));
          if (res.accepted) setExtMessage("");
          await refreshState();
        } finally {
          setBusy(false);
        }
      };

      const submitInternalAction = async (dryRun) => {
        if (!currentActor || !activeActionDef) return;
        setSwitchedActorNotice(null);
        const props = activeActionDef.params_schema?.properties || {};
        const reqKeys = activeActionDef.params_schema?.required || [];
        // Enforce non-empty validation for ALL required (*) fields BEFORE sending to backend,
        // so empty strings never slip through Pydantic `str` fields marked required!
        const missingReqKeys = [];
        const missingReqReasons = {};
        const missingReqLabels = [];
        for (const rk of reqKeys) {
          const sc = props[rk];
          if (!sc || sc.type === "boolean") continue;
          const isCreatePk =
            activeActionDef.action_kind === "create" &&
            (rk === primaryOtDef?.primary_key ||
              (!primaryOtDef &&
                activeActionDef.param_links?.[rk] === activeActionDef.primary_object_type));
          if (isCreatePk) continue;
          const rawV = formValues[rk];
          if (rawV === undefined || rawV === null || String(rawV).trim() === "") {
            const rawPl = activeActionDef.param_labels?.[rk];
            const rLbl =
              (rawPl && rawPl !== rk ? rawPl : "") ||
              resolveFieldLabelZh(snap, rk, primaryOtDef) ||
              sc.title ||
              rk;
            missingReqKeys.push(rk);
            missingReqLabels.push(rLbl);
            missingReqReasons[rk] = activeActionDef.param_links?.[rk]
              ? `请选择「${rLbl}」`
              : `请填写必填项「${rLbl}」`;
          }
        }
        if (missingReqKeys.length > 0) {
          setInvalidFields(missingReqKeys);
          setInvalidReasons(missingReqReasons);
          setJustCommittedInfo(null);
          setReceipts([
            {
              ok: false,
              accepted: false,
              action_name: activeActionDef.name,
              action_label_zh: activeActionDef.display_label || activeActionDef.name,
              actor_id: currentActor.actor_id,
              actor_display_name: currentActor.display_name,
              actor_role: currentActor.role,
              actor_role_label: currentActor.role_label,
              business_hint: `请先补充必填项（${missingReqLabels.join("、")}），本次操作未生效，数据未发生任何变更。`,
            },
          ]);
          if (typeof document !== "undefined") {
            const firstKey = missingReqKeys[0];
            setTimeout(() => {
              try {
                const el = document.querySelector(`[data-oo-param-input="${firstKey}"]`);
                if (el && typeof el.focus === "function") el.focus();
              } catch {}
            }, 30);
          }
          return;
        }
        setBusy(true);
        try {
          const coerced = {};
          for (const [k, schema] of Object.entries(props)) {
            const raw = formValues[k];
            if (schema.type === "integer") {
              coerced[k] = raw === "" || raw === undefined ? 0 : parseInt(String(raw), 10);
            } else if (schema.type === "number") {
              coerced[k] = raw === "" || raw === undefined ? 0 : parseFloat(String(raw));
            } else if (schema.type === "boolean") {
              coerced[k] = Boolean(raw);
            } else {
              coerced[k] = raw === undefined ? "" : String(raw);
            }
          }
          const resp = await fetch(`${baseUrl}/api/builder/studio/roleplay`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              mode: "execute_action",
              actor_id: currentActor.actor_id,
              action_name: activeActionDef.name,
              params: coerced,
              dry_run: Boolean(dryRun),
            }),
          });
          const rawTxt = await resp.text();
          let res = null;
          try {
            res = rawTxt ? JSON.parse(rawTxt) : null;
          } catch {
            res = null;
          }
          if (!res || typeof res !== "object") {
            res = {
              ok: false,
              accepted: false,
              action_name: activeActionDef.name,
              action_label_zh: activeActionDef.display_label || activeActionDef.name,
              actor_id: currentActor.actor_id,
              actor_display_name: currentActor.display_name,
              actor_role_label: currentActor.role_label,
              business_hint: rawTxt ? rawTxt.slice(0, 240) : `请求未通过（HTTP ${resp.status}），请检查填写内容`,
            };
          } else if (!res.accepted) {
            res = {
              ...res,
              accepted: false,
              action_name: res.action_name || activeActionDef.name,
              action_label_zh: res.action_label_zh || activeActionDef.display_label || activeActionDef.name,
              actor_id: res.actor_id || currentActor.actor_id,
              actor_display_name: res.actor_display_name || currentActor.display_name,
              actor_role_label: res.actor_role_label || currentActor.role_label,
              business_hint:
                res.business_hint || res.detail || res.error?.message || "不符合业务规则，未能办理，请检查填写内容",
            };
          }
          setReceipts([res]);
          if (res.accepted) {
            setInvalidFields([]);
            setInvalidReasons({});
          } else {
            // Pinpoint EXACT violating field(s) by evaluating activeActionDef.guards against submitted values FIRST,
            // so already-filled valid fields NEVER get falsely highlighted red when a guard message mentions multiple fields!
            const hintMsg = String(res.business_hint || res.detail || "");
            const badKeys = [];
            const badReasons = {};
            const addBad = (k, reason) => {
              if (!k || !Object.prototype.hasOwnProperty.call(props, k)) return;
              if (!badKeys.includes(k)) badKeys.push(k);
              if (reason && !badReasons[k]) badReasons[k] = reason;
            };
            const reqKeys = activeActionDef.params_schema?.required || [];
            const actorRole = currentActor?.role || "";
            const evalThreshOp = (op, a, b) => {
              if (op === "le") return a <= b;
              if (op === "lt") return a < b;
              if (op === "ge") return a >= b;
              if (op === "gt") return a > b;
              if (op === "eq") return a === b;
              if (op === "ne") return a !== b;
              return true;
            };
            for (const g of activeActionDef.guards || []) {
              const byps = g.bypass_roles || [];
              if (actorRole === "admin" || byps.includes(actorRole)) continue;
              if (g.kind === "field_non_empty" && g.field) {
                const rawV = Object.prototype.hasOwnProperty.call(coerced, g.field)
                  ? coerced[g.field]
                  : selectedTargetRow?.[g.field];
                if (rawV === undefined || rawV === null || String(rawV).trim() === "") {
                  addBad(g.field, g.summary_zh || `请填写该项`);
                }
              } else if (g.kind === "field_threshold" && g.field) {
                const rawV = Object.prototype.hasOwnProperty.call(coerced, g.field)
                  ? coerced[g.field]
                  : selectedTargetRow?.[g.field];
                const numV = Number(rawV);
                const limV = Number(g.value);
                if (!Number.isNaN(numV) && !Number.isNaN(limV) && !evalThreshOp(g.op || "le", numV, limV)) {
                  addBad(g.field, g.summary_zh || `当前值 ${numV} 不符合要求`);
                }
              } else if (g.kind === "linked_status" && g.link_field && g.required_statuses?.length) {
                const lOt = activeActionDef.param_links?.[g.link_field];
                const lOtDef = lOt ? (snap.object_types || []).find((o) => o.name === lOt) : null;
                const lId = String(coerced[g.link_field] ?? selectedTargetRow?.[g.link_field] ?? "");
                if (lOtDef && lId) {
                  const lRow = (snap.visible_records_by_type?.[lOt] || []).find(
                    (r) => String(r[lOtDef.primary_key]) === lId
                  );
                  const lSt = lRow ? String(lRow[lOtDef.status_field || "status"] ?? "") : "";
                  if (lSt && !g.required_statuses.includes(lSt)) {
                    addBad(g.link_field, g.summary_zh || "当前所选关联对象状态不符合要求");
                  }
                }
              }
            }
            for (const rk of reqKeys) {
              const val = formValues[rk];
              if (val === undefined || val === null || String(val).trim() === "") {
                addBad(rk, "此项为必填项");
              }
            }
            // Fallback to hint keyword matching ONLY if direct guard & required checks found 0 offending fields
            if (badKeys.length === 0) {
              for (const [k, sc] of Object.entries(props)) {
                const rawPl = activeActionDef.param_labels?.[k];
                const pLbl =
                  (rawPl && rawPl !== k ? rawPl : "") ||
                  resolveFieldLabelZh(snap, k, primaryOtDef) ||
                  sc.title ||
                  k;
                const mentioned =
                  (pLbl && hintMsg.includes(pLbl)) || (k && hintMsg.includes(k));
                if (mentioned) {
                  addBad(k, "");
                }
              }
            }
            setInvalidFields(badKeys);
            setInvalidReasons(badReasons);
            // If multiple guards failed simultaneously while backend stopped at the first guard,
            // surface the remaining unmet guard summaries cleanly on the red receipt banner too!
            if (badKeys.length >= 2) {
              const extras = [];
              for (const bk of badKeys) {
                const br = badReasons[bk];
                if (!br) continue;
                const bLbl =
                  activeActionDef.param_labels?.[bk] || resolveFieldLabelZh(snap, bk, primaryOtDef) || bk;
                if (!hintMsg.includes(br) && !(bLbl && hintMsg.includes(bLbl))) {
                  extras.push(br);
                }
              }
              if (extras.length > 0) {
                setReceipts([{ ...res, extra_guard_reasons: extras }]);
              }
            }
            if (badKeys.length > 0 && typeof document !== "undefined") {
              const firstKey = badKeys[0];
              setTimeout(() => {
                try {
                  const el = document.querySelector(`[data-oo-param-input="${firstKey}"]`);
                  if (el && typeof el.focus === "function") el.focus();
                } catch {}
              }, 30);
            }
          }
          if (res.accepted && !dryRun) {
            setJustCommittedInfo({
              actionName: activeActionDef.name,
              actionLabel: activeActionDef.display_label || activeActionDef.name,
              prevPk: pkField && coerced[pkField] ? String(coerced[pkField]) : "",
            });
            setCachedRemoteRowsByOt({});
            setParamSearchRows({});
            lastHydratedRef.current = "";
            if (activeActionDef.action_kind === "create" && pkField) {
              setFormValues((prev) => ({ ...prev, [pkField]: "" }));
            }
          } else {
            setJustCommittedInfo(null);
          }
          await refreshState(currentActor.actor_id);
          if (isExistingTargetAction && primaryOtDef && pkField && coerced[pkField]) {
            try {
              const qs =
                `object_type=${encodeURIComponent(primaryOtDef.name)}` +
                `&object_id=${encodeURIComponent(String(coerced[pkField]))}` +
                `&actor_id=${encodeURIComponent(currentActor.actor_id)}` +
                `&limit=1`;
              const qResp = await fetch(`${baseUrl}/api/builder/studio/query?${qs}`, {
                cache: "no-store",
              });
              if (qResp.ok) {
                const qData = await qResp.json();
                if (Array.isArray(qData?.items) && qData.items.length > 0) {
                  cacheFetchedRows(primaryOtDef.name, pkField, qData.items);
                }
              }
            } catch {}
          }
          if (res.accepted && !dryRun && typeof onActionCommitted === "function") {
            onActionCommitted(res);
          }
        } catch (err) {
          setJustCommittedInfo(null);
          setReceipts([
              {
                ok: false,
                accepted: false,
                action_name: activeActionDef?.name || "",
                action_label_zh: activeActionDef?.display_label || "",
                actor_id: currentActor?.actor_id || "",
                actor_display_name: currentActor?.display_name || "",
                actor_role_label: currentActor?.role_label || "",
                business_hint: `提交失败：${err?.message || String(err)}`,
              },
            ]);
        } finally {
          setBusy(false);
        }
      };

      if (!snap) {
        return jsx("div", {
          className: "oo-inline-card",
          style: { padding: "14px" },
          children: "正在加载业务办理面板...",
        });
      }

      const activeOtForTable = domainOts.find((o) => o.name === selectedRecordOt) || domainOts[0];
      const visibleRows = activeOtForTable
        ? snap.visible_records_by_type?.[activeOtForTable.name] || []
        : [];
      const isLockedSingle = Boolean(
        embedded && initialData?.locked_single_action && activeActionDef
      );
      const _curReqSts =
        activeActionDef?.action_kind === "transition" && activeActionDef.from_statuses?.length > 0
          ? activeActionDef.from_statuses
          : activeActionDef?.action_kind === "update" && activeActionDef.allowed_statuses?.length > 0
            ? activeActionDef.allowed_statuses
            : [];
      const _curStFld = primaryOtDef?.status_field || "status";
      const _curTargetSt = selectedTargetRow ? selectedTargetRow[_curStFld] : null;
      const _curStBlocked = Boolean(
        isExistingTargetAction && _curReqSts.length > 0 && _curTargetSt && !_curReqSts.includes(_curTargetSt)
      );
      const _curEligibleCnt = isExistingTargetAction
        ? mergedTargetRows.filter((r) => !_curReqSts.length || _curReqSts.includes(r[_curStFld])).length
        : 1;
      const actionJustCompletedNoMore = Boolean(
        justCommittedInfo &&
          justCommittedInfo.actionName === activeActionDef?.name &&
          _curStBlocked &&
          _curEligibleCnt === 0
      );

      return jsxs("div", {
        className: embedded ? "" : "oo-inline-card",
        "data-oo-counter-workbench": "true",
        children: [
          !embedded
            ? jsxs("div", {
                className: "oo-card-head",
            children: [
              jsxs("div", {
                className: "oo-card-title-group",
                children: [
                  jsx("span", {
                    className: "oo-card-title",
                    children: `📋 业务动作办理 · ${snap.active_model?.title_zh || ""}`,
                  }),
                  jsx(OoInstanceBadgeAndSwitcher, {
                    snap,
                    baseUrl,
                    onSwitched: async (nextId) => {
                      lastHydratedRef.current = "";
                      setReceipts([]);
                      setCachedRemoteRowsByOt({});
                      setParamSearchRows({});
                      setParamSearchQueries({});
                      await refreshState();
                      if (typeof onInstanceSwitched === "function") {
                        await onInstanceSwitched(nextId);
                      }
                    },
                  }),
                ],
              }),
              jsxs("div", {
                className: "oo-card-title-group",
                children: [
                  jsx("span", {
                    style: { fontSize: "12px", color: "#475569", fontWeight: 600 },
                    children: "当前扮演身份：",
                  }),
                  jsxs("select", {
                    className: "oo-select",
                    style: { width: "auto", minWidth: "210px" },
                    "data-oo-persona-select": "true",
                    value: personaKey,
                    onChange: (e) => {
                      const v = e.target.value;
                      setPersonaKey(v);
                      if (v.startsWith("int:")) refreshState(v.slice(4));
                    },
                    children: [
                      (snap.external_roles || []).length > 0
                        ? jsx("optgroup", {
                            label: "🌐 外部角色（发自然语言协同事项）",
                            children: snap.external_roles.map((r) =>
                              jsx(
                                "option",
                                {
                                  value: `ext:${r.name}`,
                                  children: `${r.display_label}（外部发起方）`,
                                },
                                r.name
                              )
                            ),
                          })
                        : null,
                      jsx("optgroup", {
                        label: "🏢 内部岗位账号（受限视野 + 结构化动作单）",
                        children: (snap.demo_actors || []).map((a) =>
                          jsx(
                            "option",
                            {
                              value: `int:${a.actor_id}`,
                              children: `${a.display_name} · ${a.role_label} [${(a.clearance_tags || [])
                                .map((t) => formatClearanceTagZh(snap, t))
                                .join("、")}]`,
                            },
                            a.actor_id
                          )
                        ),
                      }),
                    ],
                  }),
                ],
              }),
            ],
          })
            : null,
          isExternal && currentExtRole
            ? jsxs("div", {
                style: { padding: "14px" },
                children: [
                  jsxs("div", {
                    style: { marginBottom: "10px", fontSize: "12.5px", color: "#334155" },
                    children: [
                      `您当前扮演外部角色 `,
                      jsx("strong", { children: currentExtRole.display_label }),
                      `（仅允许向已开启对外窗口权限的岗位发送自然语言协同事项，尝试直连后台岗位将被防火墙拦截）。`,
                    ],
                  }),
                  jsxs("div", {
                    className: "oo-form-grid",
                    children: [
                      jsxs("div", {
                        className: "oo-field-box",
                        children: [
                          jsx("label", { className: "oo-field-label", children: "接收窗口岗位 *" }),
                          jsx("select", {
                            className: "oo-select",
                            value: extTargetRole,
                            onChange: (e) => setExtTargetRole(e.target.value),
                            children: (snap.roles || [])
                              .filter((r) => r.kind === "internal")
                              .map((r) =>
                                jsx(
                                  "option",
                                  {
                                    value: r.name,
                                    children: `${r.display_label}${r.accepts_external ? "（对外受理窗口）" : "（后台岗位·测试防火墙拦截）"}`,
                                  },
                                  r.name
                                )
                              ),
                          }),
                        ],
                      }),
                    ],
                  }),
                  jsxs("div", {
                    className: "oo-field-box",
                    style: { marginBottom: "10px" },
                    children: [
                      jsx("label", { className: "oo-field-label", children: "自然语言诉求内容 *" }),
                      jsx("textarea", {
                        className: "oo-textarea",
                        placeholder: "输入外部客户/患者的真实诉求，例如：我的订单撒漏严重，申请退全款...",
                        value: extMessage,
                        onChange: (e) => setExtMessage(e.target.value),
                      }),
                    ],
                  }),
                  jsx("button", {
                    type: "button",
                    className: "oo-btn oo-btn-primary",
                    disabled: busy || !extMessage.trim(),
                    onClick: submitExternalWorkItem,
                    children: busy ? "发送中..." : "📨 递交自然语言协同事项",
                  }),
                ],
              })
            : jsxs("div", {
                style: { padding: "12px 14px" },
                children: [
                  // 1) Structured Action Form FIRST (auto-collapses dead inputs cleanly after single-record commit!)
                  !(isLockedSingle && justCommittedInfo && justCommittedInfo.actionName === activeActionDef?.name)
                    ? jsxs("div", {
                    style: {
                      padding: "12px",
                      marginBottom: "12px",
                      border: "1px solid #cbd5e1",
                      borderRadius: "10px",
                      background: "#fcfdff",
                    },
                    children: [
                      isLockedSingle
                        ? jsx("div", {
                            style: {
                              fontSize: "12.5px",
                              fontWeight: 700,
                              color: "#1e293b",
                              marginBottom: "8px",
                            },
                            children: `⚡ 正在办理：${activeActionDef.display_label}${
                              activeActionDef.action_kind === "transition"
                                ? `（${(activeActionDef.from_statuses || []).map(fmtSt).join("/")} → ${fmtSt(activeActionDef.to_status)}）`
                                : ""
                            }`,
                          })
                        : jsx("div", {
                            style: {
                              fontSize: "12px",
                              fontWeight: 700,
                              color: "#334155",
                              marginBottom: "8px",
                            },
                            children: "⚡ 选择当前岗位可执行业务动作并直接填写信息：",
                          }),
                      allowedActions.length === 0
                        ? jsx("div", {
                            style: { color: "#64748b", fontSize: "12px" },
                            children: "当前岗位暂无可执行的业务动作。",
                          })
                        : jsxs(Fragment, {
                            children: [
                              !isLockedSingle
                                ? jsxs(Fragment, {
                                    children: [
                                      jsx("div", {
                                        style: {
                                          display: "flex",
                                          flexWrap: "wrap",
                                          gap: "6px",
                                          marginBottom: "8px",
                                        },
                                        children: allowedActions.map((act) => {
                                          const flowHint =
                                            act.action_kind === "transition"
                                              ? `${(act.from_statuses || []).map(fmtSt).join("/")} → ${fmtSt(act.to_status)}`
                                              : act.action_kind === "update" && act.allowed_statuses?.length
                                                ? `限「${act.allowed_statuses.map(fmtSt).join("/")}」状态修订`
                                                : act.action_kind === "create" && act.initial_status
                                                  ? `新建 → ${fmtSt(act.initial_status)}`
                                                  : "";
                                          return jsx(
                                            "button",
                                            {
                                              type: "button",
                                              className: "oo-pill-choice",
                                              "data-active": String(selectedAction === act.name),
                                              "data-oo-action-choice": act.name,
                                              title: flowHint || act.display_label,
                                              onClick: () => {
                                                setSelectedAction(act.name);
                                                setJustCommittedInfo(null);
                                              },
                                              children: `${act.display_label}${act.linked_effects?.length ? " 🔗" : ""}`,
                                            },
                                            act.name
                                          );
                                        }),
                                      }),
                                      activeActionDef
                                        ? jsxs("div", {
                                            style: {
                                              display: "flex",
                                              alignItems: "center",
                                              flexWrap: "wrap",
                                              gap: "6px",
                                              marginBottom: "8px",
                                              fontSize: "12px",
                                              color: "#475569",
                                            },
                                            children: [
                                              jsx("strong", {
                                                style: { color: "#0f172a" },
                                                children: `当前操作：${activeActionDef.display_label}`,
                                              }),
                                              activeActionDef.action_kind === "transition"
                                                ? jsx("span", {
                                                    className: "oo-badge oo-badge-info",
                                                    children: (() => {
                                                      const froms = (activeActionDef.from_statuses || []).map(fmtSt);
                                                      const fromTxt =
                                                        froms.length > 3
                                                          ? `${froms.slice(0, 2).join("/")}等 ${froms.length} 个状态`
                                                          : froms.join("/");
                                                      return `${fromTxt} → ${fmtSt(activeActionDef.to_status)}`;
                                                    })(),
                                                  })
                                                : activeActionDef.action_kind === "update" &&
                                                    activeActionDef.allowed_statuses?.length
                                                  ? jsx("span", {
                                                      className: "oo-badge oo-badge-ok",
                                                      children: `✎ 限 ${activeActionDef.allowed_statuses
                                                        .map(fmtSt)
                                                        .join("/")} 修订`,
                                                    })
                                                  : activeActionDef.action_kind === "create" &&
                                                      activeActionDef.initial_status
                                                    ? jsx("span", {
                                                        className: "oo-badge oo-badge-ok",
                                                        children: `✦ 新建后进入「${fmtSt(activeActionDef.initial_status)}」`,
                                                      })
                                                    : null,
                                            ],
                                          })
                                        : null,
                                    ],
                                  })
                                : null,
                              activeActionDef && activeActionDef.guards?.length
                                ? jsx("div", {
                                    style: {
                                      padding: "6px 10px",
                                      marginBottom: "8px",
                                      borderRadius: "7px",
                                      background: "#fffbeb",
                                      border: "1px solid #fde68a",
                                      fontSize: "12px",
                                      color: "#92400e",
                                    },
                                    children: `🔒 办理条件：${activeActionDef.guards
                                      .map((g) => g.summary_zh || g.message)
                                      .join("；")}`,
                                  })
                                : null,
                              activeActionDef && activeActionDef.linked_effects?.length
                                ? jsx("div", {
                                    "data-oo-linked-effects": "true",
                                    style: {
                                      padding: "6px 10px",
                                      marginBottom: "8px",
                                      borderRadius: "7px",
                                      background: "#eff6ff",
                                      border: "1px solid #bfdbfe",
                                      fontSize: "12px",
                                      color: "#1e40af",
                                      fontWeight: 600,
                                    },
                                    children: `🔗 办完后同时更新：${activeActionDef.linked_effects
                                      .map(fmtLinkedEffect)
                                      .join("；")}`,
                                  })
                                : null,
                              selectedTargetRow && primaryOtDef
                                ? (() => {
                                    const stFld = primaryOtDef.status_field || "status";
                                    const curSt = selectedTargetRow[stFld];
                                    const reqSts =
                                      activeActionDef?.action_kind === "transition" &&
                                      activeActionDef.from_statuses?.length > 0
                                        ? activeActionDef.from_statuses
                                        : activeActionDef?.action_kind === "update" &&
                                            activeActionDef.allowed_statuses?.length > 0
                                          ? activeActionDef.allowed_statuses
                                          : [];
                                    const stBlocked =
                                      reqSts.length > 0 && curSt && !reqSts.includes(curSt);
                                    const eligibleCnt = mergedTargetRows.filter(
                                      (r) => !reqSts.length || reqSts.includes(r[stFld])
                                    ).length;
                                    const curPkStr = String(selectedTargetRow[pkField] ?? "");
                                    const isJustDoneAction = Boolean(
                                      justCommittedInfo &&
                                        justCommittedInfo.actionName === activeActionDef?.name
                                    );
                                    const calmAllDoneAfterSubmit =
                                      isJustDoneAction && stBlocked && eligibleCnt === 0;
                                    const autoAdvancedNote =
                                      isJustDoneAction &&
                                      !stBlocked &&
                                      justCommittedInfo.prevPk &&
                                      curPkStr &&
                                      curPkStr !== justCommittedInfo.prevPk;
                                    const writeSet = new Set(
                                      Object.keys(activeActionDef?.params_schema?.properties || {})
                                    );
                                    const readonlyFields = isLockedSingle
                                      ? []
                                      : (primaryOtDef.fields || []).filter((f) => {
                                          if (f.name === pkField || f.is_status_field || writeSet.has(f.name)) {
                                            return false;
                                          }
                                          const v = selectedTargetRow[f.name];
                                          if (v === null || v === undefined || String(v).trim() === "") {
                                            return false;
                                          }
                                          if (
                                            (f.type === "number" || f.type === "float" || f.type === "integer" || f.type === "int") &&
                                            Number(v) === 0 &&
                                            /(金额|费用|报价|总价|总额|合计|实收|应收|优惠|折扣|减免|定金|押金|工时费|配件费|材料费|货款|退款|amount|fee|price|cost|discount|paid|total)/i.test(
                                              `${f.name} ${f.display_label || ""}`
                                            )
                                          ) {
                                            return false;
                                          }
                                          return true;
                                        });
                                    if (
                                      isLockedSingle &&
                                      !stBlocked &&
                                      !calmAllDoneAfterSubmit &&
                                      !autoAdvancedNote &&
                                      activeActionDef?.action_kind !== "update"
                                    ) {
                                      return null;
                                    }
                                    return jsxs("div", {
                                      "data-oo-target-readonly-strip": "true",
                                      "data-oo-status-mismatch": String(Boolean(stBlocked)),
                                      style: {
                                        padding: "8px 10px",
                                        marginBottom: "10px",
                                        borderRadius: "8px",
                                        background: calmAllDoneAfterSubmit
                                          ? "#f0fdf4"
                                          : stBlocked
                                            ? "#fef2f2"
                                            : "#f8fafc",
                                        border: calmAllDoneAfterSubmit
                                          ? "1px solid #bbf7d0"
                                          : stBlocked
                                            ? "1px solid #fecaca"
                                            : "1px solid #e2e8f0",
                                        fontSize: "12px",
                                        color: "#334155",
                                      },
                                      children: [
                                        autoAdvancedNote
                                          ? jsx("div", {
                                              style: {
                                                marginBottom: "6px",
                                                padding: "5px 8px",
                                                borderRadius: "6px",
                                                background: "#eff6ff",
                                                border: "1px solid #bfdbfe",
                                                color: "#1e40af",
                                                fontWeight: 600,
                                              },
                                              children: `✅ 「${justCommittedInfo.prevPk}」已办结，当前已自动切换到下一条待办「${curPkStr}」`,
                                            })
                                          : null,
                                        jsxs("div", {
                                          style: {
                                            display: "flex",
                                            alignItems: "center",
                                            justifyContent: "space-between",
                                            flexWrap: "wrap",
                                            gap: "6px",
                                          },
                                          children: [
                                            jsxs("span", {
                                              style: { fontWeight: 700 },
                                              children: [
                                                `📄 当前关联记录：${primaryOtDef.display_label} `,
                                                jsx("code", { children: curPkStr }),
                                              ],
                                            }),
                                            jsxs("div", {
                                              style: { display: "flex", alignItems: "center", gap: "6px", flexWrap: "wrap" },
                                              children: [
                                                curSt
                                                  ? jsx("span", {
                                                      className: calmAllDoneAfterSubmit
                                                        ? "oo-badge oo-badge-ok"
                                                        : stBlocked
                                                          ? "oo-badge oo-badge-err"
                                                          : "oo-badge oo-badge-info",
                                                      children: `当前状态：${fmtSt(curSt)}`,
                                                    })
                                                  : null,
                                                calmAllDoneAfterSubmit
                                                  ? jsx("span", {
                                                      className: "oo-badge oo-badge-ok",
                                                      children: `✅ 「${justCommittedInfo.prevPk || curPkStr}」已办结，当前暂无更多待「${activeActionDef.display_label}」的${primaryOtDef.display_label}`,
                                                    })
                                                  : stBlocked
                                                    ? jsx("span", {
                                                        className: "oo-badge oo-badge-err",
                                                        children:
                                                          eligibleCnt === 0
                                                            ? `⚠️ 当前暂无「${reqSts.map(fmtSt).join("/")}」状态的${primaryOtDef.display_label}可办理`
                                                            : `🔒 当前状态不适用：仅「${reqSts.map(fmtSt).join("/")}」可办理`,
                                                      })
                                                    : activeActionDef?.action_kind === "update"
                                                      ? jsx("span", {
                                                          className: "oo-badge oo-badge-ok",
                                                          children: "✎ 已自动带出当前信息",
                                                        })
                                                      : null,
                                              ],
                                            }),
                                          ],
                                        }),
                                        readonlyFields.length > 0
                                          ? jsx("div", {
                                              style: {
                                                display: "flex",
                                                flexWrap: "wrap",
                                                gap: "10px",
                                                marginTop: "6px",
                                                color: "#475569",
                                              },
                                              children: readonlyFields.map((f) => {
                                                const maskedForActor =
                                                  f.masked &&
                                                  currentActor &&
                                                  currentActor.role !== "admin" &&
                                                  !(f.masked_allowed_roles || []).includes(currentActor.role);
                                                const rawVal = selectedTargetRow[f.name];
                                                const dispVal =
                                                  rawVal === null || rawVal === undefined || rawVal === ""
                                                    ? "—"
                                                    : typeof rawVal === "boolean"
                                                      ? rawVal
                                                        ? "是"
                                                        : "否"
                                                      : f.link_target
                                                        ? resolveLinkedRecordLabel(
                                                            snap,
                                                            f.link_target,
                                                            String(rawVal),
                                                            currentActor
                                                          )
                                                        : String(rawVal);
                                                return jsxs(
                                                  "span",
                                                  {
                                                    children: [
                                                      `${f.display_label || f.name}：`,
                                                      maskedForActor
                                                        ? jsx("span", {
                                                            className: "oo-badge oo-badge-warn",
                                                            children: formatMaskedBadgeText(rawVal),
                                                          })
                                                        : jsx("strong", {
                                                            style: { color: "#0f172a" },
                                                            children: dispVal,
                                                          }),
                                                    ],
                                                  },
                                                  f.name
                                                );
                                              }),
                                            })
                                          : null,
                                      ],
                                    });
                                  })()
                                : null,
                              activeActionDef
                                ? (() => {
                                    const allPropEntries = Object.entries(
                                      activeActionDef.params_schema?.properties || {}
                                    );
                                    const reqList = activeActionDef.params_schema?.required || [];
                                    // For `create` actions, fold optional downstream-stage fields (fields owned by later transition/update actions)
                                    // so intake forms only ask for intake information upfront!
                                    const downstreamFieldSet = new Set();
                                    if (activeActionDef.action_kind === "create" && activeActionDef.primary_object_type) {
                                      for (const otherAct of snap.actions || []) {
                                        if (
                                          otherAct.primary_object_type === activeActionDef.primary_object_type &&
                                          (otherAct.action_kind === "transition" || otherAct.action_kind === "update")
                                        ) {
                                          for (const fk of Object.keys(otherAct.params_schema?.properties || {})) {
                                            if (fk !== pkField) downstreamFieldSet.add(fk);
                                          }
                                        }
                                      }
                                    }
                                    const isPrefilledNonDefault = (pName, pSchema) => {
                                      const pv = initialData?.prefill_params?.[pName];
                                      if (pv === undefined || pv === null || pv === "") return false;
                                      if ((pSchema.type === "integer" || pSchema.type === "number") && Number(pv) === 0) {
                                        return false;
                                      }
                                      return true;
                                    };
                                    const intakeEntries = [];
                                    const deferredEntries = [];
                                    for (const entry of allPropEntries) {
                                      const [pName, pSchema] = entry;
                                      // In single-record embedded dossier mode, the user just clicked this specific record's button —
                                      // never force them to re-select its locked primary key in a redundant dropdown!
                                      if (isLockedSingle && isExistingTargetAction && pName === pkField) {
                                        continue;
                                      }
                                      const isCreatePk =
                                        activeActionDef.action_kind === "create" &&
                                        (pName === primaryOtDef?.primary_key ||
                                          (!primaryOtDef &&
                                            activeActionDef.param_links?.[pName] ===
                                              activeActionDef.primary_object_type));
                                      const isLink = Boolean(activeActionDef.param_links?.[pName]) && !isCreatePk;
                                      const isReq = reqList.includes(pName);
                                      const shouldDefer =
                                        activeActionDef.action_kind === "create" &&
                                        !isCreatePk &&
                                        !isLink &&
                                        !isReq &&
                                        !invalidFields.includes(pName) &&
                                        !isPrefilledNonDefault(pName, pSchema) &&
                                        downstreamFieldSet.has(pName);
                                      if (shouldDefer) {
                                        deferredEntries.push(entry);
                                      } else {
                                        intakeEntries.push(entry);
                                      }
                                    }
                                    // Put PK, linked selects, and required fields cleanly first in intake grid
                                    if (activeActionDef.action_kind === "create") {
                                      const entryRank = ([pName]) => {
                                        if (pName === primaryOtDef?.primary_key) return 0;
                                        if (activeActionDef.param_links?.[pName]) return 1;
                                        if (reqList.includes(pName)) return 2;
                                        return 3;
                                      };
                                      intakeEntries.sort((a, b) => entryRank(a) - entryRank(b));
                                    }
                                    const getParamLabel = (pName, pSchema) => {
                                      const rawPl = activeActionDef.param_labels?.[pName];
                                      return (
                                        (rawPl && rawPl !== pName ? rawPl : "") ||
                                        resolveFieldLabelZh(snap, pName, primaryOtDef) ||
                                        pSchema?.title ||
                                        pName
                                      );
                                    };
                                    const renderParamField = ([pName, pSchema]) => {
                                      const isReq = reqList.includes(pName);
                                      const lbl = getParamLabel(pName, pSchema);
                                      const linkOt = activeActionDef.param_links?.[pName];
                                      const isCreatePk =
                                        activeActionDef.action_kind === "create" &&
                                        (pName === primaryOtDef?.primary_key ||
                                          (!primaryOtDef &&
                                            linkOt === activeActionDef.primary_object_type));
                                      const linkRows =
                                        linkOt && !isCreatePk
                                          ? snap.visible_records_by_type?.[linkOt] || []
                                          : [];
                                      const linkOtDef =
                                        linkOt && !isCreatePk
                                          ? (snap.object_types || []).find((o) => o.name === linkOt)
                                          : null;
                                      const totalLinkCount =
                                        linkOt && !isCreatePk
                                          ? snap.visible_counts_by_type?.[linkOt] ?? linkRows.length
                                          : 0;
                                      const searchQ = paramSearchQueries[pName] || "";
                                      const hasRemoteSearch = Object.prototype.hasOwnProperty.call(
                                        paramSearchRows,
                                        pName
                                      );
                                      const showParamSearch =
                                        Boolean(linkOtDef) && (totalLinkCount > 10 || hasRemoteSearch);

                                      const curFieldStr = String(formValues[pName] ?? "");
                                      const cachedCurRow =
                                        linkOtDef && curFieldStr
                                          ? cachedRemoteRowsByOt[linkOt]?.[curFieldStr] || null
                                          : null;
                                      const defaultOptionRows =
                                        cachedCurRow &&
                                        linkOtDef &&
                                        !linkRows.some(
                                          (r) => String(r[linkOtDef.primary_key]) === curFieldStr
                                        )
                                          ? [cachedCurRow, ...linkRows]
                                          : linkRows;
                                      const rawOptionRows =
                                        searchQ.trim() !== ""
                                          ? paramSearchRows[pName] || []
                                          : defaultOptionRows;
                                      const linkElig =
                                        linkOtDef && !(isExistingTargetAction && pName === pkField)
                                          ? getLinkParamEligibility(activeActionDef, pName, linkOtDef)
                                          : { allowedStatuses: null, toStatus: null };
                                      const activeOptionRows =
                                        linkOtDef && linkElig.allowedStatuses
                                          ? [...rawOptionRows].sort((ra, rb) => {
                                              const sf = linkOtDef.status_field || "status";
                                              const sa = String(ra[sf] ?? "");
                                              const sb = String(rb[sf] ?? "");
                                              const rankRow = (st) => {
                                                if (!linkElig.allowedStatuses.has(st)) return 2;
                                                if (linkElig.toStatus && st === linkElig.toStatus) return 1;
                                                return 0;
                                              };
                                              return rankRow(sa) - rankRow(sb);
                                            })
                                          : rawOptionRows;
                                      const missingInOptions =
                                        linkOtDef &&
                                        curFieldStr !== "" &&
                                        !activeOptionRows.some(
                                          (r) => String(r[linkOtDef.primary_key]) === curFieldStr
                                        );
                                      const isKnownVisible =
                                        linkOtDef &&
                                        (Boolean(cachedCurRow) ||
                                          linkRows.some(
                                            (r) => String(r[linkOtDef.primary_key]) === curFieldStr
                                          ));
                                      const isFieldInvalid = invalidFields.includes(pName);
                                      const fieldInvalidMsg = invalidReasons[pName] || "";

                                      const isNum =
                                        pSchema?.type === "integer" || pSchema?.type === "number";
                                      const needsYuanUnit =
                                        isNum &&
                                        !/([（(][^）)]*[）)]|(?:元|￥|¥|%|折|率|天|小时|分钟|次|个|台|名|人数|单数))$/.test(
                                          lbl
                                        ) &&
                                        /(金额|费用|报价|总价|总额|合计|实收|应收|优惠|折扣|定金|押金|工时费|配件费|材料费|维修费|收费|货款|退款|单价|价格|amount|fee|price|cost|discount|paid|total)/i.test(
                                          `${pName} ${lbl}`
                                        );
                                      const lblWithUnit = needsYuanUnit ? `${lbl}（元）` : lbl;

                                      return jsxs(
                                        "div",
                                        {
                                          className: "oo-field-box",
                                          children: [
                                            jsx("label", {
                                              className: "oo-field-label",
                                              children: isCreatePk
                                                ? `${lblWithUnit} (留空自动签发)`
                                                : `${lblWithUnit}${isReq ? " *" : ""}`,
                                            }),
                                            (linkRows.length > 0 || totalLinkCount > 0 || hasRemoteSearch) &&
                                            linkOtDef
                                              ? jsxs(Fragment, {
                                                  children: [
                                                    showParamSearch
                                                      ? jsx("input", {
                                                          type: "text",
                                                          className: "oo-input",
                                                          "data-oo-param-search": pName,
                                                          style: {
                                                            fontSize: "12px",
                                                            padding: "4px 8px",
                                                          },
                                                          placeholder: `🔍 输入关键词检索${linkOtDef.display_label}（共 ${totalLinkCount} 条）...`,
                                                          value: searchQ,
                                                          onChange: (e) =>
                                                            handleParamSearch(
                                                              pName,
                                                              linkOt,
                                                              linkOtDef.primary_key,
                                                              e.target.value
                                                            ),
                                                        })
                                                      : null,
                                                    jsxs("select", {
                                                      className: "oo-select",
                                                      "data-oo-param-input": pName,
                                                      "aria-invalid": isFieldInvalid ? "true" : undefined,
                                                      style: isFieldInvalid
                                                        ? {
                                                            borderColor: "#ef4444",
                                                            background: "#fef2f2",
                                                            boxShadow: "0 0 0 2px rgba(239,68,68,0.12)",
                                                          }
                                                        : undefined,
                                                      title: curFieldStr
                                                        ? resolveLinkedRecordLabel(
                                                            snap,
                                                            linkOt,
                                                            curFieldStr,
                                                            currentActor,
                                                            true
                                                          )
                                                        : undefined,
                                                      value: curFieldStr,
                                                      onChange: (e) => {
                                                        const pickedVal = e.target.value;
                                                        setFormValues((prev) => {
                                                          const next = { ...prev, [pName]: pickedVal };
                                                          // Auto-sync related sibling linked dropdowns (e.g. picking a Vehicle auto-fills its Customer!)
                                                          if (linkOtDef && pickedVal && activeActionDef?.param_links) {
                                                            const pickedRow =
                                                              activeOptionRows.find(
                                                                (r) => String(r[linkOtDef.primary_key]) === pickedVal
                                                              ) ||
                                                              (snap.visible_records_by_type?.[linkOt] || []).find(
                                                                (r) => String(r[linkOtDef.primary_key]) === pickedVal
                                                              );
                                                            if (pickedRow) {
                                                              for (const f of linkOtDef.fields || []) {
                                                                if (!f.link_target) continue;
                                                                const refV = pickedRow[f.name];
                                                                if (!refV) continue;
                                                                for (const [oP, oOt] of Object.entries(
                                                                  activeActionDef.param_links
                                                                )) {
                                                                  if (oP !== pName && oOt === f.link_target) {
                                                                    next[oP] = String(refV);
                                                                  }
                                                                }
                                                              }
                                                            }
                                                          }
                                                          return next;
                                                        });
                                                        if (isFieldInvalid) {
                                                          setInvalidFields((prev) =>
                                                            prev.filter((x) => x !== pName)
                                                          );
                                                        }
                                                      },
                                                      children: [
                                                        (isExistingTargetAction && pName !== pkField && (curFieldStr === "" || activeOptionRows.length > 1))
                                                          ? jsx("option", { value: "", children: `请选择${lbl}` }, "__empty_pick")
                                                          : null,
                                                        ...activeOptionRows.map((r) => {
                                                          const pkVal = String(
                                                            r[linkOtDef.primary_key] ?? ""
                                                          );
                                                          const nonPkTitleFld = (
                                                            linkOtDef.fields || []
                                                          ).find(
                                                            (f) =>
                                                              f.name !== linkOtDef.primary_key &&
                                                              !f.is_status_field &&
                                                              (f.type === "string" ||
                                                                f.type === "str") &&
                                                              !f.link_target &&
                                                              !f.masked
                                                          );
                                                          const rawOptTitle =
                                                            nonPkTitleFld && r[nonPkTitleFld.name]
                                                              ? String(r[nonPkTitleFld.name]).trim()
                                                              : "";
                                                          const shortOptTitle = (() => {
                                                            if (!rawOptTitle) return "";
                                                            if (rawOptTitle.length <= 15) return rawOptTitle;
                                                            const firstClause = rawOptTitle.split(/[，。；、,;]/)[0].trim();
                                                            if (firstClause.length >= 4 && firstClause.length <= 16) {
                                                              return firstClause;
                                                            }
                                                            return `${rawOptTitle.slice(0, 13)}…`;
                                                          })();
                                                          const titlePart = shortOptTitle
                                                            ? ` · ${shortOptTitle}`
                                                            : "";
                                                          const stField =
                                                            linkOtDef.status_field || "status";
                                                          const stRaw = linkOtDef.status_field
                                                            ? r[stField]
                                                            : null;
                                                          const reqPkSts =
                                                            isExistingTargetAction && pName === pkField
                                                              ? activeActionDef?.action_kind === "transition"
                                                                ? activeActionDef.from_statuses || []
                                                                : activeActionDef?.action_kind === "update"
                                                                  ? activeActionDef.allowed_statuses || []
                                                                  : []
                                                              : [];
                                                          const pkMismatch =
                                                            reqPkSts.length > 0 &&
                                                            stRaw &&
                                                            !reqPkSts.includes(stRaw);
                                                          const linkMismatch =
                                                            !pkMismatch &&
                                                            Boolean(linkElig.allowedStatuses) &&
                                                            stRaw &&
                                                            !linkElig.allowedStatuses.has(String(stRaw));
                                                          const mismatchTag = pkMismatch
                                                            ? "（当前状态不可办）"
                                                            : linkMismatch
                                                              ? "（当前状态不可选）"
                                                              : "";
                                                          const stPart = stRaw
                                                            ? ` · ${fmtSt(stRaw)}${mismatchTag}`
                                                            : "";
                                                          return jsx(
                                                            "option",
                                                            {
                                                              value: pkVal,
                                                              disabled: Boolean(
                                                                (pkMismatch || linkMismatch) &&
                                                                  pkVal !== curFieldStr
                                                              ),
                                                              children: `${pkVal}${titlePart}${stPart}`,
                                                            },
                                                            pkVal
                                                          );
                                                        }),
                                                        missingInOptions
                                                          ? jsx(
                                                              "option",
                                                              {
                                                                value: curFieldStr,
                                                                children:
                                                                  searchQ.trim() !== "" &&
                                                                  isKnownVisible
                                                                    ? `${curFieldStr}（当前已选 · 请在上方搜索结果中切换）`
                                                                    : `${curFieldStr}（不在当前视野·可测试隔离拦截）`,
                                                              },
                                                              `__ext_${curFieldStr}`
                                                            )
                                                          : null,
                                                      ],
                                                    }),
                                                    isFieldInvalid
                                                      ? jsx("div", {
                                                          style: {
                                                            fontSize: "11px",
                                                            color: "#dc2626",
                                                            fontWeight: 600,
                                                          },
                                                          children: fieldInvalidMsg
                                                            ? `⚠ ${fieldInvalidMsg}`
                                                            : `⚠ 请检查「${lbl}」`,
                                                        })
                                                      : null,
                                                  ],
                                                })
                                              : pSchema.type === "boolean"
                                                ? jsx("input", {
                                                    type: "checkbox",
                                                    checked: Boolean(formValues[pName]),
                                                    onChange: (e) =>
                                                      setFormValues((prev) => ({
                                                        ...prev,
                                                        [pName]: e.target.checked,
                                                      })),
                                                  })
                                                : Array.isArray(pSchema.enum) && pSchema.enum.length > 0
                                                  ? jsxs("select", {
                                                      className: "oo-select",
                                                      "data-oo-param-input": pName,
                                                      value: String(formValues[pName] ?? ""),
                                                      onChange: (e) =>
                                                        setFormValues((prev) => ({
                                                          ...prev,
                                                          [pName]: e.target.value,
                                                        })),
                                                      children: [
                                                        jsx("option", { value: "", children: `请选择${lbl}` }),
                                                        ...pSchema.enum.map((ev) =>
                                                          jsx("option", { value: String(ev), children: String(ev) }, String(ev))
                                                        ),
                                                      ],
                                                    })
                                                  : (() => {
                                                      const isNum =
                                                        pSchema.type === "integer" ||
                                                        pSchema.type === "number";
                                                      const lblKey = `${pName} ${lbl}`;
                                                      const isDateOnly =
                                                        !isNum &&
                                                        /(日期|date)/i.test(lblKey) &&
                                                        !/(时间|time|时长|天数)/i.test(lblKey);
                                                      const isDateTime =
                                                        !isNum &&
                                                        !isDateOnly &&
                                                        /(时间|time)/i.test(lblKey) &&
                                                        !/(时长|小时|分钟|天数|工期|duration|hours)/i.test(lblKey);
                                                      const isLongOrIdentity =
                                                        isNum ||
                                                        isCreatePk ||
                                                        isDateOnly ||
                                                        isDateTime ||
                                                        /(描述|备注|原因|说明|方案|意见|记录|结论|地址|项目|姓名|名称|电话|手机|车牌|编号|单号|desc|note|reason|name|phone|plate|addr)/i.test(
                                                          lblKey
                                                        );
                                                      // Domain-agnostic quick-pick options inferred strictly from existing records & schema/guard hints
                                                      const quickChoices = [];
                                                      if (!isLongOrIdentity) {
                                                        const seenChoices = new Set();
                                                        const addChoice = (raw) => {
                                                          const v = String(raw || "").trim();
                                                          if (
                                                            !v ||
                                                            v.length > 10 ||
                                                            seenChoices.has(v) ||
                                                            /^[A-Z]{2,8}[-_]\d+$/i.test(v) ||
                                                            /^\d{4}-\d{2}/.test(v) ||
                                                            /^(?:无|空|暂无|未填写|未填|未定|待定|待查|待检|待检查|待填写|待填|待补充|待补|待确认|待核实|待录入|待处理|N\/A|none|null|tbd)$/i.test(v)
                                                          ) {
                                                            return;
                                                          }
                                                          seenChoices.add(v);
                                                          quickChoices.push(v);
                                                        };
                                                        const matchingRoleObj = (snap?.roles || []).find(
                                                          (r) =>
                                                            r.kind !== "external" &&
                                                            r.name !== "admin" &&
                                                            r.display_label &&
                                                            (lbl === r.display_label || lbl.includes(r.display_label))
                                                        );
                                                        if (matchingRoleObj) {
                                                          for (const da of snap?.demo_actors || []) {
                                                            if (da.role === matchingRoleObj.name && da.display_name) {
                                                              addChoice(da.display_name);
                                                            }
                                                          }
                                                        }
                                                        const otRows = primaryOtDef?.name
                                                          ? snap?.visible_records_by_type?.[primaryOtDef.name] || []
                                                          : [];
                                                        for (const r of otRows) {
                                                          if (r && typeof r[pName] === "string") addChoice(r[pName]);
                                                        }
                                                        if (!matchingRoleObj) {
                                                          // ONLY scan field description + guards specifically bound to THIS field `pName`!
                                                          const fieldGuards = (activeActionDef?.guards || []).filter(
                                                            (g) => g.field === pName
                                                          );
                                                          const hintSources = [
                                                            pSchema.description || "",
                                                            ...fieldGuards.map(
                                                              (g) => `${g.message || ""} ${g.summary_zh || ""}`
                                                            ),
                                                          ].join(" ");
                                                          // Extract explicit slash/dunhao enumerated choices like 现金/微信/刷卡 or 微信 / 支付宝 / 现金 / 刷卡
                                                          const enumRe =
                                                            /([\u4e00-\u9fa5A-Za-z]{2,6}(?:\s*[/、]\s*[\u4e00-\u9fa5A-Za-z]{2,6}){1,5})/g;
                                                          let m;
                                                          while ((m = enumRe.exec(hintSources)) !== null) {
                                                            const parts = m[1].split(/\s*[/、]\s*/);
                                                            if (parts.length >= 2 && parts.every((x) => x.length <= 6)) {
                                                              parts.forEach(addChoice);
                                                            }
                                                          }
                                                          // Extract quoted option terms like 「...」 mentioned in THIS field's own description/guard
                                                          const quotedRe = /[「『“"]([\u4e00-\u9fa5A-Za-z0-9]{2,8})[」』”"]/g;
                                                          let qm;
                                                          while ((qm = quotedRe.exec(hintSources)) !== null) {
                                                            if (qm[1] !== lbl && !/状态|字段|记录|对象/.test(qm[1])) {
                                                              addChoice(qm[1]);
                                                            }
                                                          }
                                                        }
                                                      }
                                                      const showChips =
                                                        quickChoices.length >= 1 && quickChoices.length <= 6;
                                                      const fillNow = () => {
                                                        const d = new Date();
                                                        const pad = (n) => String(n).padStart(2, "0");
                                                        const ymd = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
                                                        const val = isDateOnly
                                                          ? ymd
                                                          : `${ymd} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
                                                        setFormValues((prev) => ({ ...prev, [pName]: val }));
                                                      };
                                                      const isMultilineText =
                                                        !isNum &&
                                                        !isCreatePk &&
                                                        !isDateOnly &&
                                                        !isDateTime &&
                                                        /(记录|诊断|结论|病历|处置|摘要|医嘱|说明|备注|描述|详情|意见|record|diagnosis|summary|note|desc)/i.test(
                                                          lblKey
                                                        );
                                                      return jsxs("div", {
                                                        style: { display: "flex", flexDirection: "column", gap: "4px" },
                                                        children: [
                                                          jsxs("div", {
                                                            style: { display: "flex", gap: "4px", alignItems: isMultilineText ? "stretch" : "center" },
                                                            children: [
                                                              isMultilineText
                                                                ? jsx("textarea", {
                                                                    rows: 3,
                                                                    className: "oo-input",
                                                                    "data-oo-param-input": pName,
                                                                    "aria-invalid": isFieldInvalid ? "true" : undefined,
                                                                    style: {
                                                                      resize: "vertical",
                                                                      minHeight: "64px",
                                                                      ...(isFieldInvalid
                                                                        ? {
                                                                            borderColor: "#ef4444",
                                                                            background: "#fef2f2",
                                                                            boxShadow: "0 0 0 2px rgba(239,68,68,0.12)",
                                                                          }
                                                                        : {}),
                                                                    },
                                                                    placeholder: showChips
                                                                      ? `输入或点下方选项（如 ${quickChoices[0]}）`
                                                                      : lbl,
                                                                    value: String(formValues[pName] ?? ""),
                                                                    onChange: (e) => {
                                                                      setFormValues((prev) => ({
                                                                        ...prev,
                                                                        [pName]: e.target.value,
                                                                      }));
                                                                      if (isFieldInvalid) {
                                                                        setInvalidFields((prev) =>
                                                                          prev.filter((x) => x !== pName)
                                                                        );
                                                                      }
                                                                    },
                                                                  })
                                                                : jsx("input", {
                                                                    type: isNum ? "number" : "text",
                                                                    className: "oo-input",
                                                                    "data-oo-param-input": pName,
                                                                    "aria-invalid": isFieldInvalid ? "true" : undefined,
                                                                    style: isFieldInvalid
                                                                      ? {
                                                                          borderColor: "#ef4444",
                                                                          background: "#fef2f2",
                                                                          boxShadow: "0 0 0 2px rgba(239,68,68,0.12)",
                                                                        }
                                                                      : undefined,
                                                                    placeholder: isCreatePk
                                                                      ? "留空由系统自动编号"
                                                                      : showChips
                                                                        ? `输入或点下方选项（如 ${quickChoices[0]}）`
                                                                        : lbl,
                                                                    value: String(formValues[pName] ?? ""),
                                                                    onChange: (e) => {
                                                                      setFormValues((prev) => ({
                                                                        ...prev,
                                                                        [pName]: e.target.value,
                                                                      }));
                                                                      if (isFieldInvalid) {
                                                                        setInvalidFields((prev) =>
                                                                          prev.filter((x) => x !== pName)
                                                                        );
                                                                      }
                                                                    },
                                                                  }),
                                                              isDateOnly || isDateTime
                                                                ? jsx("button", {
                                                                    type: "button",
                                                                    className: "oo-btn",
                                                                    style: {
                                                                      whiteSpace: "nowrap",
                                                                      padding: "5px 8px",
                                                                      fontSize: "11.5px",
                                                                    },
                                                                    onClick: fillNow,
                                                                    children: isDateOnly ? "📅 填今天" : "🕒 填当前时间",
                                                                  })
                                                                : null,
                                                            ],
                                                          }),
                                                          isFieldInvalid
                                                            ? jsx("div", {
                                                                style: {
                                                                  fontSize: "11px",
                                                                  color: "#dc2626",
                                                                  fontWeight: 600,
                                                                },
                                                                children: fieldInvalidMsg
                                                                  ? `⚠ ${fieldInvalidMsg}`
                                                                  : `⚠ 请检查或补充「${lbl}」`,
                                                              })
                                                            : null,
                                                          showChips
                                                            ? jsxs("div", {
                                                                style: {
                                                                  display: "flex",
                                                                  flexWrap: "wrap",
                                                                  gap: "4px",
                                                                  alignItems: "center",
                                                                },
                                                                children: [
                                                                  jsx("span", {
                                                                    style: { fontSize: "11px", color: "#64748b" },
                                                                    children: "常用：",
                                                                  }),
                                                                  ...quickChoices.map((ch) =>
                                                                    jsx(
                                                                      "button",
                                                                      {
                                                                        type: "button",
                                                                        className: "oo-pill-choice",
                                                                        "data-active": String(
                                                                          String(formValues[pName] ?? "") === ch
                                                                        ),
                                                                        style: {
                                                                          padding: "1px 8px",
                                                                          fontSize: "11px",
                                                                        },
                                                                        onClick: () =>
                                                                          setFormValues((prev) => ({
                                                                            ...prev,
                                                                            [pName]: ch,
                                                                          })),
                                                                        children: ch,
                                                                      },
                                                                      `qc-${pName}-${ch}`
                                                                    )
                                                                  ),
                                                                ],
                                                              })
                                                            : null,
                                                        ],
                                                      });
                                                    })(),
                                          ],
                                        },
                                        pName
                                      );
                                    };
                                    const isPreBlockedReadonly = (() => {
                                      if (!activeActionDef || !selectedTargetRow || !currentActor || actionJustCompletedNoMore) {
                                        return false;
                                      }
                                      if (currentActor.role === "admin") return false;
                                      const editPropsCheck = activeActionDef.params_schema?.properties || {};
                                      for (const g of activeActionDef.guards || []) {
                                        if (g.kind !== "field_threshold" || !g.field) continue;
                                        if (Object.prototype.hasOwnProperty.call(editPropsCheck, g.field)) continue;
                                        if ((g.bypass_roles || []).includes(currentActor.role)) continue;
                                        const rawVal = selectedTargetRow[g.field];
                                        const num = Number(rawVal);
                                        if (rawVal === undefined || rawVal === null || rawVal === "" || Number.isNaN(num)) {
                                          continue;
                                        }
                                        const thr = Number(g.value);
                                        if (
                                          (g.op === "le" && !(num <= thr)) ||
                                          (g.op === "lt" && !(num < thr)) ||
                                          (g.op === "ge" && !(num >= thr)) ||
                                          (g.op === "gt" && !(num > thr))
                                        ) {
                                          return true;
                                        }
                                      }
                                      return false;
                                    })();
                                    return jsxs(Fragment, {
                                      children: [
                                        intakeEntries.length > 0
                                          ? jsx("div", {
                                              className: "oo-form-grid",
                                              children: intakeEntries.map(renderParamField),
                                            })
                                          : isLockedSingle &&
                                              isExistingTargetAction &&
                                              !actionJustCompletedNoMore &&
                                              !isPreBlockedReadonly
                                            ? jsx("div", {
                                                "data-oo-zero-input-confirm": "true",
                                                style: {
                                                  padding: "8px 10px",
                                                  marginBottom: "8px",
                                                  borderRadius: "7px",
                                                  background: "#f8fafc",
                                                  border: "1px solid #e2e8f0",
                                                  fontSize: "12px",
                                                  color: "#334155",
                                                },
                                                children: `已选定「${String(
                                                  formValues[pkField] || initialData?.prefill_params?.[pkField] || ""
                                                )}」，本步骤无需额外填写信息，确认后直接点击下方按钮即可${
                                                  activeActionDef?.action_kind === "transition" && activeActionDef?.to_status
                                                    ? `推进至「${fmtSt(activeActionDef.to_status)}」`
                                                    : "完成办理"
                                                }。`,
                                              })
                                            : null,
                                        deferredEntries.length > 0
                                          ? jsxs("div", {
                                              style: { marginBottom: "10px" },
                                              children: [
                                                jsx("button", {
                                                  type: "button",
                                                  className: "oo-btn",
                                                  "data-oo-toggle-deferred-fields": "true",
                                                  style: {
                                                    padding: "3px 9px",
                                                    fontSize: "11.5px",
                                                    color: "#64748b",
                                                    background: "#ffffff",
                                                  },
                                                  onClick: () => setShowOptionalCreateFields((v) => !v),
                                                  children: showOptionalCreateFields
                                                    ? `▾ 收起后续环节可选字段 (${deferredEntries.length} 项)`
                                                    : `▸ 展开后续环节可选字段（${deferredEntries
                                                        .slice(0, 4)
                                                        .map(([pn, ps]) => getParamLabel(pn, ps))
                                                        .join("、")}${
                                                        deferredEntries.length > 4
                                                          ? ` 等 ${deferredEntries.length} 项`
                                                          : ""
                                                      }，登记时可留空）`,
                                                }),
                                                showOptionalCreateFields
                                                  ? jsx("div", {
                                                      className: "oo-form-grid",
                                                      style: {
                                                        marginTop: "8px",
                                                        padding: "10px",
                                                        borderRadius: "8px",
                                                        background: "#f8fafc",
                                                        border: "1px dashed #cbd5e1",
                                                      },
                                                      children: deferredEntries.map(renderParamField),
                                                    })
                                                  : null,
                                              ],
                                            })
                                          : null,
                                      ],
                                    });
                                  })()
                                : null,
                              switchedActorNotice && !actionJustCompletedNoMore
                                ? jsx("div", {
                                    "data-oo-actor-switched-notice": switchedActorNotice.actorId,
                                    style: {
                                      padding: "7px 10px",
                                      borderRadius: "7px",
                                      background: "#eff6ff",
                                      border: "1px solid #93c5fd",
                                      color: "#1e40af",
                                      fontSize: "12px",
                                      fontWeight: 600,
                                    },
                                    children: `✅ 已切换为「${switchedActorNotice.name}${
                                      switchedActorNotice.roleLabel
                                        ? ` · ${switchedActorNotice.roleLabel}`
                                        : ""
                                    }」，已保留您填写的内容，请直接点击「✓ 提交办理」`,
                                  })
                                : null,
                              (() => {
                                // Pre-submit gate check: if a read-only threshold guard on the live record ALREADY blocks currentActor
                                // (and the guarded field is NOT an editable input of this action), don't show a misleading bright-blue Submit button!
                                // Instead disable submit and surface a primary 1-click escalation switch CTA!
                                const preBlockedEscalation = (() => {
                                  if (!activeActionDef || !selectedTargetRow || !currentActor || actionJustCompletedNoMore) {
                                    return null;
                                  }
                                  if (currentActor.role === "admin") return null;
                                  const editProps = activeActionDef.params_schema?.properties || {};
                                  for (const g of activeActionDef.guards || []) {
                                    if (g.kind !== "field_threshold" || !g.field) continue;
                                    if (Object.prototype.hasOwnProperty.call(editProps, g.field)) continue;
                                    const byp = g.bypass_roles || [];
                                    if (byp.includes(currentActor.role)) continue;
                                    const rawVal = selectedTargetRow[g.field];
                                    const num = Number(rawVal);
                                    if (rawVal === undefined || rawVal === null || rawVal === "" || Number.isNaN(num)) {
                                      continue;
                                    }
                                    const thr = Number(g.value);
                                    let violated = false;
                                    if (g.op === "le") violated = !(num <= thr);
                                    else if (g.op === "lt") violated = !(num < thr);
                                    else if (g.op === "ge") violated = !(num >= thr);
                                    else if (g.op === "gt") violated = !(num > thr);
                                    if (!violated) continue;
                                    const targetActor =
                                      (snap?.demo_actors || []).find(
                                        (a) =>
                                          a.actor_id !== "act-admin" &&
                                          a.role !== "admin" &&
                                          a.actor_id !== currentActor.actor_id &&
                                          byp.includes(a.role) &&
                                          (!activeActionDef.allowed_roles?.length ||
                                            activeActionDef.allowed_roles.includes(a.role))
                                      ) || null;
                                    const fLbl =
                                      resolveFieldLabelZh(snap, g.field, primaryOtDef) || g.field;
                                    const roleLbl =
                                      targetActor?.role_label ||
                                      (g.bypass_role_labels || [])[0] ||
                                      "";
                                    // When this action has NO bypass_roles (or no eligible bypass actor), look for a sibling
                                    // escalation/approval action from the same status on the same object that IS permitted!
                                    const siblingAction = !targetActor
                                      ? (() => {
                                          const stFld = primaryOtDef?.status_field || "status";
                                          const curStVal = String(selectedTargetRow?.[stFld] ?? "");
                                          const cands = (snap?.actions || []).filter((a) => {
                                            if (a.name === activeActionDef.name) return false;
                                            if (a.action_kind !== "transition") return false;
                                            if (a.primary_object_type !== activeActionDef.primary_object_type) return false;
                                            if (
                                              curStVal &&
                                              Array.isArray(a.from_statuses) &&
                                              a.from_statuses.length > 0 &&
                                              !a.from_statuses.includes(curStVal)
                                            ) {
                                              return false;
                                            }
                                            if (
                                              Array.isArray(a.allowed_roles) &&
                                              a.allowed_roles.length > 0 &&
                                              !a.allowed_roles.includes(currentActor.role)
                                            ) {
                                              return false;
                                            }
                                            // Candidate must NOT itself be blocked by a read-only threshold guard
                                            const aEditProps = a.params_schema?.properties || {};
                                            for (const ag of a.guards || []) {
                                              if (ag.kind !== "field_threshold" || !ag.field) continue;
                                              if (Object.prototype.hasOwnProperty.call(aEditProps, ag.field)) continue;
                                              if ((ag.bypass_roles || []).includes(currentActor.role)) continue;
                                              const rv = selectedTargetRow?.[ag.field];
                                              const av = Number(rv);
                                              if (rv === undefined || rv === null || rv === "" || Number.isNaN(av)) continue;
                                              const at = Number(ag.value);
                                              if (
                                                (ag.op === "le" && !(av <= at)) ||
                                                (ag.op === "lt" && !(av < at)) ||
                                                (ag.op === "ge" && !(av >= at)) ||
                                                (ag.op === "gt" && !(av > at))
                                              ) {
                                                return false;
                                              }
                                            }
                                            return true;
                                          });
                                          if (cands.length === 0) return null;
                                          const scoreCand = (a) => {
                                            let sc = 0;
                                            if ((a.guards || []).some((ag) => ag.kind === "field_threshold" && ag.field === g.field)) {
                                              sc += 10;
                                            }
                                            const txt = `${a.display_label || ""} ${a.to_status || ""} ${a.name || ""}`;
                                            if (/审批|上报|送审|复核|核准|报批|approv|escalat/i.test(txt)) {
                                              sc += 6;
                                            }
                                            return sc;
                                          };
                                          cands.sort((x, y) => scoreCand(y) - scoreCand(x));
                                          return cands[0] || null;
                                        })()
                                      : null;
                                    return {
                                      guard: g,
                                      fieldLabel: fLbl,
                                      currentValue: num,
                                      targetActor,
                                      siblingAction,
                                      roleLabel: roleLbl || "授权审批路径",
                                    };
                                  }
                                  return null;
                                })();

                                if (preBlockedEscalation) {
                                  const {
                                    guard: pg,
                                    fieldLabel,
                                    currentValue,
                                    targetActor,
                                    siblingAction,
                                    roleLabel,
                                  } = preBlockedEscalation;
                                  return jsxs("div", {
                                    "data-oo-preblocked-escalation": "true",
                                    style: {
                                      display: "flex",
                                      flexDirection: "column",
                                      gap: "8px",
                                      padding: "9px 11px",
                                      borderRadius: "8px",
                                      background: "#fef2f2",
                                      border: "1px solid #fecaca",
                                    },
                                    children: [
                                      jsx("div", {
                                        style: { fontSize: "12px", fontWeight: 600, color: "#991b1b" },
                                        children:
                                          !targetActor && siblingAction
                                            ? `🔒 当前「${fieldLabel}」为 ${currentValue}（${
                                                pg.summary_zh || pg.message || "超出直接放行限额"
                                              }），不可直接办理「${activeActionDef?.display_label || ""}」，请改用「${
                                                siblingAction.display_label || siblingAction.name
                                              }」。`
                                            : `🔒 当前「${fieldLabel}」为 ${currentValue}（${
                                                pg.summary_zh || pg.message || `需由${roleLabel}核准`
                                              }），「${currentActor.role_label}」无权直接提交。`,
                                      }),
                                      jsxs("div", {
                                        style: { display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" },
                                        children: [
                                          targetActor
                                            ? jsx("button", {
                                                type: "button",
                                                className: "oo-btn oo-btn-primary",
                                                "data-oo-preblocked-switch-actor": targetActor.actor_id,
                                                onClick: () => {
                                                  setPersonaKey(`int:${targetActor.actor_id}`);
                                                  setReceipts([]);
                                                  setInvalidFields([]);
                                                  setInvalidReasons({});
                                                  setSwitchedActorNotice({
                                                    actorId: targetActor.actor_id,
                                                    name: targetActor.display_name || targetActor.actor_id,
                                                    roleLabel: targetActor.role_label || "",
                                                  });
                                                  if (typeof onSwitchActor === "function") {
                                                    onSwitchActor(targetActor.actor_id);
                                                  }
                                                },
                                                children: `🔄 切换为「${targetActor.display_name} · ${targetActor.role_label}」核准办理`,
                                              })
                                            : siblingAction
                                              ? jsx("button", {
                                                  type: "button",
                                                  className: "oo-btn oo-btn-primary",
                                                  "data-oo-preblocked-switch-action": siblingAction.name,
                                                  onClick: () => {
                                                    switchCarryDraftRef.current = {
                                                      targetId: String(currentTargetPkVal ?? ""),
                                                      values: { ...formValues },
                                                    };
                                                    setSelectedAction(siblingAction.name);
                                                    setReceipts([]);
                                                    setInvalidFields([]);
                                                    setInvalidReasons({});
                                                    setConfirmDestructive(false);
                                                    if (typeof onSwitchAction === "function") {
                                                      onSwitchAction(siblingAction.name);
                                                    }
                                                  },
                                                  children: `➡️ 改用「${
                                                    siblingAction.display_label || siblingAction.name
                                                  }」办理`,
                                                })
                                              : null,
                                          jsx("button", {
                                            type: "button",
                                            className: "oo-btn",
                                            "data-oo-submit-action": "commit",
                                            disabled: true,
                                            children:
                                              !targetActor && siblingAction
                                                ? `🔒 当前超限，请改用「${siblingAction.display_label || siblingAction.name}」`
                                                : `🔒 需「${roleLabel}」核准后方可提交`,
                                          }),
                                        ],
                                      }),
                                    ],
                                  });
                                }

                                return jsxs("div", {
                                  style: { display: "flex", gap: "8px", alignItems: "center" },
                                  children: [
                                    (() => {
                                      const destructive = isDestructiveAction(activeActionDef);
                                      if (destructive && confirmDestructive && !busy && !actionJustCompletedNoMore) {
                                        return jsxs(Fragment, {
                                          children: [
                                            jsx("button", {
                                              type: "button",
                                              className: "oo-btn",
                                              "data-oo-submit-action": "commit",
                                              style: {
                                                background: "#dc2626",
                                                borderColor: "#dc2626",
                                                color: "#ffffff",
                                                fontWeight: 700,
                                              },
                                              onClick: () => {
                                                setConfirmDestructive(false);
                                                submitInternalAction(false);
                                              },
                                              children: `⚠️ 确认执行「${activeActionDef?.display_label || "撤销"}」`,
                                            }),
                                            jsx("button", {
                                              type: "button",
                                              className: "oo-btn",
                                              onClick: () => setConfirmDestructive(false),
                                              children: "暂不执行",
                                            }),
                                          ],
                                        });
                                      }
                                      return jsx("button", {
                                        type: "button",
                                        className: destructive ? "oo-btn" : "oo-btn oo-btn-primary",
                                        "data-oo-submit-action": "commit",
                                        style: destructive
                                          ? {
                                              background: "#fef2f2",
                                              borderColor: "#fca5a5",
                                              color: "#b91c1c",
                                              fontWeight: 600,
                                            }
                                          : undefined,
                                        disabled: busy || !activeActionDef || actionJustCompletedNoMore,
                                        onClick: () => {
                                          if (destructive) {
                                            setConfirmDestructive(true);
                                          } else {
                                            submitInternalAction(false);
                                          }
                                        },
                                        children: busy
                                          ? "办理中..."
                                          : actionJustCompletedNoMore
                                            ? "✓ 本项已办结"
                                            : destructive
                                              ? `⚠️ ${activeActionDef?.display_label || "提交办理"}`
                                              : "✓ 提交办理",
                                      });
                                    })(),
                                    jsx("button", {
                                      type: "button",
                                      className: "oo-btn",
                                      "data-oo-submit-action": "dry_run",
                                      disabled: busy || !activeActionDef || actionJustCompletedNoMore,
                                      onClick: () => submitInternalAction(true),
                                      children: "🧪 模拟试跑（不保存）",
                                    }),
                                    snap?.active_instance?.kind !== "scratch" && !actionJustCompletedNoMore
                                      ? jsx("span", {
                                          style: { fontSize: "11.5px", color: "#64748b" },
                                          children: "当前为正式账本，提交将直接生效（想先练手可切顶部「演练账本」或点「模拟试跑」）",
                                        })
                                      : null,
                                  ],
                                });
                              })(),
                            ],
                          }),
                    ],
                  })
                    : null,
                  receipts.length > 0
                    ? jsx("div", {
                        ref: receiptWrapRef,
                        style: { marginBottom: "12px" },
                        children: receipts.map((r, idx) =>
                          jsx(
                            OoReceiptBanner,
                            {
                              receipt: r,
                              actions: snap.actions,
                              snap,
                              onSwitchAction: (nextActName) => {
                                if (!nextActName) return;
                                switchCarryDraftRef.current = {
                                  targetId: String(currentTargetPkVal ?? ""),
                                  values: { ...formValues },
                                };
                                setSelectedAction(nextActName);
                                setJustCommittedInfo(null);
                                setReceipts([]);
                                setInvalidFields([]);
                                setInvalidReasons({});
                                setConfirmDestructive(false);
                                if (typeof onSwitchAction === "function") {
                                  onSwitchAction(nextActName);
                                }
                              },
                              onSwitchActor: (nextAid) => {
                                const nextObj = (snap?.demo_actors || []).find(
                                  (a) => a.actor_id === nextAid
                                );
                                setPersonaKey(`int:${nextAid}`);
                                setReceipts([]);
                                setInvalidFields([]);
                                setInvalidReasons({});
                                setSwitchedActorNotice({
                                  actorId: nextAid,
                                  name: nextObj?.display_name || nextAid,
                                  roleLabel: nextObj?.role_label || "",
                                });
                                if (typeof onSwitchActor === "function") {
                                  onSwitchActor(nextAid);
                                }
                              },
                            },
                            idx
                          )
                        ),
                      })
                    : null,
                  // 2) Live RLS & Masked Domain Object Instances + Inbox (click row to prefill PK!)
                  !embedded
                    ? jsxs("div", {
                    children: [
                      jsxs("div", {
                        style: {
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          gap: "8px",
                          marginBottom: "6px",
                          flexWrap: "wrap",
                        },
                        children: [
                          jsxs("span", {
                            style: { fontSize: "12px", fontWeight: 700, color: "#334155" },
                            children: [
                              `👁️ 当前账号可见业务记录`,
                              currentActor
                                ? `（权限范围：${(currentActor.clearance_tags || [])
                                    .map((t) => formatClearanceTagZh(snap, t))
                                    .join("、")} · 点击行自动带入编号）`
                                : "",
                            ],
                          }),
                          jsxs("div", {
                            className: "oo-seg",
                            children: [
                              ...domainOts.map((o) =>
                                jsx(
                                  "button",
                                  {
                                    type: "button",
                                    className: "oo-seg-btn",
                                    "data-active": String(selectedRecordOt === o.name),
                                    onClick: () => setSelectedRecordOt(o.name),
                                    children: `${o.display_label} (${
                                      snap.visible_counts_by_type?.[o.name] ??
                                      (snap.visible_records_by_type?.[o.name] || []).length
                                    })`,
                                  },
                                  o.name
                                )
                              ),
                              jsx("button", {
                                type: "button",
                                className: "oo-seg-btn",
                                "data-active": String(selectedRecordOt === "__INBOX__"),
                                onClick: () => setSelectedRecordOt("__INBOX__"),
                                children: `📥 待办收件箱 (${(snap.inbox_items || []).length})`,
                              }),
                            ],
                          }),
                        ],
                      }),
                      selectedRecordOt === "__INBOX__"
                        ? (snap.inbox_items || []).length === 0
                          ? jsx("div", {
                              style: {
                                padding: "8px 10px",
                                background: "#f8fafc",
                                borderRadius: "8px",
                                color: "#64748b",
                                fontSize: "12px",
                              },
                              children: "当前岗位收件箱暂无待办协同事项。",
                            })
                          : jsxs("div", {
                              style: { display: "flex", flexDirection: "column", gap: "8px" },
                              children: [
                                inlineInboxNotice
                                  ? jsx("div", {
                                      style: {
                                        padding: "6px 10px",
                                        borderRadius: "8px",
                                        fontSize: "12px",
                                        fontWeight: 600,
                                        background: inlineInboxNotice.ok ? "#ecfdf5" : "#fef2f2",
                                        color: inlineInboxNotice.ok ? "#065f46" : "#991b1b",
                                        border: `1px solid ${inlineInboxNotice.ok ? "#a7f3d0" : "#fecaca"}`,
                                      },
                                      children: inlineInboxNotice.text,
                                    })
                                  : null,
                                jsx("table", {
                                  className: "oo-table",
                                  children: [
                                    jsx("thead", {
                                      children: jsxs("tr", {
                                        children: [
                                          jsx("th", { children: "事项编号" }),
                                          jsx("th", { children: "发起方" }),
                                          jsx("th", { children: "诉求摘要" }),
                                          jsx("th", { children: "状态" }),
                                          jsx("th", { children: "操作" }),
                                        ],
                                      }),
                                    }),
                                    jsx("tbody", {
                                      children: (snap.inbox_items || []).map((wi) => {
                                        const rawReq = String(wi.requester_actor_id || "");
                                        const extName = rawReq.startsWith("ext:")
                                          ? rawReq.slice(4)
                                          : rawReq.startsWith("ext-")
                                            ? rawReq.slice(4)
                                            : rawReq;
                                        const extRoleObj = (snap.external_roles || []).find(
                                          (er) => er.name === extName
                                        );
                                        const intActObj = (snap.demo_actors || []).find(
                                          (da) => da.actor_id === rawReq
                                        );
                                        const reqLabel =
                                          extRoleObj?.display_label ||
                                          intActObj?.display_name ||
                                          (extName && !extName.includes("_") ? extName : "外部发起方");
                                        const wiStMap = {
                                          OPEN: "待受理",
                                          CLAIMED: "已认领",
                                          IN_PROGRESS: "处理中",
                                          COMPLETED: "已完成",
                                          REJECTED: "已驳回",
                                          RESOLVED: "已办结",
                                          CLOSED: "已关闭",
                                        };
                                        const wiStZh = wi.status_label || wiStMap[wi.status] || fmtSt(wi.status);
                                        const isBusyWi = inlineInboxBusyId === wi.item_id;
                                        const runInlineResolve = async (decision) => {
                                          setInlineInboxBusyId(wi.item_id);
                                          setInlineInboxNotice(null);
                                          try {
                                            const resp = await fetch(`${baseUrl}/api/builder/studio/inbox/resolve`, {
                                              method: "POST",
                                              headers: { "Content-Type": "application/json" },
                                              body: JSON.stringify({
                                                item_id: wi.item_id,
                                                decision,
                                                actor_id: currentActor?.actor_id || "",
                                                instance_id: snap?.active_instance?.instance_id || "",
                                              }),
                                            });
                                            const body = await resp.json();
                                            if (!resp.ok || !body?.ok) {
                                              setInlineInboxNotice({
                                                ok: false,
                                                text: `🛑 ${body?.business_hint || body?.error || body?.message || "办理失败"}`,
                                              });
                                            } else {
                                              setInlineInboxNotice({
                                                ok: true,
                                                text: `✅ ${body.message || "办理完成"}`,
                                              });
                                              try {
                                                window.dispatchEvent(new CustomEvent("oo:studio-state-changed"));
                                              } catch {}
                                              await refreshState(currentActor?.actor_id);
                                              if (typeof onActionCommitted === "function") {
                                                onActionCommitted(body);
                                              }
                                            }
                                          } catch (err) {
                                            setInlineInboxNotice({
                                              ok: false,
                                              text: `🛑 ${err?.message || String(err)}`,
                                            });
                                          } finally {
                                            setInlineInboxBusyId("");
                                          }
                                        };
                                        return jsxs(
                                          "tr",
                                          {
                                            children: [
                                              jsx("td", { children: wi.item_id }),
                                              jsx("td", { children: reqLabel }),
                                              jsx("td", {
                                                children:
                                                  Array.isArray(wi.requested_params_preview) && wi.requested_params_preview.length > 0
                                                    ? `${wi.title || wi.requested_action_label || ""}（${wi.requested_params_preview
                                                        .map((p) => `${p.label}:${p.value}`)
                                                        .join("，")}）`
                                                    : wi.title || wi.external_ref,
                                              }),
                                              jsx("td", {
                                                children: jsx("span", {
                                                  className: "oo-badge oo-badge-info",
                                                  children: wiStZh,
                                                }),
                                              }),
                                              jsx("td", {
                                                children:
                                                  wi.can_complete || wi.can_reject
                                                    ? jsxs("div", {
                                                        style: { display: "flex", gap: "4px", flexWrap: "wrap" },
                                                        children: [
                                                          wi.can_complete
                                                            ? jsx("button", {
                                                                type: "button",
                                                                className: "oo-btn oo-btn-primary",
                                                                disabled: isBusyWi,
                                                                style: { padding: "2px 8px", fontSize: "11px" },
                                                                onClick: () => runInlineResolve("complete"),
                                                                children: isBusyWi
                                                                  ? "处理中..."
                                                                  : String(wi.card_kind || "").toUpperCase() === "APPROVAL"
                                                                    ? "核准并执行"
                                                                    : wi.requested_action
                                                                      ? "办理并落单"
                                                                      : "标记办结",
                                                              })
                                                            : null,
                                                          wi.can_reject
                                                            ? jsx("button", {
                                                                type: "button",
                                                                className: "oo-btn",
                                                                disabled: isBusyWi,
                                                                style: { padding: "2px 8px", fontSize: "11px" },
                                                                onClick: () => runInlineResolve("reject"),
                                                                children: "驳回",
                                                              })
                                                            : null,
                                                        ],
                                                      })
                                                    : jsx("span", {
                                                        style: { fontSize: "11.5px", color: "#94a3b8" },
                                                        children: wiStZh,
                                                      }),
                                              }),
                                            ],
                                          },
                                          wi.item_id
                                        );
                                      }),
                                    }),
                                  ],
                                }),
                              ],
                            })
                        : activeOtForTable
                          ? visibleRows.length === 0
                            ? jsx("div", {
                                style: {
                                  padding: "8px 10px",
                                  background: "#f8fafc",
                                  borderRadius: "8px",
                                  color: "#64748b",
                                  fontSize: "12px",
                                },
                                children: `当前身份下暂无可见的「${activeOtForTable.display_label}」记录（或受权限范围限制）。`,
                              })
                            : jsx("div", {
                                style: { overflowX: "auto", border: "1px solid #e2e8f0", borderRadius: "8px" },
                                children: jsx("table", {
                                  className: "oo-table",
                                  children: [
                                    jsx("thead", {
                                      children: jsx("tr", {
                                        children: (activeOtForTable.fields || []).map((f) =>
                                          jsx(
                                            "th",
                                            {
                                              children: `${
                                                f.is_primary_key && (!f.display_label || f.display_label === f.name)
                                                  ? `${activeOtForTable.display_label}编号`
                                                  : f.display_label || f.name
                                              }${
                                                f.masked &&
                                                !(currentActor && (f.masked_allowed_roles || []).includes(currentActor.role))
                                                  ? " 🔒"
                                                  : ""
                                              }`,
                                            },
                                            f.name
                                          )
                                        ),
                                      }),
                                    }),
                                    jsx("tbody", {
                                      children: visibleRows.slice(0, 8).map((row, rIdx) => {
                                        const rowPk = row[activeOtForTable.primary_key];
                                        return jsx(
                                          "tr",
                                          {
                                            style: { cursor: "pointer" },
                                            onClick: () => {
                                              if (!activeActionDef || !rowPk) return;
                                              const matchParam = Object.entries(
                                                activeActionDef.param_links || {}
                                              ).find(([, tgt]) => tgt === activeOtForTable.name)?.[0];
                                              if (matchParam) {
                                                setFormValues((prev) => ({ ...prev, [matchParam]: rowPk }));
                                              }
                                            },
                                            children: (activeOtForTable.fields || []).map((f) => {
                                              const val = row[f.name];
                                              const maskedForActor =
                                                f.masked &&
                                                currentActor &&
                                                !(f.masked_allowed_roles || []).includes(currentActor.role);
                                              return jsx(
                                                "td",
                                                {
                                                  children: maskedForActor
                                                    ? jsx("span", {
                                                        className: "oo-badge oo-badge-warn",
                                                        children: formatMaskedBadgeText(val),
                                                      })
                                                    : f.is_status_field
                                                      ? jsx("span", {
                                                          className: "oo-badge oo-badge-info",
                                                          children:
                                                            (snap.status_labels && snap.status_labels[val]) ||
                                                            String(val ?? ""),
                                                        })
                                                      : String(val ?? ""),
                                                },
                                                f.name
                                              );
                                            }),
                                          },
                                          rowPk || rIdx
                                        );
                                      }),
                                    }),
                                  ],
                                }),
                              })
                          : null,
                    ],
                  })
                    : null,
                ],
              }),
          isExternal && receipts.length > 0
            ? jsx("div", {
                style: { padding: "0 14px 14px" },
                children: receipts.map((r, idx) =>
                  jsx(OoReceiptBanner, { receipt: r, actions: snap.actions, snap }, idx)
                ),
              })
            : null,
        ],
      });
    }

    function RoleBlueprintPanel({ snapshot, isModal, baseUrl, onSnapUpdated }) {
      const [selectedRole, setSelectedRole] = useState("");
      const [roleScale, setRoleScale] = useState(1);
      const [editingSopRole, setEditingSopRole] = useState("");
      const [sopDraft, setSopDraft] = useState("");
      const [sopBusy, setSopBusy] = useState(false);
      const [sopFeedback, setSopFeedback] = useState("");

      const allRoles = useMemo(
        () => (Array.isArray(snapshot?.roles) ? snapshot.roles : []),
        [snapshot]
      );
      const roleLabels = useMemo(() => {
        const m = {};
        for (const r of allRoles) m[r.name] = r.display_label || r.name;
        return m;
      }, [allRoles]);

      const domainActions = useMemo(() => {
        const ots = snapshot?.object_types || [];
        const otOrder = {};
        const depthByOt = {};
        ots.forEach((o, i) => {
          otOrder[o.name] = i;
          const dm = {};
          const q = [];
          for (const s of o.initial_statuses || []) {
            dm[s] = 0;
            q.push(s);
          }
          while (q.length > 0) {
            const cur = q.shift();
            const d = dm[cur] ?? 0;
            for (const nxt of (o.transitions || {})[cur] || []) {
              if (dm[nxt] === undefined) {
                dm[nxt] = d + 1;
                q.push(nxt);
              }
            }
          }
          depthByOt[o.name] = dm;
        });
        const stl = snapshot?.status_labels || {};
        const isAbortAct = (a) => {
          const lbl = String(stl[a.to_status] || a.to_status || a.display_label || "");
          return /(取消|驳回|作废|拒绝|报废|终止|放弃|cancel|reject|void|abort)/i.test(lbl);
        };
        return (snapshot?.actions || [])
          .filter((a) => a.action_kind !== "work_item")
          .sort((a, b) => {
            const oa = otOrder[a.primary_object_type] ?? 99;
            const ob = otOrder[b.primary_object_type] ?? 99;
            if (oa !== ob) return oa - ob;
            const rank = (act) =>
              act.action_kind === "create"
                ? 0
                : act.action_kind === "transition"
                  ? isAbortAct(act)
                    ? 3
                    : 1
                  : act.action_kind === "update"
                    ? 2
                    : 3;
            const ra = rank(a);
            const rb = rank(b);
            if (ra !== rb) return ra - rb;
            if (ra === 1) {
              const dm = depthByOt[a.primary_object_type] || {};
              const da = Math.min(...(a.from_statuses || []).map((s) => dm[s] ?? 99), 99);
              const db = Math.min(...(b.from_statuses || []).map((s) => dm[s] ?? 99), 99);
              if (da !== db) return da - db;
            }
            return String(a.display_label || "").localeCompare(String(b.display_label || ""), "zh-CN");
          });
      }, [snapshot]);

      // Build per-role masked field visibility from object_types[*].fields
      const maskedFieldsByRole = useMemo(() => {
        const map = {};
        for (const r of allRoles) map[r.name] = [];
        for (const ot of snapshot?.object_types || []) {
          if (ot.name === "WorkItem") continue;
          for (const f of ot.fields || []) {
            if (!f.masked) continue;
            const allowed = Array.isArray(f.masked_allowed_roles) ? f.masked_allowed_roles : [];
            const label = `${ot.display_label}的${f.display_label || f.name}`;
            for (const r of allRoles) {
              if (r.name === "admin" || allowed.includes(r.name)) {
                map[r.name].push(label);
              }
            }
          }
        }
        return map;
      }, [snapshot, allRoles]);

      const hasAnyMaskedFields = useMemo(
        () =>
          (snapshot?.object_types || []).some(
            (ot) => ot.name !== "WorkItem" && (ot.fields || []).some((f) => f.masked)
          ),
        [snapshot]
      );

      const actionsForRole = useCallback(
        (r) => {
          if (r.kind === "external") return [];
          return domainActions.filter((a) => {
            if (!a.allowed_roles || a.allowed_roles.length === 0) return true;
            return a.allowed_roles.includes(r.name);
          });
        },
        [domainActions]
      );

      // Partition roles into 3 clear swimlanes for SVG topology (exclude admin from swimlane clutter unless sole role)
      const bizRoles = useMemo(() => {
        const nonAdmin = allRoles.filter((r) => r.name !== "admin");
        return nonAdmin.length > 0 ? nonAdmin : allRoles;
      }, [allRoles]);

      const winCol = useMemo(
        () => bizRoles.filter((r) => r.kind !== "external" && r.accepts_external),
        [bizRoles]
      );
      const extCol = useMemo(() => {
        const rawExt = bizRoles.filter((r) => r.kind === "external");
        const winRowIdx = new Map(winCol.map((w, i) => [w.name, i]));
        const bary = (r) => {
          const tgts = (r.allowed_target_roles || []).filter((t) => winRowIdx.has(t));
          if (tgts.length === 0) return 999;
          return tgts.reduce((s, t) => s + winRowIdx.get(t), 0) / tgts.length;
        };
        return [...rawExt].sort((a, b) => bary(a) - bary(b));
      }, [bizRoles, winCol]);
      // Discover threshold/override escalation relations (e.g. 服务顾问 -> 店长 via guard.bypass_roles)
      const overridePairs = useMemo(() => {
        const pairs = [];
        const seen = new Set();
        const winNames = new Set(winCol.map((r) => r.name));
        for (const act of domainActions) {
          for (const g of act.guards || []) {
            const byps = (g.bypass_roles || []).filter((x) => x && x !== "admin");
            if (byps.length === 0) continue;
            const regularRoles = (act.allowed_roles || []).filter(
              (x) => x && x !== "admin" && !byps.includes(x)
            );
            const sources =
              regularRoles.length > 0
                ? regularRoles
                : winCol.length > 0
                  ? [winCol[0].name]
                  : [];
            // Prefer window role as escalation anchor if present among regularRoles to avoid duplicate lines
            const preferredSrcs = sources.some((s) => winNames.has(s))
              ? sources.filter((s) => winNames.has(s))
              : sources.slice(0, 1);
            for (const src of preferredSrcs) {
              for (const b of byps) {
                if (src === b) continue;
                const key = `${src}=>${b}`;
                if (!seen.has(key)) {
                  seen.add(key);
                  pairs.push({ from: src, to: b });
                }
              }
            }
          }
        }
        return pairs;
      }, [domainActions, winCol]);

      const overrideTargetsByRole = useMemo(() => {
        const m = {};
        for (const p of overridePairs) {
          if (!m[p.from]) m[p.from] = [];
          if (!m[p.from].includes(p.to)) m[p.from].push(p.to);
        }
        return m;
      }, [overridePairs]);

      const backCol = useMemo(() => {
        const rawBack = bizRoles.filter((r) => r.kind !== "external" && !r.accepts_external);
        const winRowIdx = new Map(winCol.map((w, i) => [w.name, i]));
        const incomingWinRows = (r) => {
          const idxs = [];
          for (const w of winCol) {
            if ((w.allowed_delegate_roles || []).includes(r.name)) {
              idxs.push(winRowIdx.get(w.name));
            }
          }
          for (const ov of overridePairs) {
            if (ov.to === r.name && winRowIdx.has(ov.from)) {
              idxs.push(winRowIdx.get(ov.from));
            }
          }
          return idxs;
        };
        const bary = (r) => {
          const idxs = incomingWinRows(r);
          if (idxs.length === 0) return 999;
          return idxs.reduce((s, v) => s + v, 0) / idxs.length;
        };
        return [...rawBack].sort((a, b) => {
          const ba = bary(a);
          const bb = bary(b);
          if (ba !== bb) return ba - bb;
          return incomingWinRows(b).length - incomingWinRows(a).length;
        });
      }, [bizRoles, winCol, overridePairs]);

      const activeCols = useMemo(() => {
        const cols = [];
        if (extCol.length > 0) {
          cols.push({
            key: "external",
            title: "外部发起方",
            fill: "#fffbeb",
            stroke: "#f59e0b",
            pillBg: "#fef3c7",
            pillFg: "#92400e",
            items: extCol,
          });
        }
        if (winCol.length > 0) {
          cols.push({
            key: "window",
            title: "对外接待岗",
            fill: "#ecfdf5",
            stroke: "#10b981",
            pillBg: "#d1fae5",
            pillFg: "#065f46",
            items: winCol,
          });
        }
        if (backCol.length > 0) {
          cols.push({
            key: "backoffice",
            title: "内部专业与审批岗",
            fill: "#eff6ff",
            stroke: "#3b82f6",
            pillBg: "#dbeafe",
            pillFg: "#1e40af",
            items: backCol,
          });
        }
        return cols;
      }, [extCol, winCol, backCol]);

      // Compute deterministic SVG geometry
      const nodeW = 190;
      const nodeH = 56;
      const colGap = 132;
      const rowGap = 24;
      const padX = 36;
      const headerH = 44;
      const padBottom = 26;
      const maxRows = Math.max(...activeCols.map((c) => c.items.length), 1);
      const backNamesSet = new Set(backCol.map((r) => r.name));
      // Derive real FSM workflow handoff links ONLY for internal non-admin roles that have zero explicit delegate/override edges,
      // so operational roles (e.g. QC inspector) never float disconnected when they clearly receive work from an upstream stage!
      const connectedRoleSet = new Set();
      for (const r of bizRoles) {
        if (r.kind === "external") {
          for (const tgt of r.allowed_target_roles || []) {
            connectedRoleSet.add(r.name);
            connectedRoleSet.add(tgt);
          }
        }
        for (const dlg of r.allowed_delegate_roles || []) {
          if (r.name !== dlg) {
            connectedRoleSet.add(r.name);
            connectedRoleSet.add(dlg);
          }
        }
      }
      for (const ov of overridePairs) {
        connectedRoleSet.add(ov.from);
        connectedRoleSet.add(ov.to);
      }
      const handoffPairs = [];
      const handoffSeen = new Set();
      const bizRoleNames = new Set(bizRoles.map((r) => r.name));
      const domActsForHandoff = (snapshot?.actions || []).filter(
        (a) => a.action_kind === "transition" && a.primary_object_type && a.to_status
      );
      for (const r of bizRoles) {
        if (r.kind === "external" || r.name === "admin" || connectedRoleSet.has(r.name)) continue;
        const myActs = domActsForHandoff.filter(
          (a) => (a.allowed_roles || []).includes(r.name) && (a.from_statuses || []).length > 0
        );
        for (const myA of myActs) {
          for (const prevA of domActsForHandoff) {
            if (prevA.primary_object_type !== myA.primary_object_type) continue;
            if (!(myA.from_statuses || []).includes(prevA.to_status)) continue;
            for (const prevRole of prevA.allowed_roles || []) {
              if (
                prevRole !== r.name &&
                prevRole !== "admin" &&
                bizRoleNames.has(prevRole) &&
                !handoffSeen.has(`${prevRole}=>${r.name}`)
              ) {
                handoffSeen.add(`${prevRole}=>${r.name}`);
                handoffPairs.push({ from: prevRole, to: r.name });
              }
            }
          }
        }
      }
      const handoffTargetsByRole = {};
      const handoffSourcesByRole = {};
      for (const hp of handoffPairs) {
        (handoffTargetsByRole[hp.from] = handoffTargetsByRole[hp.from] || []).push(hp.to);
        (handoffSourcesByRole[hp.to] = handoffSourcesByRole[hp.to] || []).push(hp.from);
      }
      const hasRightColLoopEdge =
        overridePairs.some((p) => backNamesSet.has(p.from) && backNamesSet.has(p.to)) ||
        handoffPairs.some((p) => backNamesSet.has(p.from) && backNamesSet.has(p.to)) ||
        backCol.some((r) =>
          (r.allowed_delegate_roles || []).some((d) => d !== r.name && backNamesSet.has(d))
        );
      const extraRightPad = hasRightColLoopEdge ? 96 : 0;
      const baseW = Math.max(
        680 + extraRightPad,
        padX * 2 +
          activeCols.length * nodeW +
          Math.max(0, activeCols.length - 1) * colGap +
          extraRightPad
      );
      const contentH = maxRows * nodeH + Math.max(0, maxRows - 1) * rowGap;
      const baseH = headerH + contentH + padBottom;

      const posMap = new Map();
      const totalSpanW = activeCols.length * nodeW + Math.max(0, activeCols.length - 1) * colGap;
      const startX = Math.max(padX, (baseW - extraRightPad - totalSpanW) / 2);

      activeCols.forEach((col, ci) => {
        const x = startX + ci * (nodeW + colGap);
        const colH = col.items.length * nodeH + Math.max(0, col.items.length - 1) * rowGap;
        const startY = headerH + (contentH - colH) / 2;
        col.x = x;
        col.items.forEach((r, ri) => {
          const y = startY + ri * (nodeH + rowGap);
          posMap.set(r.name, {
            role: r,
            col,
            colIdx: ci,
            x,
            y,
            cx: x + nodeW / 2,
            cy: y + nodeH / 2,
          });
        });
      });

      const edges = [];
      const edgeSeenKeys = new Set();
      for (const r of bizRoles) {
        if (r.kind === "external") {
          for (const tgt of r.allowed_target_roles || []) {
            if (posMap.has(r.name) && posMap.has(tgt)) {
              const k = `${r.name}=>${tgt}`;
              edgeSeenKeys.add(k);
              edges.push({ from: r.name, to: tgt, kind: "external_in", label: "外部来件" });
            }
          }
        }
        for (const dlg of r.allowed_delegate_roles || []) {
          if (posMap.has(r.name) && posMap.has(dlg) && r.name !== dlg) {
            const k = `${r.name}=>${dlg}`;
            edgeSeenKeys.add(k);
            edges.push({ from: r.name, to: dlg, kind: "delegate", label: "内部转派" });
          }
        }
      }
      for (const ov of overridePairs) {
        const k = `${ov.from}=>${ov.to}`;
        if (!posMap.has(ov.from) || !posMap.has(ov.to)) continue;
        if (!edgeSeenKeys.has(k)) {
          edgeSeenKeys.add(k);
          edges.push({ from: ov.from, to: ov.to, kind: "override", label: "超限审批" });
        } else {
          // If a delegate edge already connects ov.from -> ov.to, upgrade it to show threshold approval explicitly!
          const existing = edges.find((ed) => ed.from === ov.from && ed.to === ov.to && ed.kind === "delegate");
          if (existing) {
            existing.kind = "override";
            existing.label = "转派 · 超限审批";
          }
        }
      }
      for (const hp of handoffPairs) {
        const k = `${hp.from}=>${hp.to}`;
        if (!edgeSeenKeys.has(k) && posMap.has(hp.from) && posMap.has(hp.to)) {
          edgeSeenKeys.add(k);
          edges.push({ from: hp.from, to: hp.to, kind: "handoff", label: "工序交接" });
        }
      }

      const orderedTableRoles = useMemo(() => {
        const rank = (r) => {
          if (r.kind === "external") return 0;
          if (r.accepts_external) return 1;
          if (r.name === "admin") return 3;
          return 2;
        };
        const nonAdmin = allRoles.filter((r) => r.name !== "admin");
        const baseList =
          nonAdmin.length > 0
            ? allRoles.filter((r) => r.name !== "admin" || actionsForRole(r).length > 0)
            : allRoles;
        return [...baseList].sort((a, b) => rank(a) - rank(b));
      }, [allRoles, actionsForRole]);

      const visibleTableRoles = selectedRole
        ? orderedTableRoles.filter((r) => r.name === selectedRole)
        : orderedTableRoles;

      if (allRoles.length === 0) {
        return jsx("div", {
          style: { padding: "20px", color: "#64748b", fontSize: "13px" },
          children: "当前业务蓝图尚未定义岗位角色。",
        });
      }

      return jsxs("div", {
        "data-oo-roles-panel": "true",
        children: [
          jsxs("div", {
            className: "oo-svg-wrap",
            "data-fullscreen": String(Boolean(isModal)),
            style: { padding: "12px 10px 8px" },
            children: [
              jsxs("svg", {
                viewBox: `0 0 ${baseW} ${baseH}`,
                width: `${Math.round(baseW * roleScale)}`,
                height: `${Math.round(baseH * roleScale)}`,
                style: { display: "block", margin: "0 auto", maxWidth: "100%", height: "auto" },
                role: "img",
                "aria-label": "岗位与协同边界拓扑图",
                children: [
                  jsxs("defs", {
                    children: [
                      jsx("marker", {
                        id: "oo-role-arr-ext",
                        viewBox: "0 0 10 10",
                        refX: "8.5",
                        refY: "5",
                        markerWidth: "6.5",
                        markerHeight: "6.5",
                        orient: "auto-start-reverse",
                        children: jsx("path", { d: "M 0 1.2 L 9.5 5 L 0 8.8 z", fill: "#d97706" }),
                      }),
                      jsx("marker", {
                        id: "oo-role-arr-int",
                        viewBox: "0 0 10 10",
                        refX: "8.5",
                        refY: "5",
                        markerWidth: "6.5",
                        markerHeight: "6.5",
                        orient: "auto-start-reverse",
                        children: jsx("path", { d: "M 0 1.2 L 9.5 5 L 0 8.8 z", fill: "#2563eb" }),
                      }),
                      jsx("marker", {
                        id: "oo-role-arr-ov",
                        viewBox: "0 0 10 10",
                        refX: "8.5",
                        refY: "5",
                        markerWidth: "6.5",
                        markerHeight: "6.5",
                        orient: "auto-start-reverse",
                        children: jsx("path", { d: "M 0 1.2 L 9.5 5 L 0 8.8 z", fill: "#7c3aed" }),
                      }),
                      jsx("marker", {
                        id: "oo-role-arr-ho",
                        viewBox: "0 0 10 10",
                        refX: "8.5",
                        refY: "5",
                        markerWidth: "6.5",
                        markerHeight: "6.5",
                        orient: "auto-start-reverse",
                        children: jsx("path", { d: "M 0 1.2 L 9.5 5 L 0 8.8 z", fill: "#0d9488" }),
                      }),
                    ],
                  }),
                  ...activeCols.map((col) => {
                    const hdrW = Math.max(108, measureSvgTextPx(col.title, 11.5) + 24);
                    const hdrX = col.x + (nodeW - hdrW) / 2;
                    return jsxs(
                      "g",
                      {
                        children: [
                          jsx("rect", {
                            x: hdrX,
                            y: 8,
                            width: hdrW,
                            height: 22,
                            rx: 11,
                            fill: col.pillBg,
                          }),
                          jsx("text", {
                            x: col.x + nodeW / 2,
                            y: 23,
                            textAnchor: "middle",
                            fontSize: "11.5",
                            fontWeight: "700",
                            fill: col.pillFg,
                            children: col.title,
                          }),
                        ],
                      },
                      `col-hdr-${col.key}`
                    );
                  }),
                  ...(() => {
                    const placedRolePills = [];
                    const pillCollides = (cx, cy, w, h, sameLblOnly) =>
                      placedRolePills.some((p) => {
                        if (sameLblOnly && p.label !== sameLblOnly) return false;
                        return (
                          Math.abs(cx - p.x) < (w + p.w) / 2 + 6 &&
                          Math.abs(cy - p.y) < (h + p.h) / 2 + 4
                        );
                      });
                    return edges.map((e, ei) => {
                      const u = posMap.get(e.from);
                      const v = posMap.get(e.to);
                      if (!u || !v) return null;
                      const sameCol = u.colIdx === v.colIdx;
                      const goingRight = v.cx >= u.cx;
                      const sx = sameCol ? u.x + nodeW : goingRight ? u.x + nodeW : u.x;
                      const sy = u.cy;
                      const ex = sameCol ? v.x + nodeW : goingRight ? v.x : v.x + nodeW;
                      const ey = v.cy;
                      const d = sameCol
                        ? `M ${sx} ${sy} C ${sx + 46} ${sy}, ${ex + 46} ${ey}, ${ex} ${ey}`
                        : `M ${sx} ${sy} C ${(sx + ex) / 2} ${sy}, ${(sx + ex) / 2} ${ey}, ${ex} ${ey}`;
                      const isHi = !selectedRole || selectedRole === e.from || selectedRole === e.to;
                      const strokeColor =
                        e.kind === "external_in"
                          ? "#d97706"
                          : e.kind === "override"
                            ? "#7c3aed"
                            : e.kind === "handoff"
                              ? "#0d9488"
                              : "#2563eb";
                      const sameSourceFanOut = edges.filter(
                        (x) =>
                          x.from === e.from &&
                          (posMap.get(x.to)?.colIdx ?? -1) === v.colIdx &&
                          !sameCol
                      ).length;
                      const pillT = !sameCol && sameSourceFanOut >= 3 ? 0.66 : 0.5;
                      const midX = (sx + ex) / 2;
                      const invT = 1 - pillT;
                      const lx = sameCol
                        ? sx + 38
                        : invT * invT * invT * sx +
                          3 * invT * invT * pillT * midX +
                          3 * invT * pillT * pillT * midX +
                          pillT * pillT * pillT * ex;
                      let ly = sameCol
                        ? (sy + ey) / 2
                        : invT * invT * invT * sy +
                          3 * invT * invT * pillT * sy +
                          3 * invT * pillT * pillT * ey +
                          pillT * pillT * pillT * ey;
                      const lw = measureSvgTextPx(e.label, 10) + 12;
                      const lh = 18;
                      const allDelegateInGap =
                        e.kind === "delegate"
                          ? edges
                              .filter((x) => {
                                if (x.kind !== "delegate") return false;
                                const xu = posMap.get(x.from);
                                const xv = posMap.get(x.to);
                                return xu && xv && xu.colIdx === u.colIdx && xv.colIdx === v.colIdx;
                              })
                              .sort(
                                (a, b) =>
                                  ((posMap.get(a.from)?.cy ?? 0) + (posMap.get(a.to)?.cy ?? 0)) -
                                  ((posMap.get(b.from)?.cy ?? 0) + (posMap.get(b.to)?.cy ?? 0))
                              )
                          : [];
                      const delegateForSelected =
                        e.kind === "delegate" && selectedRole
                          ? allDelegateInGap.filter((x) => x.from === selectedRole || x.to === selectedRole)
                          : allDelegateInGap;
                      const delegateShowAll =
                        e.kind === "delegate" &&
                        delegateForSelected.length === 2 &&
                        (() => {
                          const [e0, e1] = delegateForSelected;
                          const y0 = ((posMap.get(e0.from)?.cy ?? 0) + (posMap.get(e0.to)?.cy ?? 0)) / 2;
                          const y1 = ((posMap.get(e1.from)?.cy ?? 0) + (posMap.get(e1.to)?.cy ?? 0)) / 2;
                          return Math.abs(y0 - y1) >= 26;
                        })();
                      let showEdgePill =
                        isHi &&
                        (e.kind !== "delegate" ||
                          delegateShowAll ||
                          delegateForSelected[Math.floor(delegateForSelected.length / 2)] === e);
                      // 2D collision guard: NEVER let two pills overlap (including when focused on a role!)
                      if (showEdgePill) {
                        if (pillCollides(lx, ly, lw, lh, e.label)) {
                          showEdgePill = false;
                        } else if (pillCollides(lx, ly, lw, lh, null)) {
                          const candOffsets = [-22, 22, -40, 40];
                          const freeOff = candOffsets.find(
                            (dy) => !pillCollides(lx, ly + dy, lw, lh, null)
                          );
                          if (freeOff !== undefined) {
                            ly += freeOff;
                          } else {
                            showEdgePill = false;
                          }
                        }
                        if (showEdgePill) {
                          placedRolePills.push({ x: lx, y: ly, w: lw, h: lh, label: e.label });
                        }
                      }
                      return jsxs(
                        "g",
                        {
                          style: { opacity: isHi ? 1 : 0.25 },
                          children: [
                            jsx("path", {
                              d,
                              fill: "none",
                              stroke: strokeColor,
                              strokeWidth: isHi ? "1.8" : "1.3",
                              strokeDasharray:
                                e.kind === "external_in" ||
                                e.kind === "override" ||
                                e.kind === "handoff"
                                  ? "5 3"
                                  : undefined,
                              markerEnd:
                                e.kind === "external_in"
                                  ? "url(#oo-role-arr-ext)"
                                  : e.kind === "override"
                                    ? "url(#oo-role-arr-ov)"
                                    : e.kind === "handoff"
                                      ? "url(#oo-role-arr-ho)"
                                      : "url(#oo-role-arr-int)",
                            }),
                            showEdgePill
                              ? jsxs(Fragment, {
                                  children: [
                                    jsx("rect", {
                                      x: lx - lw / 2,
                                      y: ly - 9,
                                      width: lw,
                                      height: 18,
                                      rx: 9,
                                      fill: "#ffffff",
                                      stroke: strokeColor,
                                      strokeWidth: "1",
                                    }),
                                    jsx("text", {
                                      x: lx,
                                      y: ly + 3.5,
                                      textAnchor: "middle",
                                      fontSize: "10",
                                      fontWeight: "600",
                                      fill: strokeColor,
                                      children: e.label,
                                    }),
                                  ],
                                })
                              : null,
                          ],
                        },
                        `re-${ei}`
                      );
                    });
                  })(),
                  ...Array.from(posMap.values()).map((p) => {
                    const r = p.role;
                    const isSel = selectedRole === r.name;
                    const actCount = actionsForRole(r).length;
                    const subTxt =
                      r.kind === "external"
                        ? "仅提交文字诉求 · 隔离内部数据"
                        : `${actCount} 项可办操作${r.accepts_external ? " · 对外接待" : ""}${r.sop ? " · 含规程" : ""}`;
                    return jsxs(
                      "g",
                      {
                        style: { cursor: "pointer" },
                        onClick: () => setSelectedRole((cur) => (cur === r.name ? "" : r.name)),
                        children: [
                          jsx("rect", {
                            x: p.x,
                            y: p.y,
                            width: nodeW,
                            height: nodeH,
                            rx: 10,
                            fill: isSel ? p.col.pillBg : p.col.fill,
                            stroke: p.col.stroke,
                            strokeWidth: isSel ? "2.6" : "1.6",
                          }),
                          jsx("text", {
                            x: p.cx,
                            y: p.y + 24,
                            textAnchor: "middle",
                            fontSize: "13",
                            fontWeight: "700",
                            fill: "#0f172a",
                            children: r.display_label || r.name,
                          }),
                          jsx("text", {
                            x: p.cx,
                            y: p.y + 42,
                            textAnchor: "middle",
                            fontSize: "10.5",
                            fill: "#475569",
                            children: subTxt,
                          }),
                        ],
                      },
                      `rn-${r.name}`
                    );
                  }),
                ],
              }),
            ],
          }),
          jsxs("div", {
            className: "oo-zoom-bar",
            children: [
              jsx("button", {
                type: "button",
                className: "oo-btn",
                onClick: () => setRoleScale((s) => Math.min(1.6, +(s + 0.15).toFixed(2))),
                children: "＋",
              }),
              jsx("button", {
                type: "button",
                className: "oo-btn",
                onClick: () => setRoleScale((s) => Math.max(0.7, +(s - 0.15).toFixed(2))),
                children: "－",
              }),
              jsx("button", {
                type: "button",
                className: "oo-btn",
                onClick: () => setRoleScale(1),
                children: roleScale === 1 ? "适配窗口" : `${Math.round(roleScale * 100)}% · 适配`,
              }),
              jsx("span", {
                style: {
                  fontSize: "11px",
                  color: "#64748b",
                  alignSelf: "center",
                  padding: "0 6px",
                },
                children: selectedRole
                  ? `已聚焦「${roleLabels[selectedRole] || selectedRole}」（再次点击取消聚焦）`
                  : "点击任意岗位节点可高亮协同通道并筛选下方权限明细",
              }),
            ],
          }),
          jsx("div", {
            style: { padding: "10px 14px 12px", overflowX: "auto" },
            children: jsx("table", {
              className: "oo-table",
              style: { tableLayout: "fixed", width: "100%" },
              children: [
                jsx("thead", {
                  children: jsxs("tr", {
                    children: [
                      jsx("th", { style: { width: hasAnyMaskedFields ? "16%" : "20%" }, children: "岗位名称" }),
                      jsx("th", { style: { width: "11%" }, children: "角色定位" }),
                      jsx("th", { style: { width: hasAnyMaskedFields ? "16%" : "20%" }, children: "协同边界" }),
                      jsx("th", { style: { width: hasAnyMaskedFields ? "28%" : "33%" }, children: "可执行业务动作" }),
                      jsx("th", { style: { width: "15%" }, children: "岗位规程" }),
                      hasAnyMaskedFields
                        ? jsx("th", { style: { width: "14%" }, children: "保密信息可见权限" })
                        : null,
                    ],
                  }),
                }),
                jsx("tbody", {
                  children: visibleTableRoles.map((r) => {
                    const roleActs = actionsForRole(r);
                    const tagKind =
                      r.kind === "external"
                        ? { cls: "oo-badge oo-badge-warn", txt: "外部角色" }
                        : r.accepts_external
                          ? { cls: "oo-badge oo-badge-ok", txt: "对外接待岗" }
                          : r.name === "admin"
                            ? { cls: "oo-badge oo-badge-neutral", txt: "系统管理" }
                            : { cls: "oo-badge oo-badge-info", txt: "内部岗位" };
                    const collabParts = [];
                    if ((r.allowed_target_roles || []).length > 0) {
                      collabParts.push(
                        `投递至：${r.allowed_target_roles.map((k) => roleLabels[k] || k).join("、")}`
                      );
                    }
                    if ((r.allowed_delegate_roles || []).length > 0) {
                      collabParts.push(
                        `转派至：${r.allowed_delegate_roles.map((k) => roleLabels[k] || k).join("、")}`
                      );
                    }
                    const ovTgts = (overrideTargetsByRole[r.name] || []).filter(
                      (k) => !(r.allowed_delegate_roles || []).includes(k)
                    );
                    if (ovTgts.length > 0) {
                      collabParts.push(
                        `超限审批：${ovTgts.map((k) => roleLabels[k] || k).join("、")}`
                      );
                    }
                    const hoTgts = (handoffTargetsByRole[r.name] || []).filter(
                      (k) =>
                        !(r.allowed_delegate_roles || []).includes(k) &&
                        !ovTgts.includes(k)
                    );
                    if (hoTgts.length > 0) {
                      collabParts.push(
                        `工序交接至：${hoTgts.map((k) => roleLabels[k] || k).join("、")}`
                      );
                    }
                    const hoSrcs = handoffSourcesByRole[r.name] || [];
                    if (hoSrcs.length > 0) {
                      collabParts.push(
                        `承接自：${hoSrcs.map((k) => roleLabels[k] || k).join("、")}`
                      );
                    }
                    const maskedList = maskedFieldsByRole[r.name] || [];
                    return jsxs(
                      "tr",
                      {
                        children: [
                          jsxs("td", {
                            children: (() => {
                              const roleTitle = r.display_label || r.name;
                              const cleanDesc = String(r.description || "")
                                .trim()
                                .replace(new RegExp(`^${roleTitle.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}[：:]\\s*`), "");
                              return [
                                jsx("strong", { children: roleTitle }),
                                cleanDesc && cleanDesc !== roleTitle
                                  ? jsx("div", {
                                      style: { fontSize: "11px", color: "#64748b", marginTop: "2px" },
                                      children: cleanDesc,
                                    })
                                  : null,
                              ];
                            })(),
                          }),
                          jsx("td", {
                            children: jsx("span", { className: tagKind.cls, children: tagKind.txt }),
                          }),
                          jsx("td", {
                            style: { fontSize: "12px", color: "#334155" },
                            children:
                              collabParts.length > 0
                                ? collabParts.join("；")
                                : r.kind === "external"
                                  ? "无直连通道"
                                  : "内部履职",
                          }),
                          jsx("td", {
                            children:
                              r.kind === "external"
                                ? jsx("span", {
                                    style: { fontSize: "11.5px", color: "#92400e" },
                                    children: "仅可发送文字诉求，不可直接操作内部账本",
                                  })
                                : roleActs.length > 0
                                  ? jsx("div", {
                                      style: { display: "flex", flexWrap: "wrap", gap: "4px" },
                                      children: roleActs.map((a) =>
                                        jsx(
                                          "span",
                                          {
                                            className: "oo-badge oo-badge-neutral",
                                            children: a.display_label,
                                          },
                                          `${r.name}-${a.name}`
                                        )
                                      ),
                                    })
                                  : jsx("span", { style: { color: "#94a3b8" }, children: "仅查阅 / 审批协同" }),
                          }),
                          jsx("td", {
                            children:
                              r.kind === "external"
                                ? jsx("span", {
                                    style: { fontSize: "11.5px", color: "#94a3b8" },
                                    children: "外部不设内部规程",
                                  })
                                : jsxs("div", {
                                    style: { display: "flex", flexDirection: "column", gap: "4px", alignItems: "flex-start" },
                                    children: [
                                      jsx("span", {
                                        className: r.sop ? "oo-badge oo-badge-ok" : "oo-badge oo-badge-neutral",
                                        children: r.sop ? "已编写规程" : "暂未编写",
                                      }),
                                      r.sop
                                        ? jsx("div", {
                                            "data-oo-role-sop-preview": r.name,
                                            title: String(r.sop || ""),
                                            style: {
                                              fontSize: "11px",
                                              color: "#475569",
                                              maxWidth: "220px",
                                              lineHeight: 1.4,
                                              whiteSpace: "normal",
                                              wordBreak: "break-word",
                                              display: "-webkit-box",
                                              WebkitLineClamp: 2,
                                              WebkitBoxOrient: "vertical",
                                              overflow: "hidden",
                                            },
                                            children: String(r.sop || "").replace(/\s+/g, " ").trim(),
                                          })
                                        : null,
                                      baseUrl
                                        ? jsx("button", {
                                            type: "button",
                                            className: "oo-btn",
                                            "data-oo-edit-role-sop": r.name,
                                            style: { padding: "2px 7px", fontSize: "11px" },
                                            onClick: () => {
                                              if (editingSopRole === r.name) {
                                                setEditingSopRole("");
                                                setSopFeedback("");
                                              } else {
                                                setEditingSopRole(r.name);
                                                setSopDraft(String(r.sop || ""));
                                                setSopFeedback("");
                                              }
                                            },
                                            children: editingSopRole === r.name ? "收起" : "📝 编辑岗位规程",
                                          })
                                        : null,
                                    ],
                                  }),
                          }),
                          hasAnyMaskedFields
                            ? jsx("td", {
                                style: { fontSize: "11.5px", color: "#334155" },
                                children:
                                  maskedList.length > 0
                                    ? maskedList.join("、")
                                    : jsx("span", {
                                        style: { color: "#94a3b8" },
                                        children: "无权查看（自动脱敏）",
                                      }),
                              })
                            : null,
                        ],
                      },
                      `role-row-${r.name}`
                    );
                  }),
                }),
              ],
            }),
          }),
          editingSopRole
            ? jsxs("div", {
                "data-oo-role-sop-editor": "true",
                style: {
                  margin: "0 14px 12px",
                  padding: "12px 14px",
                  borderRadius: "10px",
                  background: "#f8fafc",
                  border: "1px solid #cbd5e1",
                  display: "flex",
                  flexDirection: "column",
                  gap: "8px",
                },
                children: [
                  jsxs("div", {
                    style: { display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px", flexWrap: "wrap" },
                    children: [
                      jsx("strong", {
                        style: { fontSize: "13px", color: "#0f172a" },
                        children: `📋 岗位作业规程 · ${roleLabels[editingSopRole] || editingSopRole}`,
                      }),
                      jsx("span", {
                        style: { fontSize: "11.5px", color: "#64748b" },
                        children: "人机共用：人类员工按此规程执行，上岗到该岗位的数字员工也会严格依据此规程办理与审批。",
                      }),
                    ],
                  }),
                  jsx("textarea", {
                    "data-oo-role-sop-input": "true",
                    value: sopDraft,
                    onChange: (e) => setSopDraft(e.target.value),
                    rows: 6,
                    placeholder: "请用自然语言写清该岗位的办理步骤、优先原则、语义审批标准与人工升级红线...",
                    style: {
                      width: "100%",
                      minHeight: "136px",
                      boxSizing: "border-box",
                      padding: "8px 10px",
                      borderRadius: "8px",
                      border: "1px solid #cbd5e1",
                      fontSize: "12.5px",
                      lineHeight: 1.5,
                      fontFamily: "inherit",
                      resize: "vertical",
                    },
                  }),
                  jsxs("div", {
                    style: { display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" },
                    children: [
                      jsx("button", {
                        type: "button",
                        className: "oo-btn oo-btn-primary",
                        "data-oo-save-role-sop": "true",
                        disabled: sopBusy,
                        onClick: async () => {
                          if (!baseUrl || sopBusy) return;
                          setSopBusy(true);
                          setSopFeedback("");
                          try {
                            const resp = await fetch(`${baseUrl}/api/builder/studio/role-sop`, {
                              method: "POST",
                              headers: { "Content-Type": "application/json" },
                              body: JSON.stringify({ role: editingSopRole, sop: sopDraft }),
                            });
                            const body = await resp.json();
                            if (!resp.ok || !body?.ok) {
                              setSopFeedback(body?.business_hint || body?.detail || "保存岗位规程失败");
                            } else {
                              if (body.studio_snapshot && typeof onSnapUpdated === "function") {
                                onSnapUpdated(body.studio_snapshot);
                              }
                              try {
                                window.dispatchEvent(new CustomEvent("oo:studio-state-changed"));
                              } catch {}
                              setSopFeedback("✅ 已保存至业务蓝图");
                            }
                          } catch (err) {
                            setSopFeedback(`保存失败：${err?.message || String(err)}`);
                          } finally {
                            setSopBusy(false);
                          }
                        },
                        children: sopBusy ? "保存中..." : "💾 保存岗位规程",
                      }),
                      jsx("button", {
                        type: "button",
                        className: "oo-btn",
                        onClick: () => {
                          setEditingSopRole("");
                          setSopFeedback("");
                        },
                        children: "收起",
                      }),
                      sopFeedback
                        ? jsx("span", {
                            style: {
                              fontSize: "12px",
                              color: sopFeedback.startsWith("✅") ? "#047857" : "#b91c1c",
                              fontWeight: 600,
                            },
                            children: sopFeedback,
                          })
                        : null,
                    ],
                  }),
                ],
              })
            : null,
        ],
      });
    }

    function LogicBlueprintPanel({ snapshot, blueprintDiff }) {
      const [subTab, setSubTab] = useState("actions");

      const domainActions = useMemo(() => {
        const ots = snapshot?.object_types || [];
        const otOrder = {};
        const depthByOt = {};
        ots.forEach((o, i) => {
          otOrder[o.name] = i;
          const dm = {};
          const q = [];
          for (const s of o.initial_statuses || []) {
            dm[s] = 0;
            q.push(s);
          }
          while (q.length > 0) {
            const cur = q.shift();
            const d = dm[cur] ?? 0;
            for (const nxt of (o.transitions || {})[cur] || []) {
              if (dm[nxt] === undefined) {
                dm[nxt] = d + 1;
                q.push(nxt);
              }
            }
          }
          depthByOt[o.name] = dm;
        });
        const stl = snapshot?.status_labels || {};
        const isAbortAct = (a) => {
          const lbl = String(stl[a.to_status] || a.to_status || a.display_label || "");
          return /(取消|驳回|作废|拒绝|报废|终止|放弃|cancel|reject|void|abort)/i.test(lbl);
        };
        return (snapshot?.actions || [])
          .filter((a) => a.action_kind !== "work_item")
          .sort((a, b) => {
            const oa = otOrder[a.primary_object_type] ?? 99;
            const ob = otOrder[b.primary_object_type] ?? 99;
            if (oa !== ob) return oa - ob;
            const rank = (act) =>
              act.action_kind === "create"
                ? 0
                : act.action_kind === "transition"
                  ? isAbortAct(act)
                    ? 3
                    : 1
                  : act.action_kind === "update"
                    ? 2
                    : 3;
            const ra = rank(a);
            const rb = rank(b);
            if (ra !== rb) return ra - rb;
            if (ra === 1) {
              const dm = depthByOt[a.primary_object_type] || {};
              const da = Math.min(...(a.from_statuses || []).map((s) => dm[s] ?? 99), 99);
              const db = Math.min(...(b.from_statuses || []).map((s) => dm[s] ?? 99), 99);
              if (da !== db) return da - db;
            }
            return String(a.display_label || "").localeCompare(String(b.display_label || ""), "zh-CN");
          });
      }, [snapshot]);
      const queryFunctionsList = useMemo(
        () => (Array.isArray(snapshot?.functions) ? snapshot.functions.filter((f) => f.kind === "query") : []),
        [snapshot]
      );
      const automationsList = useMemo(
        () => (Array.isArray(snapshot?.automations) ? snapshot.automations : []),
        [snapshot]
      );
      const invariantsList = useMemo(
        () => (Array.isArray(snapshot?.invariants) ? snapshot.invariants : []),
        [snapshot]
      );
      const stLabels = snapshot?.status_labels || {};
      const modifiedActionMap = blueprintDiff?.modifiedActions || {};
      const addedActionSet = blueprintDiff?.addedActionNames || new Set();
      const removedActions = blueprintDiff?.removedActions || [];
      const hasQueryFunctions = queryFunctionsList.length > 0;
      const hasAutoOrInv = automationsList.length + invariantsList.length > 0;
      const effectiveSubTab =
        (subTab === "functions" && hasQueryFunctions) || (subTab === "automations" && hasAutoOrInv)
          ? subTab
          : "actions";

      return jsxs("div", {
        "data-oo-logic-panel": "true",
        children: [
          hasQueryFunctions || hasAutoOrInv
            ? jsxs("div", {
                className: "oo-pill-bar",
                children: [
                  jsx("button", {
                    type: "button",
                    className: "oo-pill-choice",
                    "data-active": String(effectiveSubTab === "actions"),
                    "data-oo-logic-tab": "actions",
                    onClick: () => setSubTab("actions"),
                    children: `⚡ 业务动作 (${domainActions.length})`,
                  }),
                  hasQueryFunctions
                    ? jsx("button", {
                        type: "button",
                        className: "oo-pill-choice",
                        "data-active": String(effectiveSubTab === "functions"),
                        "data-oo-logic-tab": "functions",
                        onClick: () => setSubTab("functions"),
                        children: `📊 统计查询 (${queryFunctionsList.length})`,
                      })
                    : null,
                  hasAutoOrInv
                    ? jsx("button", {
                        type: "button",
                        className: "oo-pill-choice",
                        "data-active": String(effectiveSubTab === "automations"),
                        "data-oo-logic-tab": "automations",
                        onClick: () => setSubTab("automations"),
                        children: `⚙ 自动化与底线规则 (${automationsList.length + invariantsList.length})`,
                      })
                    : null,
                ],
              })
            : null,
          effectiveSubTab === "actions"
            ? jsx("div", {
                style: { padding: "10px 14px 12px", overflowX: "auto" },
                children:
                  domainActions.length === 0
                    ? jsx("div", {
                        style: { color: "#64748b", fontSize: "12.5px", padding: "8px 0" },
                        children: "当前业务蓝图暂未定义业务动作。",
                      })
                    : jsxs(Fragment, {
                        children: [
                          jsx("table", {
                        className: "oo-table",
                        children: [
                          jsx("thead", {
                            children: jsxs("tr", {
                              children: [
                                jsx("th", { children: "所属业务对象" }),
                                jsx("th", { children: "业务动作" }),
                                jsx("th", { children: "状态变化" }),
                                jsx("th", { children: "办理条件与联动规则" }),
                                jsx("th", { children: "可执行岗位" }),
                              ],
                            }),
                          }),
                          jsx("tbody", {
                            children: domainActions.map((act) => {
                              const modInfo = modifiedActionMap[act.name] || null;
                              const isAddedAct = addedActionSet.has(act.name);
                              const rowStyle = modInfo
                                ? { background: "#eff6ff" }
                                : isAddedAct
                                  ? { background: "#f0fdf4" }
                                  : undefined;
                              return jsxs(
                                "tr",
                                {
                                  style: rowStyle,
                                  children: [
                                    jsx("td", {
                                      style: { whiteSpace: "nowrap" },
                                      children: act.primary_object_label,
                                    }),
                                    jsxs("td", {
                                      style: { minWidth: "118px" },
                                      children: [
                                        jsx("strong", {
                                          style: { whiteSpace: "nowrap", display: "block" },
                                          children: act.display_label,
                                        }),
                                        modInfo
                                          ? jsx("div", {
                                              style: { marginTop: "3px" },
                                              children: jsx("span", {
                                                className: "oo-badge oo-badge-info",
                                                style: { fontSize: "10.5px", padding: "1px 6px", whiteSpace: "nowrap" },
                                                children: `✏️ 已修改${modInfo.reasons?.length ? ` · ${modInfo.reasons[0]}` : ""}`,
                                              }),
                                            })
                                          : isAddedAct
                                            ? jsx("div", {
                                                style: { marginTop: "3px" },
                                                children: jsx("span", {
                                                  className: "oo-badge oo-badge-ok",
                                                  style: { fontSize: "10.5px", padding: "1px 6px", whiteSpace: "nowrap" },
                                                  children: "✨ 新增",
                                                }),
                                              })
                                            : null,
                                        act.description && act.description !== act.display_label
                                          ? jsx("div", {
                                              style: {
                                                fontSize: "11px",
                                                color: "#64748b",
                                                marginTop: "2px",
                                              },
                                              children: act.description,
                                            })
                                          : null,
                                      ],
                                    }),
                                    jsx("td", {
                                      style: { whiteSpace: "nowrap" },
                                      children:
                                        act.action_kind === "create"
                                          ? jsx("span", {
                                              className: "oo-badge oo-badge-ok",
                                              children: act.initial_status
                                                ? `✦ 创建 → ${stLabels[act.initial_status] || act.initial_status}`
                                                : "✦ 新建档案",
                                            })
                                          : act.action_kind === "transition"
                                            ? jsx("span", {
                                                className: "oo-badge oo-badge-info",
                                                children: `${(act.from_statuses || [])
                                                  .map((s) => stLabels[s] || s)
                                                  .join("/")} → ${stLabels[act.to_status] || act.to_status}`,
                                              })
                                            : act.action_kind === "update" && act.allowed_statuses?.length
                                              ? jsx("span", {
                                                  className: "oo-badge oo-badge-ok",
                                                  children: `✎ 修订（限 ${act.allowed_statuses
                                                    .map((s) => stLabels[s] || s)
                                                    .join("/")}）`,
                                                })
                                              : jsx("span", {
                                                  className: "oo-badge oo-badge-neutral",
                                                  children: "✎ 属性修订",
                                                }),
                                    }),
                                    jsx("td", {
                                      children: jsxs("div", {
                                        style: {
                                          display: "flex",
                                          flexWrap: "wrap",
                                          gap: "4px",
                                          alignItems: "center",
                                        },
                                        children: [
                                          ...(act.guards || []).map((g, gi) =>
                                            jsx(
                                              "span",
                                              {
                                                className: "oo-badge oo-badge-warn",
                                                children: `🔒 ${g.summary_zh || g.message}`,
                                              },
                                              `ag-${gi}`
                                            )
                                          ),
                                          ...(act.linked_effects || []).map((eff, ei) =>
                                            jsx(
                                              "span",
                                              {
                                                className: "oo-badge oo-badge-info",
                                                children: `🔗 ${fmtLinkedEffect(eff)}`,
                                              },
                                              `ale-${ei}`
                                            )
                                          ),
                                          !(act.guards || []).length &&
                                          !(act.linked_effects || []).length
                                            ? jsx("span", {
                                                style: { color: "#94a3b8" },
                                                children: "无额外限制",
                                              })
                                            : null,
                                        ],
                                      }),
                                    }),
                                    jsx("td", {
                                      style: { minWidth: "116px" },
                                      children:
                                        (act.allowed_role_labels || []).length > 0
                                          ? jsx("div", {
                                              style: { display: "flex", flexWrap: "wrap", gap: "4px" },
                                              children: act.allowed_role_labels.map((rl, ri) =>
                                                jsx(
                                                  "span",
                                                  {
                                                    className: "oo-badge oo-badge-neutral",
                                                    style: { whiteSpace: "nowrap" },
                                                    children: rl,
                                                  },
                                                  `lr-${act.name}-${ri}`
                                                )
                                              ),
                                            })
                                          : "内部岗位",
                                    }),
                                  ],
                                },
                                `act-row-${act.name}`
                              );
                            }),
                          }),
                        ],
                      }),
                          removedActions.length > 0
                            ? jsx("div", {
                                style: {
                                  marginTop: "8px",
                                  padding: "6px 10px",
                                  borderRadius: "7px",
                                  background: "#fef2f2",
                                  border: "1px dashed #fca5a5",
                                  fontSize: "12px",
                                  color: "#991b1b",
                                },
                                children: `🗑 本次已移除动作：${removedActions
                                  .map((ra) => ra.display_label || ra.name)
                                  .join("、")}`,
                              })
                            : null,
                        ],
                      }),
              })
            : null,
          effectiveSubTab === "functions"
            ? jsx("div", {
                style: { padding: "10px 14px 12px", overflowX: "auto" },
                children:
                  queryFunctionsList.length === 0
                    ? jsx("div", {
                        style: { color: "#64748b", fontSize: "12.5px", padding: "8px 0" },
                        children: "当前业务蓝图暂未配置统计查询能力。",
                      })
                    : jsx("table", {
                        className: "oo-table",
                        children: [
                          jsx("thead", {
                            children: jsxs("tr", {
                              children: [
                                jsx("th", { children: "查询名称" }),
                                jsx("th", { children: "涉及业务对象" }),
                                jsx("th", { children: "输入参数" }),
                                jsx("th", { children: "功能说明" }),
                              ],
                            }),
                          }),
                          jsx("tbody", {
                            children: queryFunctionsList.map((fn) =>
                              jsxs(
                                "tr",
                                {
                                  children: [
                                    jsx("td", {
                                      style: { fontWeight: 600, fontSize: "12px" },
                                      children: fn.display_label || fn.name,
                                    }),
                                    jsx("td", {
                                      children: jsxs("div", {
                                        style: { display: "flex", flexWrap: "wrap", gap: "4px" },
                                        children: [
                                          ...(fn.touched_object_labels || []).map((lbl, i) =>
                                            jsx(
                                              "span",
                                              { className: "oo-badge oo-badge-neutral", children: lbl },
                                              `ft-${i}`
                                            )
                                          ),
                                          !(fn.touched_object_labels || []).length
                                            ? jsx("span", { style: { color: "#94a3b8" }, children: "—" })
                                            : null,
                                        ],
                                      }),
                                    }),
                                    jsx("td", {
                                      style: { fontSize: "11.5px", color: "#475569" },
                                      children: (fn.params || []).join("、") || "无",
                                    }),
                                    jsx("td", {
                                      style: { fontSize: "12px", color: "#334155" },
                                      children: fn.description || "—",
                                    }),
                                  ],
                                },
                                `fn-row-${fn.kind}-${fn.name}`
                              )
                            ),
                          }),
                        ],
                      }),
              })
            : null,
          effectiveSubTab === "automations"
            ? jsxs("div", {
                style: { padding: "10px 14px 14px", display: "flex", flexDirection: "column", gap: "14px" },
                children: [
                  jsxs("div", {
                    children: [
                      jsx("div", {
                        style: { fontSize: "12.5px", fontWeight: 700, color: "#0f172a", marginBottom: "6px" },
                        children: `⚙ 事件驱动自动化规则 (${automationsList.length})`,
                      }),
                      automationsList.length === 0
                        ? jsx("div", {
                            style: {
                              padding: "10px 12px",
                              borderRadius: "8px",
                              background: "#f8fafc",
                              border: "1px dashed #cbd5e1",
                              color: "#64748b",
                              fontSize: "12px",
                            },
                            children:
                              "当前业务蓝图暂未配置独立自动化触发器（若需在状态/库存达标时自动派生下游动作，可在对话中补充自动化规则）。",
                          })
                        : jsx("table", {
                            className: "oo-table",
                            children: [
                              jsx("thead", {
                                children: jsxs("tr", {
                                  children: [
                                    jsx("th", { children: "自动化规则名" }),
                                    jsx("th", { children: "关联业务对象" }),
                                    jsx("th", { children: "触发条件与自动动作说明" }),
                                  ],
                                }),
                              }),
                              jsx("tbody", {
                                children: automationsList.map((au) =>
                                  jsxs(
                                    "tr",
                                    {
                                      children: [
                                        jsx("td", {
                                          style: { fontWeight: 600 },
                                          children: au.name,
                                        }),
                                        jsx("td", {
                                          children: jsx("span", {
                                            className: "oo-badge oo-badge-info",
                                            children: au.watch_object_label || au.watch_object_type,
                                          }),
                                        }),
                                        jsx("td", { children: au.description || "—" }),
                                      ],
                                    },
                                    `au-row-${au.name}`
                                  )
                                ),
                              }),
                            ],
                          }),
                    ],
                  }),
                  jsxs("div", {
                    children: [
                      jsx("div", {
                        style: { fontSize: "12.5px", fontWeight: 700, color: "#0f172a", marginBottom: "6px" },
                        children: `🛡️ 业务底线规则 (${invariantsList.length})`,
                      }),
                      invariantsList.length === 0
                        ? jsx("div", {
                            style: {
                              padding: "10px 12px",
                              borderRadius: "8px",
                              background: "#f8fafc",
                              border: "1px dashed #cbd5e1",
                              color: "#64748b",
                              fontSize: "12px",
                            },
                            children: "当前暂未配置额外的跨对象底线约束（各业务动作自身的办理条件已在「业务动作」页签中列出）。",
                          })
                        : jsx("table", {
                            className: "oo-table",
                            children: [
                              jsx("thead", {
                                children: jsxs("tr", {
                                  children: [
                                    jsx("th", { children: "规则名称" }),
                                    jsx("th", { children: "约束类型" }),
                                    jsx("th", { children: "规则说明" }),
                                  ],
                                }),
                              }),
                              jsx("tbody", {
                                children: invariantsList.map((inv) =>
                                  jsxs(
                                    "tr",
                                    {
                                      children: [
                                        jsx("td", {
                                          style: { fontWeight: 600 },
                                          children:
                                            inv.display_label ||
                                            (/[\u4e00-\u9fff]/.test(String(inv.name || ""))
                                              ? inv.name
                                              : String(inv.description || "").split(/[。；;\n]/)[0].slice(0, 22) ||
                                                "业务底线规则"),
                                        }),
                                        jsx("td", {
                                          children: jsx("span", {
                                            className:
                                              inv.kind === "transition"
                                                ? "oo-badge oo-badge-warn"
                                                : "oo-badge oo-badge-ok",
                                            children:
                                              inv.kind === "transition"
                                                ? "状态流转不变量"
                                                : "全局状态不变量",
                                          }),
                                        }),
                                        jsx("td", { children: inv.description || inv.code || "—" }),
                                      ],
                                    },
                                    `inv-row-${inv.kind}-${inv.name}`
                                  )
                                ),
                              }),
                            ],
                          }),
                    ],
                  }),
                ],
              })
            : null,
        ],
      });
    }

    function computeBlueprintDiff(prevSnap, curSnap) {
      if (!prevSnap || !curSnap) return null;
      const prevOts = (prevSnap.object_types || []).filter((o) => o.name !== "WorkItem");
      const curOts = (curSnap.object_types || []).filter((o) => o.name !== "WorkItem");
      const prevOtMap = Object.fromEntries(prevOts.map((o) => [o.name, o]));
      const curOtMap = Object.fromEntries(curOts.map((o) => [o.name, o]));
      const addedObjects = curOts.filter((o) => !prevOtMap[o.name]).map((o) => o.display_label || o.name);
      const removedObjects = prevOts.filter((o) => !curOtMap[o.name]).map((o) => o.display_label || o.name);
      const modifiedObjects = {};
      for (const ot of curOts) {
        const oldOt = prevOtMap[ot.name];
        if (!oldOt) continue;
        const objReasons = [];
        const oldSec = Array.isArray(oldOt.security_tag_fields) ? oldOt.security_tag_fields : [];
        const curSec = Array.isArray(ot.security_tag_fields) ? ot.security_tag_fields : [];
        if (JSON.stringify(oldSec) !== JSON.stringify(curSec)) {
          if (curSec.length > 0) {
            const secLabels = curSec.map((sf) => resolveFieldLabelZh(curSnap, sf, ot));
            objReasons.push(`按归属隔离数据行（${secLabels.join("、")}）`);
          } else {
            objReasons.push("取消行级隔离");
          }
        }
        const oldMasked = Object.fromEntries(
          (oldOt.fields || []).map((f) => [f.name, Array.isArray(f.masked_allowed_roles) ? f.masked_allowed_roles : []])
        );
        const curMasked = Object.fromEntries(
          (ot.fields || []).map((f) => [f.name, Array.isArray(f.masked_allowed_roles) ? f.masked_allowed_roles : []])
        );
        if (JSON.stringify(oldMasked) !== JSON.stringify(curMasked)) {
          objReasons.push("保密字段脱敏规则更新");
        }
        const oldFieldNames = (oldOt.fields || []).map((f) => f.name);
        const curFieldNames = (ot.fields || []).map((f) => f.name);
        if (JSON.stringify(oldFieldNames) !== JSON.stringify(curFieldNames)) {
          objReasons.push("字段结构更新");
        }
        if (objReasons.length > 0) {
          modifiedObjects[ot.name] = {
            name: ot.name,
            display_label: ot.display_label || ot.name,
            reasons: objReasons,
          };
        }
      }

      const prevRoles = (prevSnap.roles || []).filter((r) => r.name !== "admin");
      const curRoles = (curSnap.roles || []).filter((r) => r.name !== "admin");
      const prevRoleMap = Object.fromEntries(prevRoles.map((r) => [r.name, r]));
      const curRoleMap = Object.fromEntries(curRoles.map((r) => [r.name, r]));
      const addedRoles = curRoles.filter((r) => !prevRoleMap[r.name]).map((r) => r.display_label || r.name);
      const removedRoles = prevRoles.filter((r) => !curRoleMap[r.name]).map((r) => r.display_label || r.name);

      const prevActs = (prevSnap.actions || []).filter((a) => a.action_kind !== "work_item");
      const curActs = (curSnap.actions || []).filter((a) => a.action_kind !== "work_item");
      const prevActMap = Object.fromEntries(prevActs.map((a) => [a.name, a]));
      const curActMap = Object.fromEntries(curActs.map((a) => [a.name, a]));

      const addedActions = [];
      const addedActionNames = new Set();
      const modifiedActions = {};
      for (const act of curActs) {
        const old = prevActMap[act.name];
        if (!old) {
          addedActions.push({ name: act.name, display_label: act.display_label || act.name });
          addedActionNames.add(act.name);
          continue;
        }
        const reasons = [];
        if (JSON.stringify(old.guards || []) !== JSON.stringify(act.guards || [])) {
          reasons.push("办理条件更新");
        }
        if (JSON.stringify(old.linked_effects || []) !== JSON.stringify(act.linked_effects || [])) {
          reasons.push("自动联动更新");
        }
        if (JSON.stringify(old.allowed_roles || []) !== JSON.stringify(act.allowed_roles || [])) {
          reasons.push("执行岗位更新");
        }
        if (
          JSON.stringify(old.from_statuses || []) !== JSON.stringify(act.from_statuses || []) ||
          String(old.to_status || "") !== String(act.to_status || "")
        ) {
          reasons.push("流转规则更新");
        }
        if (String(old.display_label || "") !== String(act.display_label || "")) {
          reasons.push("名称更新");
        }
        if (reasons.length > 0) {
          modifiedActions[act.name] = {
            name: act.name,
            display_label: act.display_label || act.name,
            reasons,
          };
        }
      }
      const removedActions = prevActs
        .filter((a) => !curActMap[a.name])
        .map((a) => ({ name: a.name, display_label: a.display_label || a.name }));

      const hasChanges =
        addedObjects.length > 0 ||
        removedObjects.length > 0 ||
        addedRoles.length > 0 ||
        removedRoles.length > 0 ||
        addedActions.length > 0 ||
        removedActions.length > 0 ||
        Object.keys(modifiedActions).length > 0 ||
        Object.keys(modifiedObjects).length > 0;
      return hasChanges
        ? {
            hasChanges,
            addedObjects,
            removedObjects,
            modifiedObjects,
            addedRoles,
            removedRoles,
            addedActions,
            addedActionNames,
            modifiedActions,
            removedActions,
          }
        : null;
    }

    function OoInlineDiagramCard({ data }) {
      const baseUrl = data?.studio_snapshot?.base_url || data?.base_url || DEFAULT_OO_BASE;
      const [snap, setSnap] = useState(data?.studio_snapshot || null);

      const refreshDiagramState = useCallback(async () => {
        try {
          const resp = await fetch(`${baseUrl}/api/builder/studio/state`, { cache: "no-store" });
          if (resp.ok) {
            const next = await resp.json();
            if (next && next.ok) setSnap(next);
          }
        } catch {}
      }, [baseUrl]);

      const cardInstanceIdRef = useRef(`bp-${Math.random().toString(36).slice(2, 10)}`);
      const [isStaleCard, setIsStaleCard] = useState(false);
      const [staleExpanded, setStaleExpanded] = useState(false);

      // Capture previous Blueprint snapshot for this model ONCE per mounted card to compute real change highlights
      const prevSnapRef = useRef(undefined);
      if (prevSnapRef.current === undefined && snap && typeof window !== "undefined") {
        const reg = (window.__ooBlueprintRegistry = window.__ooBlueprintRegistry || {});
        const mKey = String(snap.active_model?.model_id || "__default__");
        const existing = reg[mKey];
        if (existing && existing.cardId !== cardInstanceIdRef.current && existing.snap) {
          const diffNow = computeBlueprintDiff(existing.snap, snap);
          prevSnapRef.current = diffNow ? existing.snap : existing.prevSnap || null;
        } else {
          prevSnapRef.current = null;
        }
        reg[mKey] = {
          cardId: cardInstanceIdRef.current,
          snap,
          prevSnap: prevSnapRef.current,
        };
      }

      const blueprintDiff = useMemo(
        () => computeBlueprintDiff(prevSnapRef.current, snap),
        [snap]
      );

      useEffect(() => {
        if (!snap || isStaleCard || typeof window === "undefined") return;
        const reg = (window.__ooBlueprintRegistry = window.__ooBlueprintRegistry || {});
        const mKey = String(snap.active_model?.model_id || "__default__");
        const curReg = reg[mKey];
        if (!curReg || curReg.cardId === cardInstanceIdRef.current) {
          reg[mKey] = {
            cardId: cardInstanceIdRef.current,
            snap,
            prevSnap: prevSnapRef.current || null,
          };
        }
      }, [snap, isStaleCard]);

      useEffect(() => {
        const myId = cardInstanceIdRef.current;
        // Close any older card's fullscreen modal & mark older Blueprint cards as superseded
        window.dispatchEvent(new CustomEvent("oo-close-modals"));
        window.dispatchEvent(new CustomEvent("oo-blueprint-mounted", { detail: { id: myId } }));
        window.dispatchEvent(new CustomEvent("oo:studio-state-changed"));
        const onCloseAll = () => setFullscreen(false);
        const onNewBp = (ev) => {
          if (ev?.detail?.id && ev.detail.id !== myId) {
            setIsStaleCard(true);
            setFullscreen(false);
          }
        };
        window.addEventListener("oo-close-modals", onCloseAll);
        window.addEventListener("oo-blueprint-mounted", onNewBp);
        return () => {
          window.removeEventListener("oo-close-modals", onCloseAll);
          window.removeEventListener("oo-blueprint-mounted", onNewBp);
        };
      }, []);

      useEffect(() => {
        if (data?.studio_snapshot) {
          setSnap(data.studio_snapshot);
          try {
            window.dispatchEvent(new CustomEvent("oo:studio-state-changed"));
          } catch {}
        } else {
          refreshDiagramState();
        }
      }, [data?.studio_snapshot, data?.blueprint_fingerprint, refreshDiagramState]);

      const domainOts = useMemo(() => {
        const list = (snap?.object_types || []).filter((o) => o.name !== "WorkItem");
        const acts = snap?.actions || [];
        const scoreOt = (o) => {
          const stCnt = Object.keys(o.transitions || {}).length;
          const actCnt = acts.filter(
            (a) => a.action_kind !== "work_item" && a.primary_object_type === o.name
          ).length;
          return stCnt * 10 + actCnt;
        };
        return [...list].sort((a, b) => scoreOt(b) - scoreOt(a));
      }, [snap]);
      const fsmOts = useMemo(() => {
        const list = domainOts.filter((o) => Object.keys(o.transitions || {}).length > 0);
        const acts = snap?.actions || [];
        return [...list].sort((a, b) => {
          const aTrans = acts.filter(
            (x) => x.primary_object_type === a.name && x.action_kind === "transition"
          ).length;
          const bTrans = acts.filter(
            (x) => x.primary_object_type === b.name && x.action_kind === "transition"
          ).length;
          if (bTrans !== aTrans) return bTrans - aTrans;
          return Object.keys(b.transitions || {}).length - Object.keys(a.transitions || {}).length;
        });
      }, [domainOts, snap]);

      const initialViewKind =
        data?.view_kind === "state_flow" ||
        data?.view_kind === "roles" ||
        data?.view_kind === "actions"
          ? data.view_kind
          : "domain_graph";
      const [viewKind, setViewKind] = useState(initialViewKind);
      const [selectedOt, setSelectedOt] = useState(
        data?.focus_object_type || (data?.view_kind === "state_flow" && fsmOts[0]?.name) || ""
      );
      const [selectedAction, setSelectedAction] = useState("");
      const [scale, setScale] = useState(1);
      const [showAbortEdges, setShowAbortEdges] = useState(false);
      const [fullscreen, setFullscreen] = useState(false);

      useEffect(() => {
        if (!selectedOt && viewKind === "state_flow" && fsmOts.length > 0) {
          setSelectedOt(data?.focus_object_type || fsmOts[0].name);
        }
      }, [selectedOt, viewKind, fsmOts, data?.focus_object_type]);

      const activeFsmOt = useMemo(
        () => fsmOts.find((o) => o.name === selectedOt) || fsmOts[0] || null,
        [fsmOts, selectedOt]
      );
      const inspectedOt = useMemo(
        () => (snap?.object_types || []).find((o) => o.name === selectedOt) || null,
        [snap, selectedOt]
      );
      const domainActions = useMemo(
        () => (snap?.actions || []).filter((a) => a.action_kind !== "work_item"),
        [snap]
      );
      const { internalRoleCount, externalRoleCount, visibleRoleCount } = useMemo(() => {
        const allR = snap?.roles || [];
        const nonAdmin = allR.filter((r) => r.name !== "admin");
        const shown =
          nonAdmin.length === 0
            ? allR
            : allR.filter((r) => {
                if (r.name !== "admin") return true;
                return domainActions.some(
                  (a) =>
                    !a.allowed_roles || a.allowed_roles.length === 0 || a.allowed_roles.includes("admin")
                );
              });
        const extCnt = shown.filter((r) => r.kind === "external").length;
        return {
          internalRoleCount: shown.length - extCnt,
          externalRoleCount: extCnt,
          visibleRoleCount: shown.length,
        };
      }, [snap, domainActions]);

      if (!snap) {
        return jsx("div", {
          className: "oo-inline-card",
          style: { padding: "14px", color: "#64748b" },
          children: "正在加载业务蓝图...",
        });
      }

      const modelTitleZh = String(snap.active_model?.title_zh || data.title_zh || "").trim();
      const rawCaptionZh = String(data.caption_zh || "").trim();
      const blueprintTitle = modelTitleZh || rawCaptionZh || "业务蓝图";
      const blueprintSubtitle =
        viewKind === initialViewKind && rawCaptionZh && modelTitleZh && rawCaptionZh !== modelTitleZh
          ? rawCaptionZh
          : "";
      const roleSummaryLabel =
        externalRoleCount > 0
          ? `${internalRoleCount} 个内部岗位 · ${externalRoleCount} 个外部角色`
          : `${visibleRoleCount} 个岗位`;
      const roleTabLabel =
        externalRoleCount > 0
          ? `岗位与权限 (${internalRoleCount}+${externalRoleCount})`
          : `岗位与权限 (${visibleRoleCount})`;

      const renderMainBody = (isModal) => {
        if (isStaleCard && !staleExpanded && !isModal) {
          return jsxs("div", {
            className: "oo-inline-card",
            "data-oo-diagram-card": viewKind,
            "data-oo-card-layer": "m1-blueprint",
            "data-oo-stale-blueprint": "true",
            children: [
              jsxs("div", {
                className: "oo-card-head",
                children: [
                  jsxs("div", {
                    className: "oo-card-title-group",
                    children: [
                      jsx("span", {
                        className: "oo-badge oo-badge-neutral",
                        children: "📦 旧版蓝图（已更新）",
                      }),
                      jsx("span", {
                        className: "oo-card-title",
                        children: blueprintTitle,
                      }),
                    ],
                  }),
                  jsx("button", {
                    type: "button",
                    className: "oo-btn",
                    style: { padding: "3px 9px", fontSize: "11.5px" },
                    onClick: () => setStaleExpanded(true),
                    children: "展开查看旧版",
                  }),
                ],
              }),
            ],
          });
        }
        return jsxs("div", {
          className: isModal ? "oo-modal-box" : "oo-inline-card",
          "data-oo-diagram-card": viewKind,
          "data-oo-card-layer": "m1-blueprint",
          children: [
            jsxs("div", {
              className: "oo-card-head",
              children: [
                jsxs("div", {
                  className: "oo-card-title-group",
                  children: [
                    jsx("span", {
                      className: isStaleCard ? "oo-badge oo-badge-neutral" : "oo-badge oo-badge-info",
                      children: isStaleCard ? "📦 旧版蓝图（已更新）" : "📐 业务蓝图",
                    }),
                    jsx("span", {
                      className: "oo-card-title",
                      children: blueprintTitle,
                    }),
                    isStaleCard && !isModal
                      ? jsx("button", {
                          type: "button",
                          className: "oo-btn",
                          style: { padding: "2px 8px", fontSize: "11.5px" },
                          onClick: () => setStaleExpanded(false),
                          children: "收起旧版",
                        })
                      : null,
                    jsx("span", {
                      className:
                        data.health_verdict === "HEALTHY"
                          ? "oo-badge oo-badge-ok"
                          : "oo-badge oo-badge-err",
                      children:
                        data.health_verdict === "HEALTHY" ? "规则校验通过" : "存在规则提醒",
                    }),
                    jsx("span", {
                      className: "oo-badge oo-badge-neutral",
                      children: `${domainOts.length} 个业务对象 · ${domainActions.length} 项业务动作 · ${roleSummaryLabel}`,
                    }),
                  ],
                }),
                jsxs("div", {
                  className: "oo-card-title-group",
                  children: [
                    jsxs("div", {
                      className: "oo-seg",
                      children: [
                        jsx("button", {
                          type: "button",
                          className: "oo-seg-btn",
                          "data-active": String(viewKind === "domain_graph"),
                          onClick: () => setViewKind("domain_graph"),
                          children: "对象关系图",
                        }),
                        jsx("button", {
                          type: "button",
                          className: "oo-seg-btn",
                          "data-active": String(viewKind === "state_flow"),
                          onClick: () => setViewKind("state_flow"),
                          children: "状态流转图",
                        }),
                        jsx("button", {
                          type: "button",
                          className: "oo-seg-btn",
                          "data-active": String(viewKind === "roles"),
                          onClick: () => setViewKind("roles"),
                          children: roleTabLabel,
                        }),
                        jsx("button", {
                          type: "button",
                          className: "oo-seg-btn",
                          "data-active": String(viewKind === "actions"),
                          onClick: () => setViewKind("actions"),
                          children: "动作与规则",
                        }),
                      ],
                    }),
                    jsx("button", {
                      type: "button",
                      className: "oo-btn",
                      onClick: () => {
                        setScale(isModal ? 1 : 1.2);
                        setFullscreen(!isModal);
                      },
                      children: isModal ? "✕ 关闭全屏" : "⤢ 放大查看",
                    }),
                  ],
                }),
              ],
            }),
            jsxs(Fragment, {
              children: [
                blueprintDiff && !isStaleCard
                  ? jsxs("div", {
                      "data-oo-blueprint-diff": "true",
                      style: {
                        display: "flex",
                        flexWrap: "wrap",
                        alignItems: "center",
                        gap: "6px",
                        padding: "7px 14px",
                        background: "#eff6ff",
                        borderBottom: "1px solid #bfdbfe",
                        fontSize: "12px",
                        color: "#1e40af",
                      },
                      children: [
                        jsx("strong", { children: "✨ 本次更新：" }),
                        ...Object.values(blueprintDiff.modifiedObjects || {}).map((mo) =>
                          jsx(
                            "span",
                            {
                              className: "oo-badge oo-badge-info",
                              children: `✏️ 更新「${mo.display_label}」（${mo.reasons.join("、")}）`,
                            },
                            `diff-mod-obj-${mo.name}`
                          )
                        ),
                        ...Object.values(blueprintDiff.modifiedActions).map((ma) =>
                          jsx(
                            "span",
                            {
                              className: "oo-badge oo-badge-info",
                              children: `✏️ 修改「${ma.display_label}」（${ma.reasons.join("、")}）`,
                            },
                            `diff-mod-${ma.name}`
                          )
                        ),
                        blueprintDiff.addedObjects.length > 0
                          ? jsx("span", {
                              className: "oo-badge oo-badge-ok",
                              children: `✨ 新增对象：${blueprintDiff.addedObjects.join("、")}`,
                            })
                          : null,
                        blueprintDiff.addedRoles.length > 0
                          ? jsx("span", {
                              className: "oo-badge oo-badge-ok",
                              children: `✨ 新增岗位：${blueprintDiff.addedRoles.join("、")}`,
                            })
                          : null,
                        blueprintDiff.addedActions.length > 0
                          ? jsx("span", {
                              className: "oo-badge oo-badge-ok",
                              children: `✨ 新增动作：${blueprintDiff.addedActions.map((a) => a.display_label).join("、")}`,
                            })
                          : null,
                        blueprintDiff.removedObjects.length > 0
                          ? jsx("span", {
                              className: "oo-badge oo-badge-err",
                              children: `🗑 已移除对象：${blueprintDiff.removedObjects.join("、")}`,
                            })
                          : null,
                        blueprintDiff.removedRoles.length > 0
                          ? jsx("span", {
                              className: "oo-badge oo-badge-err",
                              children: `🗑 已移除岗位：${blueprintDiff.removedRoles.join("、")}`,
                            })
                          : null,
                        blueprintDiff.removedActions.length > 0
                          ? jsx("span", {
                              className: "oo-badge oo-badge-err",
                              children: `🗑 已移除动作：${blueprintDiff.removedActions
                                .slice(0, 4)
                                .map((a) => a.display_label)
                                .join("、")}${blueprintDiff.removedActions.length > 4 ? ` 等 ${blueprintDiff.removedActions.length} 项` : ""}`,
                            })
                          : null,
                      ],
                    })
                  : null,
                blueprintSubtitle && !(blueprintDiff && !isStaleCard)
                  ? jsx("div", {
                      style: {
                        padding: "6px 14px",
                        fontSize: "12px",
                        color: "#475569",
                        background: "#f8fafc",
                        borderBottom: "1px solid #e2e8f0",
                      },
                      children: `📝 ${blueprintSubtitle}`,
                    })
                  : null,
                    viewKind === "domain_graph"
              ? jsxs(Fragment, {
                  children: [
                    jsx("div", {
                      className: "oo-svg-wrap",
                      "data-fullscreen": String(Boolean(isModal)),
                      children: jsx(OoCardErrorBoundary, {
                        inline: true,
                        titleZh: "对象关系图渲染遇到异常",
                        resetKey: `${viewKind}:${selectedOt}:${scale}`,
                        children: jsx(DomainGraphSvg, {
                          snapshot: snap,
                          selectedOt,
                          onSelectOt: setSelectedOt,
                          scale,
                        }),
                      }),
                    }),
                    jsxs("div", {
                      className: "oo-zoom-bar",
                      children: [
                        jsx("button", {
                          type: "button",
                          className: "oo-btn",
                          onClick: () => setScale((s) => Math.min(1.8, +(s + 0.15).toFixed(2))),
                          children: "＋",
                        }),
                        jsx("button", {
                          type: "button",
                          className: "oo-btn",
                          onClick: () => setScale((s) => Math.max(0.65, +(s - 0.15).toFixed(2))),
                          children: "－",
                        }),
                        jsx("button", {
                          type: "button",
                          className: "oo-btn",
                          onClick: () => setScale(1),
                          children: scale === 1 ? "适配窗口" : `${Math.round(scale * 100)}% · 适配`,
                        }),
                        jsx("span", {
                          style: {
                            fontSize: "11px",
                            color: "#64748b",
                            alignSelf: "center",
                            padding: "0 6px",
                          },
                          children: "箭头方向：上游基础档案 → 下游业务关联 · 点击任意业务对象查看字段与相关动作",
                        }),
                      ],
                    }),
                    inspectedOt
                      ? jsx(DomainObjectInspector, {
                          ot: inspectedOt,
                          snapshot: snap,
                          onClose: () => setSelectedOt(""),
                        })
                      : null,
                  ],
                })
              : null,
            viewKind === "state_flow"
              ? jsxs(Fragment, {
                  children: [
                    fsmOts.length > 1
                      ? jsx("div", {
                          className: "oo-pill-bar",
                          children: fsmOts.map((o) =>
                            jsx(
                              "button",
                              {
                                type: "button",
                                className: "oo-pill-choice",
                                "data-active": String((activeFsmOt?.name || "") === o.name),
                                onClick: () => {
                                  setSelectedOt(o.name);
                                  setSelectedAction("");
                                },
                                children: o.display_label,
                              },
                              o.name
                            )
                          ),
                        })
                      : null,
                    jsx("div", {
                      className: "oo-svg-wrap",
                      "data-fullscreen": String(Boolean(isModal)),
                      style: { padding: "8px 10px" },
                      children: activeFsmOt
                        ? jsx(OoCardErrorBoundary, {
                            inline: true,
                            titleZh: "状态流转图渲染遇到异常",
                            resetKey: `${viewKind}:${activeFsmOt?.name || ""}:${scale}:${showAbortEdges}`,
                            children: jsx(StateFlowSvg, {
                              ot: activeFsmOt,
                              actions: snap.actions,
                              statusLabels: snap.status_labels,
                              selectedAction,
                              onSelectAction: setSelectedAction,
                              scale,
                              showAbortEdges,
                            }),
                          })
                        : jsx("div", {
                            style: { padding: "20px", color: "#64748b" },
                            children: "当前暂无带流转状态的业务对象。",
                          }),
                    }),
                    activeFsmOt
                      ? jsxs("div", {
                          className: "oo-zoom-bar",
                          children: [
                            jsx("button", {
                              type: "button",
                              className: "oo-btn",
                              onClick: () =>
                                setScale((s) => Math.min(1.8, +(s + 0.15).toFixed(2))),
                              children: "＋",
                            }),
                            jsx("button", {
                              type: "button",
                              className: "oo-btn",
                              onClick: () =>
                                setScale((s) => Math.max(0.75, +(s - 0.15).toFixed(2))),
                              children: "－",
                            }),
                            jsx("button", {
                              type: "button",
                              className: "oo-btn",
                              onClick: () => setScale(1),
                              children: scale === 1 ? "适配窗口" : `${Math.round(scale * 100)}% · 适配`,
                            }),
                            (() => {
                              const abortLabels = [];
                              const transMap = activeFsmOt.transitions || {};
                              for (const s of Object.values(transMap).flat()) {
                                if ((transMap[s] || []).length > 0) continue;
                                const l = String((snap.status_labels && snap.status_labels[s]) || s);
                                if (
                                  /(取消|驳回|作废|拒绝|报废|终止|放弃|关闭|流失|撤回|撤单|退单|失败|失效|超时|cancel|reject|void|abort)/i.test(
                                    l
                                  ) &&
                                  !abortLabels.includes(l)
                                ) {
                                  abortLabels.push(l);
                                }
                              }
                              return abortLabels.length > 0
                                ? jsx("button", {
                                    type: "button",
                                    className: "oo-btn",
                                    "data-oo-toggle-abort-edges": "true",
                                    onClick: () => setShowAbortEdges((v) => !v),
                                    children: showAbortEdges
                                      ? "👁 收起取消/终止分支"
                                      : `👁 展开取消/终止分支（${abortLabels.join("/")}）`,
                                  })
                                : null;
                            })(),
                            jsx("span", {
                              style: {
                                fontSize: "11px",
                                color: "#64748b",
                                alignSelf: "center",
                                padding: "0 6px",
                              },
                              children:
                                scale > 1
                                  ? "已放大显示，可左右滑动查看 · 蓝线正常流转 · 琥珀线含 🔒 条件 · 🔗 自动联动 · 橙虚线 ↩ 退回返工"
                                  : "蓝线正常流转 · 琥珀线含 🔒 条件 · 🔗 自动联动 · 橙虚线 ↩ 退回返工 · 点击连线看详情",
                            }),
                          ],
                        })
                      : null,
                    selectedAction
                      ? (() => {
                          const act = (snap.actions || []).find((a) => a.name === selectedAction);
                          if (!act) return null;
                          return jsxs("div", {
                            className: "oo-inspector",
                            children: [
                              jsxs("div", {
                                className: "oo-inspector-head",
                                children: [
                                  jsxs("div", {
                                    className: "oo-card-title-group",
                                    children: [
                                      jsx("span", {
                                        className: "oo-card-title",
                                        children: `⚡ 业务动作详情 · ${act.display_label}`,
                                      }),
                                      act.action_kind === "transition"
                                        ? jsx("span", {
                                            className: "oo-badge oo-badge-info",
                                            children: `${(act.from_statuses || [])
                                              .map((s) => (snap.status_labels && snap.status_labels[s]) || s)
                                              .join("/")} → ${(snap.status_labels && snap.status_labels[act.to_status]) || act.to_status}`,
                                          })
                                        : act.action_kind === "update" && act.allowed_statuses?.length
                                          ? jsx("span", {
                                              className: "oo-badge oo-badge-ok",
                                              children: `✎ 限 ${act.allowed_statuses
                                                .map((s) => (snap.status_labels && snap.status_labels[s]) || s)
                                                .join("/")} 修订`,
                                            })
                                          : null,
                                    ],
                                  }),
                                  jsxs("div", {
                                    className: "oo-card-title-group",
                                    children: [
                                      jsx("button", {
                                        type: "button",
                                        className: "oo-btn",
                                        onClick: () => setSelectedAction(""),
                                        children: "收起",
                                      }),
                                    ],
                                  }),
                                ],
                              }),
                              jsx("div", {
                                style: { fontSize: "12.5px", color: "#334155" },
                                children: `允许执行岗位：${
                                  (act.allowed_role_labels || []).join("、") || "内部岗位"
                                } · 需填写信息：${
                                  (() => {
                                    const actOt = (snap.object_types || []).find(
                                      (o) => o.name === act.primary_object_type
                                    );
                                    const otPk = actOt?.primary_key || "";
                                    const visibleReqs = (act.params_schema?.required || []).filter(
                                      (r) => !(otPk && r === otPk)
                                    );
                                    return (
                                      visibleReqs
                                        .map(
                                          (r) =>
                                            (act.param_labels &&
                                            act.param_labels[r] &&
                                            act.param_labels[r] !== r
                                              ? act.param_labels[r]
                                              : "") ||
                                            resolveFieldLabelZh(snap, r, actOt) ||
                                            act.params_schema?.properties?.[r]?.title ||
                                            r
                                        )
                                        .join("、") || "无（确认即可）"
                                    );
                                  })()
                                }`,
                              }),
                              act.guards?.length
                                ? jsx("div", {
                                    style: { marginTop: "6px", fontSize: "12px", color: "#92400e" },
                                    children: `🔒 办理条件：${act.guards
                                      .map((g) => {
                                        const sum = String(g.summary_zh || "").trim();
                                        const msg = String(g.message || "").trim();
                                        const norm = (s) =>
                                          s
                                            .replace(/[\s，。、；：:,.!！?？「」『』（）()]/g, "")
                                            .replace(/(必须由|需要由|须由|需由|必须|需要|须|需)/g, "需")
                                            .replace(/(审批|核准|批准|放行|签批|处理|办理)/g, "办");
                                        const ns = norm(sum);
                                        const nm = norm(msg);
                                        const charOverlap = (() => {
                                          if (!ns || !nm) return 1;
                                          const sSet = new Set(ns.split(""));
                                          let hit = 0;
                                          for (const ch of nm) if (sSet.has(ch)) hit++;
                                          return hit / nm.length;
                                        })();
                                        const isRedundant =
                                          !msg ||
                                          (ns && (ns.includes(nm) || nm.includes(ns) || charOverlap >= 0.72));
                                        if (!sum) return msg;
                                        return isRedundant ? sum : `${sum}（说明：${msg}）`;
                                      })
                                      .join("；")}`,
                                  })
                                : null,
                              act.linked_effects?.length
                                ? jsx("div", {
                                    "data-oo-linked-effects": "true",
                                    style: {
                                      marginTop: "6px",
                                      fontSize: "12px",
                                      color: "#1e40af",
                                      fontWeight: 600,
                                    },
                                    children: `🔗 同时自动更新：${act.linked_effects
                                      .map(fmtLinkedEffect)
                                      .join("；")}`,
                                  })
                                : null,
                            ],
                          });
                        })()
                      : null,
                  ],
                })
              : null,
            viewKind === "roles"
              ? jsx(RoleBlueprintPanel, {
                  snapshot: snap,
                  isModal: Boolean(isModal),
                  baseUrl,
                  onSnapUpdated: setSnap,
                })
              : null,
            viewKind === "actions"
              ? jsx(LogicBlueprintPanel, {
                  snapshot: snap,
                  blueprintDiff: isStaleCard ? null : blueprintDiff,
                })
              : null,
                  ],
                }),
          ],
        });
      };

      return jsxs(Fragment, {
        children: [
          renderMainBody(false),
          fullscreen
            ? jsx("div", {
                className: "oo-modal-backdrop",
                onClick: (e) => {
                  if (e.target === e.currentTarget) setFullscreen(false);
                },
                children: renderMainBody(true),
              })
            : null,
        ],
      });
    }

    function OoLedgerFunctionRunner({ snap, baseUrl, currentActor }) {
      const queryFunctions = useMemo(
        () => (snap?.functions || []).filter((f) => f.kind === "query"),
        [snap]
      );
      const [selectedFn, setSelectedFn] = useState(() => queryFunctions[0]?.name || "");
      const [paramVals, setParamVals] = useState({});
      const [busy, setBusy] = useState(false);
      const [runOut, setRunOut] = useState(null);

      useEffect(() => {
        if (
          queryFunctions.length > 0 &&
          (!selectedFn || !queryFunctions.some((f) => f.name === selectedFn))
        ) {
          setSelectedFn(queryFunctions[0].name);
        }
      }, [queryFunctions, selectedFn]);

      const activeFn = useMemo(
        () => queryFunctions.find((f) => f.name === selectedFn) || null,
        [queryFunctions, selectedFn]
      );

      useEffect(() => {
        if (!activeFn) {
          setParamVals({});
          return;
        }
        const props = activeFn.params_schema?.properties || {};
        const init = {};
        for (const [k, sc] of Object.entries(props)) {
          if (sc && sc.default !== undefined) init[k] = sc.default;
          else if (sc && sc.type === "boolean") init[k] = false;
          else init[k] = "";
        }
        setParamVals(init);
        setRunOut(null);
      }, [activeFn?.name]);

      const runFunction = async () => {
        if (!activeFn) return;
        setBusy(true);
        try {
          const props = activeFn.params_schema?.properties || {};
          const coerced = {};
          for (const [k, sc] of Object.entries(props)) {
            const raw = paramVals[k];
            if (sc?.type === "integer") {
              if (raw !== "" && raw !== undefined && raw !== null) coerced[k] = parseInt(raw, 10);
            } else if (sc?.type === "number") {
              if (raw !== "" && raw !== undefined && raw !== null) coerced[k] = parseFloat(raw);
            } else if (sc?.type === "boolean") {
              coerced[k] = Boolean(raw);
            } else if (raw !== "" && raw !== undefined && raw !== null) {
              coerced[k] = raw;
            }
          }
          const resp = await fetch(`${baseUrl}/api/builder/studio/function`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              function_name: activeFn.name,
              params: coerced,
              actor_id: currentActor?.actor_id || "",
              instance_id: snap?.active_instance?.instance_id || "",
            }),
          });
          const res = await resp.json();
          setRunOut(res);
        } catch (err) {
          setRunOut({ ok: false, business_hint: String(err) });
        } finally {
          setBusy(false);
        }
      };

      if (queryFunctions.length === 0) {
        return jsx("div", {
          "data-oo-functions-runner": "empty",
          style: {
            padding: "14px",
            borderRadius: "8px",
            background: "#f8fafc",
            border: "1px dashed #cbd5e1",
            color: "#64748b",
            fontSize: "12.5px",
          },
          children:
            "当前业务模型暂未注册只读计算函数（Function）。如需在台账中直接跑汇总统计、费用测算或齐套核验，可在对话中要求新增计算函数。",
        });
      }

      const propsEntries = Object.entries(activeFn?.params_schema?.properties || {});
      const reqSet = new Set(activeFn?.params_schema?.required || []);

      return jsxs("div", {
        "data-oo-functions-runner": "true",
        style: { display: "flex", flexDirection: "column", gap: "10px" },
        children: [
          jsxs("div", {
            style: {
              display: "flex",
              alignItems: "center",
              flexWrap: "wrap",
              gap: "8px",
              padding: "10px 12px",
              borderRadius: "9px",
              background: "#f8fafc",
              border: "1px solid #e2e8f0",
            },
            children: [
              jsx("span", {
                style: { fontSize: "12px", fontWeight: 700, color: "#0f172a" },
                children: "选择只读函数：",
              }),
              jsx("select", {
                className: "oo-select",
                style: { width: "auto", minWidth: "240px" },
                "data-oo-function-select": "true",
                value: activeFn?.name || "",
                onChange: (e) => setSelectedFn(e.target.value),
                children: queryFunctions.map((fn) =>
                  jsx(
                    "option",
                    {
                      value: fn.name,
                      children: `${fn.name}${fn.description ? ` — ${fn.description}` : ""}`,
                    },
                    fn.name
                  )
                ),
              }),
              jsx("span", {
                className: "oo-badge oo-badge-ok",
                children: "🔒 只读运算 · 严守当前账号隔离与脱敏",
              }),
            ],
          }),
          activeFn?.description
            ? jsx("div", {
                style: { fontSize: "12px", color: "#475569", padding: "0 2px" },
                children: `函数说明：${activeFn.description}`,
              })
            : null,
          propsEntries.length > 0
            ? jsx("div", {
                style: {
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fill, minmax(220px, 1fr))",
                  gap: "10px",
                },
                children: propsEntries.map(([pname, sc]) =>
                  jsxs(
                    "label",
                    {
                      style: { display: "flex", flexDirection: "column", gap: "4px", fontSize: "12px" },
                      children: [
                        jsx("span", {
                          style: { fontWeight: 600, color: "#334155" },
                          children: `${sc?.title || pname}${reqSet.has(pname) ? " *" : ""}`,
                        }),
                        sc?.type === "boolean"
                          ? jsx("input", {
                              type: "checkbox",
                              checked: Boolean(paramVals[pname]),
                              onChange: (e) =>
                                setParamVals((p) => ({ ...p, [pname]: e.target.checked })),
                            })
                          : jsx("input", {
                              className: "oo-input",
                              type:
                                sc?.type === "integer" || sc?.type === "number" ? "number" : "text",
                              value: paramVals[pname] ?? "",
                              placeholder: sc?.description || `输入 ${pname}`,
                              onChange: (e) =>
                                setParamVals((p) => ({ ...p, [pname]: e.target.value })),
                            }),
                      ],
                    },
                    `fnp-${pname}`
                  )
                ),
              })
            : null,
          jsxs("div", {
            style: { display: "flex", alignItems: "center", gap: "8px" },
            children: [
              jsx("button", {
                type: "button",
                className: "oo-btn oo-btn-primary",
                "data-oo-run-function-btn": "true",
                disabled: busy || !activeFn,
                onClick: runFunction,
                children: busy ? "运算中..." : "▶ 执行只读函数",
              }),
              jsx("span", {
                style: { fontSize: "11.5px", color: "#64748b" },
                children: `执行身份：${currentActor?.display_name || "系统"}（${currentActor?.role_label || ""}）`,
              }),
            ],
          }),
          runOut
            ? runOut.ok
              ? jsxs("div", {
                  "data-oo-function-result": "ok",
                  style: {
                    padding: "10px 12px",
                    borderRadius: "8px",
                    background: "#f0fdf4",
                    border: "1px solid #bbf7d0",
                  },
                  children: [
                    jsx("div", {
                      style: {
                        fontSize: "12px",
                        fontWeight: 700,
                        color: "#166534",
                        marginBottom: "6px",
                      },
                      children: `✅ 函数「${runOut.function_name}」执行结果`,
                    }),
                    jsx("pre", {
                      style: {
                        margin: 0,
                        padding: "8px 10px",
                        borderRadius: "6px",
                        background: "#ffffff",
                        border: "1px solid #dcfce7",
                        fontSize: "12px",
                        color: "#0f172a",
                        overflowX: "auto",
                        fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace",
                      },
                      children: JSON.stringify(runOut.result, null, 2),
                    }),
                  ],
                })
              : jsx("div", {
                  "data-oo-function-result": "error",
                  style: {
                    padding: "10px 12px",
                    borderRadius: "8px",
                    background: "#fef2f2",
                    border: "1px solid #fecaca",
                    color: "#991b1b",
                    fontSize: "12px",
                    fontWeight: 600,
                  },
                  children: `🛑 执行失败：${runOut.business_hint || runOut.detail || "参数或权限校验未通过"}`,
                })
            : null,
        ],
      });
    }

    function OoInlineReceptionCounterCard({ data }) {
      const baseUrl = data?.studio_snapshot?.base_url || data?.base_url || DEFAULT_OO_BASE;
      const [snap, setSnap] = useState(data?.studio_snapshot || null);
      const [extRole, setExtRole] = useState(() => String(data?.external_role || "").trim());
      const [counterRole, setCounterRole] = useState(() => String(data?.counter_role || "").trim());
      const [session, setSession] = useState(null);
      const [labels, setLabels] = useState(null);
      const [disclosure, setDisclosure] = useState(null);
      const [selectedAction, setSelectedAction] = useState("");
      const [draftParams, setDraftParams] = useState({});
      const [selectedRefs, setSelectedRefs] = useState([]);
      const [utterance, setUtterance] = useState("");
      const [busy, setBusy] = useState(false);
      const [driftNotice, setDriftNotice] = useState("");
      const [errNotice, setErrNotice] = useState("");
      const [immersiveOpen, setImmersiveOpen] = useState(false);
      const [splitMode, setSplitMode] = useState(false);
      const [rightRefreshTick, setRightRefreshTick] = useState(0);
      const [sessionNonce, setSessionNonce] = useState(0);
      const [showOptionalParams, setShowOptionalParams] = useState(false);
      const [editingProposal, setEditingProposal] = useState(false);
      const [lastReceiptSummary, setLastReceiptSummary] = useState("");
      const inputRef = useRef(null);
      const turnsBoxRef = useRef(null);

      const refreshSnap = useCallback(async () => {
        try {
          const resp = await fetch(`${baseUrl}/api/builder/studio/state`, { cache: "no-store" });
          if (resp.ok) {
            const st = await resp.json();
            if (st?.ok) setSnap(st);
          }
        } catch {}
      }, [baseUrl]);

      useEffect(() => {
        if (!snap) refreshSnap();
      }, [snap, refreshSnap]);

      useEffect(() => {
        const onStudioStateChanged = () => {
          refreshSnap();
          setRightRefreshTick((n) => n + 1);
        };
        window.addEventListener("oo:studio-state-changed", onStudioStateChanged);
        return () => window.removeEventListener("oo:studio-state-changed", onStudioStateChanged);
      }, [refreshSnap]);

      useEffect(() => {
        if (turnsBoxRef.current) {
          turnsBoxRef.current.scrollTop = turnsBoxRef.current.scrollHeight;
        }
      }, [session?.turns?.length, session?.phase]);

      useEffect(() => {
        if (!immersiveOpen) return;
        const onKey = (ev) => {
          if (ev.key === "Escape") setImmersiveOpen(false);
        };
        window.addEventListener("keydown", onKey);
        return () => window.removeEventListener("keydown", onKey);
      }, [immersiveOpen]);

      const extRoles = useMemo(() => snap?.external_roles || [], [snap]);
      const winRoles = useMemo(() => snap?.window_roles || [], [snap]);

      useEffect(() => {
        if (!snap) return;
        if (!extRole && extRoles.length > 0) {
          setExtRole(extRoles[0].name);
        }
      }, [snap, extRole, extRoles]);

      const activeExtObj = useMemo(
        () => extRoles.find((r) => r.name === extRole) || extRoles[0] || null,
        [extRoles, extRole]
      );

      const allowedWindowRoles = useMemo(() => {
        if (!activeExtObj) return winRoles;
        const explicit = activeExtObj.allowed_target_roles || [];
        if (explicit.length > 0) {
          const filtered = winRoles.filter((w) => explicit.includes(w.name));
          if (filtered.length > 0) return filtered;
        }
        return winRoles;
      }, [activeExtObj, winRoles]);

      useEffect(() => {
        if (!activeExtObj || allowedWindowRoles.length === 0) return;
        if (!counterRole || !allowedWindowRoles.some((w) => w.name === counterRole)) {
          setCounterRole(allowedWindowRoles[0].name);
        }
      }, [activeExtObj, allowedWindowRoles, counterRole]);

      const activeCounterObj = useMemo(
        () => allowedWindowRoles.find((w) => w.name === counterRole) || allowedWindowRoles[0] || null,
        [allowedWindowRoles, counterRole]
      );

      const activeInstanceId = snap?.active_instance?.instance_id || data?.instance_id || "scratch";

      const openFreshSession = useCallback(
        async (eRole, cRole, instId) => {
          if (!eRole || !cRole) return;
          setBusy(true);
          setErrNotice("");
          setDriftNotice("");
          try {
            const resp = await fetch(`${baseUrl}/api/builder/studio/negotiation/open`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                external_role: eRole,
                counter_role: cRole,
                intent_text: "",
                instance_id: instId || undefined,
              }),
            });
            const body = await resp.json();
            if (!resp.ok || !body?.ok) {
              setErrNotice(body?.business_hint || body?.detail || "无法打开接待柜台协商会话");
              setSession(null);
              setDisclosure(null);
              return;
            }
            setSession(body.session);
            setLabels(body.labels || null);
            const pkt = body.turn?.disclosure || null;
            setDisclosure(pkt);
            setSelectedRefs([]);
            setDraftParams({});
            setEditingProposal(false);
            const reqActs = pkt?.requestable_actions || [];
            setSelectedAction(reqActs.length >= 1 ? reqActs[0].action_name : "");
          } catch (err) {
            setErrNotice(`接待柜台连接失败：${err?.message || String(err)}`);
          } finally {
            setBusy(false);
          }
        },
        [baseUrl]
      );

      useEffect(() => {
        if (activeExtObj?.name && activeCounterObj?.name) {
          refreshSnap();
          setRightRefreshTick((n) => n + 1);
          openFreshSession(activeExtObj.name, activeCounterObj.name, activeInstanceId);
        }
      }, [activeExtObj?.name, activeCounterObj?.name, activeInstanceId, sessionNonce, openFreshSession, refreshSnap]);

      const getObjLabel = (otName) =>
        labels?.objects?.[otName] ||
        (snap?.object_types || []).find((o) => o.name === otName)?.display_label ||
        otName;
      const getActLabel = (actName) =>
        labels?.actions?.[actName] ||
        (snap?.actions || []).find((a) => a.name === actName)?.display_label ||
        actName;
      const getFieldLabel = (otName, fld) =>
        labels?.field_overrides?.[`${otName}.${fld}`] ||
        labels?.fields?.[`${otName}.${fld}`] ||
        labels?.fields?.[fld] ||
        resolveFieldLabelZh(snap, fld) ||
        fld;
      const getStatusLabel = (st) => labels?.statuses?.[st] || snap?.status_labels?.[st] || String(st ?? "");
      const getRecFriendlyTitle = (rec) => {
        if (!rec) return "";
        const rawTitle = String(rec.title || "").trim();
        if (rawTitle && rawTitle !== rec.object_id) return rawTitle;
        for (const [fk, fv] of Object.entries(rec.fields || {})) {
          if (typeof fv === "string") {
            const cv = fv.trim();
            if (cv && cv !== rec.object_id && /(name|title|label|display_name|名称|姓名|标题)/i.test(fk)) {
              return cv;
            }
          }
        }
        return String(rec.object_id || "");
      };
      const getFriendlyIdValue = (rawVal) => {
        if (typeof rawVal !== "string") return String(rawVal ?? "");
        const trimmed = rawVal.trim();
        const hit = (disclosure?.records || []).find((r) => r.object_id === trimmed);
        if (!hit) return trimmed;
        const friendly = getRecFriendlyTitle(hit);
        return friendly && friendly !== hit.object_id ? `${friendly}（${hit.object_id}）` : hit.object_id;
      };

      const activeReqAction = useMemo(
        () => (disclosure?.requestable_actions || []).find((a) => a.action_name === selectedAction) || null,
        [disclosure, selectedAction]
      );

      const toggleSelectRecord = (rec) => {
        const key = `${rec.object_type}::${rec.object_id}`;
        const exists = selectedRefs.some((r) => `${r[0]}::${r[1]}` === key);
        const nextRefs = exists
          ? selectedRefs.filter((r) => `${r[0]}::${r[1]}` !== key)
          : [...selectedRefs, [rec.object_type, rec.object_id, rec.version]];
        setSelectedRefs(nextRefs);
        if (!exists) {
          // Auto-bind matching PK or ObjectProperty param in draftParams so user never hand-types IDs!
          const recOtDef = (snap?.object_types || []).find((o) => o.name === rec.object_type);
          const pkName = recOtDef?.primary_key || "";
          const targetActDef =
            (disclosure?.requestable_actions || []).find((a) => a.action_name === selectedAction) ||
            (disclosure?.requestable_actions || [])[0] ||
            null;
          const actMeta = (snap?.actions || []).find((a) => a.name === targetActDef?.action_name);
          const primaryOtDef = actMeta?.primary_object_type
            ? (snap?.object_types || []).find((o) => o.name === actMeta.primary_object_type)
            : null;
          const primaryOtFieldsByName = Object.fromEntries(
            (primaryOtDef?.fields || []).map((f) => [f.name, f])
          );
          const props = targetActDef?.param_json_schema?.properties || {};
          const updates = {};
          if (pkName && Object.prototype.hasOwnProperty.call(props, pkName)) {
            if (actMeta?.action_kind !== "create" || rec.object_type !== primaryOtDef?.name) {
              updates[pkName] = rec.object_id;
            }
          }
          for (const [pn, ps] of Object.entries(props)) {
            const linkOt = ps?.range || primaryOtFieldsByName[pn]?.link_target || "";
            if (linkOt === rec.object_type && !ps?.multiple) {
              updates[pn] = rec.object_id;
            }
          }
          if (Object.keys(updates).length > 0) {
            setDraftParams((prev) => ({ ...prev, ...updates }));
          }
          if (!selectedAction && targetActDef) {
            setSelectedAction(targetActDef.action_name);
          }
        }
      };

      const sendExchange = async (overrideMsg) => {
        if (!session?.session_id || busy) return;
        const msg = String(overrideMsg !== undefined ? overrideMsg : utterance).trim();
        const cleanedParams = {};
        for (const [k, v] of Object.entries(draftParams || {})) {
          if (v !== "" && v !== null && v !== undefined) {
            const pSchema = activeReqAction?.param_json_schema?.properties?.[k];
            if (pSchema?.type === "integer") {
              const n = parseInt(String(v), 10);
              cleanedParams[k] = Number.isNaN(n) ? v : n;
            } else if (pSchema?.type === "number") {
              const n = Number(v);
              cleanedParams[k] = Number.isNaN(n) ? v : n;
            } else if (pSchema?.type === "boolean") {
              cleanedParams[k] = v === true || v === "true";
            } else {
              cleanedParams[k] = v;
            }
          }
        }
        if (!msg && !selectedAction && Object.keys(cleanedParams).length === 0) return;
        setBusy(true);
        setErrNotice("");
        setDriftNotice("");
        try {
          const resp = await fetch(`${baseUrl}/api/builder/studio/negotiation/exchange`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              session_id: session.session_id,
              utterance: msg || (selectedAction ? `申请办理：${getActLabel(selectedAction)}` : ""),
              target_action: selectedAction || undefined,
              proposed_params: Object.keys(cleanedParams).length > 0 ? cleanedParams : undefined,
              referenced_records: selectedRefs.length > 0 ? selectedRefs : undefined,
              instance_id: activeInstanceId,
            }),
          });
          const body = await resp.json();
          if (!resp.ok || !body?.ok) {
            setErrNotice(body?.business_hint || body?.detail || "本轮协商发送失败");
            return;
          }
          setSession(body.session);
          setEditingProposal(false);
          if (body.labels) setLabels(body.labels);
          if (body.turn?.disclosure) setDisclosure(body.turn.disclosure);
          setUtterance("");
        } catch (err) {
          setErrNotice(`发送失败：${err?.message || String(err)}`);
        } finally {
          setBusy(false);
        }
      };

      const confirmProposal = async () => {
        const prop = session?.active_proposal;
        if (!session?.session_id || !prop || busy) return;
        setBusy(true);
        setErrNotice("");
        setDriftNotice("");
        try {
          const resp = await fetch(`${baseUrl}/api/builder/studio/negotiation/confirm`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              session_id: session.session_id,
              proposal_id: prop.proposal_id,
              proposal_digest: prop.proposal_digest,
              idempotency_key: `dsh-idem-${prop.proposal_id}`,
              instance_id: activeInstanceId,
            }),
          });
          const body = await resp.json();
          if (body?.session) setSession(body.session);
          if (body?.labels) setLabels(body.labels);
          const res = body?.result || {};
          if (res.error_code === "STALE_REFERENCE_DRIFT") {
            if (res.refreshed_disclosure) setDisclosure(res.refreshed_disclosure);
            setSelectedRefs([]);
            setDriftNotice(
              "🔄 引用公开数据刚发生变更，已中止本次落单并自动刷新最新记录，请核对后重新确认提交。"
            );
            return;
          }
          if (!res.ok) {
            if (res.refreshed_disclosure) setDisclosure(res.refreshed_disclosure);
            setErrNotice(res.message || body?.business_hint || "要约确认未通过");
            return;
          }
          setLastReceiptSummary(
            String(prop.summary_text || "") +
              (res.work_item_id ? `（受理编号：${res.work_item_id} · 内部落单后签发正式单号）` : "")
          );
          setRightRefreshTick((n) => n + 1);
          refreshSnap();
          try {
            window.dispatchEvent(new CustomEvent("oo:studio-state-changed"));
          } catch {}
        } catch (err) {
          setErrNotice(`确认提交失败：${err?.message || String(err)}`);
        } finally {
          setBusy(false);
        }
      };

      const cancelNegotiation = async () => {
        if (!session?.session_id || busy) return;
        setBusy(true);
        setErrNotice("");
        try {
          const resp = await fetch(`${baseUrl}/api/builder/studio/negotiation/cancel`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              session_id: session.session_id,
              reason: "用户主动取消本次咨询",
            }),
          });
          const body = await resp.json();
          if (body?.session) setSession(body.session);
        } catch {}
        finally {
          setBusy(false);
        }
      };

      const counterInternalActorId = useMemo(() => {
        if (!snap || !activeCounterObj) return "";
        const match = (snap.demo_actors || []).find(
          (a) => a.role === activeCounterObj.name && a.actor_id !== "act-admin"
        );
        return match?.actor_id || "";
      }, [snap, activeCounterObj]);

      if (!snap) {
        return jsx("div", {
          className: "oo-inline-card",
          "data-oo-reception-counter": "true",
          style: { padding: "14px", color: "#64748b" },
          children: "正在加载接待柜台...",
        });
      }

      const extLabel = activeExtObj?.display_label || activeExtObj?.name || "外部角色";
      const counterLabel = activeCounterObj?.display_label || activeCounterObj?.name || "对外受理窗口";
      const phase = session?.phase || "OPEN";
      const isTerminal = ["MATERIALIZED", "REJECTED", "CANCELLED", "EXPIRED"].includes(phase);
      const missingSet = new Set(disclosure?.missing_fields || []);

      const modelCounterTitle = `${snap.active_model?.title_zh || "业务"} · 对外接待柜台`;
      const rawCounterCaption = String(data?.caption_zh || "").trim();
      const shortCounterTitle =
        rawCounterCaption && rawCounterCaption.length <= 20 && !/左侧|右侧|分栏|对照/.test(rawCounterCaption)
          ? rawCounterCaption
          : modelCounterTitle;
      const counterSubtitle =
        rawCounterCaption && rawCounterCaption !== shortCounterTitle && !/左侧|右侧|分栏|对照/.test(rawCounterCaption)
          ? rawCounterCaption
          : "";

      const renderCounterBody = (inModal = false) =>
        jsxs("div", {
          style: {
            display: "flex",
            flexDirection: "column",
            height: inModal ? "100%" : "auto",
            background: "#ffffff",
          },
          children: [
            // Header bar (role pickers + ledger switcher + fullscreen trigger)
            jsxs("div", {
              className: "oo-card-head",
              children: [
                jsxs("div", {
                  className: "oo-card-title-group",
                  children: [
                    jsx("span", {
                      className: "oo-badge oo-badge-warn",
                      children: "💬 接待柜台",
                    }),
                    jsx("span", {
                      className: "oo-card-title",
                      children: shortCounterTitle,
                    }),
                    jsx(OoInstanceBadgeAndSwitcher, {
                      snap,
                      baseUrl,
                      onSwitched: async () => {
                        await refreshSnap();
                        setSessionNonce((n) => n + 1);
                      },
                    }),
                  ],
                }),
                jsxs("div", {
                  className: "oo-card-title-group",
                  children: [
                    extRoles.length > 0
                      ? jsxs("select", {
                          className: "oo-select",
                          style: { width: "auto", minWidth: "150px" },
                          "data-oo-reception-external-role": "true",
                          value: activeExtObj?.name || "",
                          onChange: (e) => setExtRole(e.target.value),
                          children: extRoles.map((r) =>
                            jsx(
                              "option",
                              { value: r.name, children: `🌐 ${r.display_label || r.name}` },
                              `rext-${r.name}`
                            )
                          ),
                        })
                      : null,
                    allowedWindowRoles.length > 0
                      ? jsxs("select", {
                          className: "oo-select",
                          style: { width: "auto", minWidth: "145px" },
                          "data-oo-reception-counter-role": "true",
                          value: activeCounterObj?.name || "",
                          onChange: (e) => setCounterRole(e.target.value),
                          children: allowedWindowRoles.map((w) =>
                            jsx(
                              "option",
                              { value: w.name, children: `🏢 对话：${w.display_label || w.name}` },
                              `rwin-${w.name}`
                            )
                          ),
                        })
                      : null,
                    !inModal
                      ? jsx("button", {
                          type: "button",
                          className: "oo-btn",
                          "data-oo-open-immersive-drill": "true",
                          style: {
                            padding: "4px 10px",
                            fontSize: "12px",
                            fontWeight: 600,
                            borderColor: "#6366f1",
                            color: "#4338ca",
                            background: "#eef2ff",
                          },
                          onClick: () => setImmersiveOpen(true),
                          children: "⛶ 沉浸试跑",
                        })
                      : null,
                  ],
                }),
              ],
            }),
            counterSubtitle
              ? jsx("div", {
                  style: {
                    padding: "6px 14px",
                    fontSize: "12px",
                    color: "#475569",
                    background: "#f8fafc",
                    borderBottom: "1px solid #e2e8f0",
                  },
                  children: `📝 ${counterSubtitle}`,
                })
              : null,
            // Anti-misinput physical isolation banner
            jsxs("div", {
              "data-oo-reception-isolation-banner": "true",
              style: {
                padding: "7px 14px",
                background: "#eef2ff",
                borderBottom: "1px solid #c7d2fe",
                color: "#312e81",
                fontSize: "12px",
                fontWeight: 600,
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                flexWrap: "wrap",
                gap: "8px",
              },
              children: [
                jsx("span", {
                  children: (() => {
                    const activeMounted = (snap.mounted_actors || []).find(
                      (m) => m.role === activeCounterObj?.name && m.status === "ONLINE"
                    );
                    return activeMounted
                      ? `🛡️ 当前扮演【${extLabel}】对话【${counterLabel}】（🤖 在岗：${activeMounted.display_name}）· 内部台账与敏感字段已自动隔离`
                      : `🛡️ 当前扮演【${extLabel}】对话【${counterLabel}】· 内部台账与敏感字段已自动隔离`;
                  })(),
                }),
                jsx("span", {
                  className: "oo-badge oo-badge-neutral",
                  style: { fontSize: "11px" },
                  children:
                    phase === "OPEN"
                      ? "核对需求中（尚未正式提交）"
                      : phase === "PROPOSED"
                        ? "已生成申请单 · 请核对确认"
                        : phase === "MATERIALIZED"
                          ? "✅ 已正式提交"
                          : phase === "REJECTED"
                            ? "🛑 未通过安全核验"
                            : phase === "EXPIRED"
                              ? "⏱ 申请单已过期"
                              : "已取消（未提交）",
                }),
              ],
            }),
            extRoles.length === 0 || allowedWindowRoles.length === 0
              ? jsx("div", {
                  style: { padding: "16px", fontSize: "13px", color: "#64748b" },
                  children:
                    "当前业务蓝图尚未配置外部角色或对外受理窗口，请先在蓝图中添加外部角色与对外接待岗位。",
                })
              : jsxs("div", {
                  style: {
                    padding: "12px 14px",
                    display: "flex",
                    flexDirection: "column",
                    gap: "10px",
                    overflowY: inModal ? "auto" : "visible",
                    flex: inModal ? 1 : undefined,
                  },
                  children: [
                    // 1) Controlled Public Catalog Records (when configured); skip duplicate gray box when zero views are exposed
                    (disclosure?.records?.length || 0) > 0 || disclosure?.view_name
                      ? jsxs("div", {
                          "data-oo-disclosure-panel": "true",
                          style: {
                            border: "1px solid #e2e8f0",
                            borderRadius: "8px",
                            padding: "9px 11px",
                            background: "#f8fafc",
                          },
                          children: [
                            jsxs("div", {
                              style: {
                                display: "flex",
                                justifyContent: "space-between",
                                alignItems: "center",
                                marginBottom: "6px",
                                flexWrap: "wrap",
                                gap: "6px",
                              },
                              children: [
                                jsx("span", {
                                  style: { fontSize: "12px", fontWeight: 700, color: "#0f172a" },
                                  children: `📋 公开可选项目（${
                                    disclosure?.records?.length ?? 0
                                  } 项 · 点击带入申请）`,
                                }),
                                jsx("span", {
                                  className: "oo-badge oo-badge-neutral",
                                  style: { fontSize: "11px" },
                                  children: "公开服务目录",
                                }),
                              ],
                            }),
                        disclosure?.records?.length > 0
                          ? jsx("div", {
                              "data-oo-disclosure-records": "true",
                              style: {
                                display: "grid",
                                gridTemplateColumns: "repeat(auto-fill, minmax(220px, 1fr))",
                                gap: "6px",
                                maxHeight: "170px",
                                overflowY: "auto",
                              },
                              children: disclosure.records.map((rec) => {
                                const isChosen = selectedRefs.some(
                                  (r) => r[0] === rec.object_type && r[1] === rec.object_id
                                );
                                const previewEntries = Object.entries(rec.fields || {})
                                  .filter(
                                    ([k, v]) =>
                                      v !== null &&
                                      v !== undefined &&
                                      v !== "" &&
                                      v !== "***" &&
                                      v !== -1 &&
                                      k !== "status" &&
                                      String(v) !== rec.object_id &&
                                      String(v) !== rec.title
                                  )
                                  .slice(0, 5);
                                return jsxs(
                                  "button",
                                  {
                                    type: "button",
                                    "data-oo-disclosure-record-id": rec.object_id,
                                    "data-selected": String(isChosen),
                                    onClick: () => toggleSelectRecord(rec),
                                    style: {
                                      textAlign: "left",
                                      padding: "7px 9px",
                                      borderRadius: "7px",
                                      border: isChosen ? "2px solid #2563eb" : "1px solid #cbd5e1",
                                      background: isChosen ? "#eff6ff" : "#ffffff",
                                      cursor: "pointer",
                                      display: "flex",
                                      flexDirection: "column",
                                      gap: "3px",
                                    },
                                    children: [
                                      jsxs("div", {
                                        style: {
                                          display: "flex",
                                          justifyContent: "space-between",
                                          alignItems: "center",
                                          gap: "6px",
                                        },
                                        children: [
                                           jsx("span", {
                                             style: {
                                               fontSize: "12.5px",
                                               fontWeight: 700,
                                               color: "#0f172a",
                                             },
                                             children: `${isChosen ? "✓ " : ""}${getRecFriendlyTitle(rec)}`,
                                           }),
                                          jsx("span", {
                                            style: {
                                              fontSize: "10.5px",
                                              color: "#64748b",
                                              background: "#f1f5f9",
                                              padding: "1px 5px",
                                              borderRadius: "4px",
                                            },
                                            children: `${getObjLabel(rec.object_type)} · v${rec.version}`,
                                          }),
                                        ],
                                      }),
                                      jsxs("div", {
                                        style: {
                                          fontSize: "11px",
                                          color: "#475569",
                                          display: "flex",
                                          flexWrap: "wrap",
                                          gap: "6px",
                                        },
                                        children: [
                                          jsx("span", { children: `编号：${rec.object_id}` }),
                                          rec.fields?.status
                                            ? jsx("span", {
                                                style: { color: "#0369a1", fontWeight: 600 },
                                                children: `状态：${getStatusLabel(rec.fields.status)}`,
                                              })
                                            : null,
                                          ...previewEntries.map(([fk, fv]) =>
                                            jsx(
                                              "span",
                                              {
                                                children: `${getFieldLabel(rec.object_type, fk)}：${String(fv)}`,
                                              },
                                              `pf-${rec.object_id}-${fk}`
                                            )
                                          ),
                                        ],
                                      }),
                                    ],
                                  },
                                  `${rec.object_type}-${rec.object_id}`
                                );
                              }),
                            })
                          : jsx("div", {
                              style: { fontSize: "12px", color: "#64748b" },
                              children: "当前公开目录中暂无可选项目，您可直接在下方描述需求或选择可办业务。",
                            }),
                      ],
                    })
                      : null,
                    // 2) Requestable Actions + Inline Parameter Quick-Fill
                    (disclosure?.requestable_actions || []).length > 0 &&
                    !isTerminal &&
                    (phase !== "PROPOSED" || editingProposal)
                      ? jsxs("div", {
                          style: {
                            border: "1px solid #e2e8f0",
                            borderRadius: "8px",
                            padding: "8px 10px",
                            background: "#ffffff",
                          },
                          children: [
                            jsxs("div", {
                              style: {
                                display: "flex",
                                alignItems: "center",
                                flexWrap: "wrap",
                                gap: "6px",
                                marginBottom: activeReqAction ? "8px" : "0px",
                              },
                              children: [
                                jsx("span", {
                                  style: { fontSize: "12px", fontWeight: 600, color: "#475569" },
                                  children: "可申办业务：",
                                }),
                                ...(disclosure.requestable_actions || []).map((ra) =>
                                  jsx(
                                    "button",
                                    {
                                      type: "button",
                                      className: "oo-pill-choice",
                                      "data-oo-counter-action-pill": ra.action_name,
                                      "data-active": String(selectedAction === ra.action_name),
                                      onClick: () => {
                                        if (errNotice) setErrNotice("");
                                        setSelectedAction(ra.action_name);
                                      },
                                      children: `⚡ ${getActLabel(ra.action_name)}`,
                                    },
                                    `ract-${ra.action_name}`
                                  )
                                ),
                              ],
                            }),
                            activeReqAction
                              ? (() => {
                                  const props = activeReqAction.param_json_schema?.properties || {};
                                  const reqSet = new Set(activeReqAction.required_fields || []);
                                  const actMeta = (snap?.actions || []).find(
                                    (a) => a.name === activeReqAction.action_name
                                  );
                                  const otDef = actMeta?.primary_object_type
                                    ? (snap?.object_types || []).find(
                                        (o) => o.name === actMeta.primary_object_type
                                      )
                                    : null;
                                  const pkName = otDef?.primary_key || "";
                                  const otFieldsByName = Object.fromEntries(
                                    (otDef?.fields || []).map((f) => [f.name, f])
                                  );
                                  const disclosedOts = new Set(
                                    (disclosure?.records || []).map((r) => r.object_type)
                                  );
                                  const initSet = new Set(otDef?.initial_statuses || []);
                                  const isInternalMaskedField = (pn, finfo) =>
                                    Boolean(
                                      finfo?.masked &&
                                        !(finfo.masked_allowed_roles || []).includes(activeExtObj?.name || "") &&
                                        /(成本|利润|毛利|底价|结算|实收|实付|金额|费用|薪资|报酬|内部|审批|审核|批复|cost|profit|margin|salary|settlement|amount|fee|internal|approval)/i.test(
                                          `${pn} ${getFieldLabel(otDef?.name || "", pn)}`
                                        )
                                    );
                                  const downstreamOnlyFields = new Set();
                                  if (actMeta?.action_kind === "create" && otDef) {
                                    for (const sa of snap?.actions || []) {
                                      if (sa.primary_object_type !== otDef.name) continue;
                                      if (sa.name === activeReqAction.action_name) continue;
                                      const isLaterStage =
                                        sa.action_kind === "transition" &&
                                        (sa.from_statuses || []).length > 0 &&
                                        !(sa.from_statuses || []).some((st) => initSet.has(st));
                                      const isInternalOnly = sa.allow_external_origin === false;
                                      if (sa.action_kind !== "create" && (isLaterStage || isInternalOnly || sa.action_kind === "update")) {
                                        for (const wf of sa.write_fields || []) {
                                          downstreamOnlyFields.add(wf);
                                        }
                                        for (const pk of Object.keys(sa.params_schema?.properties || {})) {
                                          if (!pkName || pk !== pkName) downstreamOnlyFields.add(pk);
                                        }
                                      }
                                    }
                                    for (const [fn, finfo] of Object.entries(otFieldsByName)) {
                                      if (isInternalMaskedField(fn, finfo)) {
                                        downstreamOnlyFields.add(fn);
                                      }
                                      if (finfo.link_target && !disclosedOts.has(finfo.link_target)) {
                                        downstreamOnlyFields.add(fn);
                                      }
                                      if (
                                        /(审批|审核|批复|结算|实收|实付|满意度|评价|派工|指派|approval|review|dispatch|rating|feedback)/i.test(
                                          `${fn} ${getFieldLabel(otDef?.name || "", fn)}`
                                        )
                                      ) {
                                        downstreamOnlyFields.add(fn);
                                      }
                                    }
                                  }
                                  const rawEntries = Object.entries(props).filter(([pn, ps]) => {
                                    if (ps && ps.auto_generated) return false;
                                    if (actMeta?.action_kind === "create" && pkName && pn === pkName) {
                                      return false;
                                    }
                                    const finfo = otFieldsByName[pn];
                                    if (actMeta?.action_kind === "create") {
                                      if (isInternalMaskedField(pn, finfo)) {
                                        return false;
                                      }
                                    } else if (
                                      finfo?.masked &&
                                      !(finfo.masked_allowed_roles || []).includes(activeExtObj?.name || "")
                                    ) {
                                      return false;
                                    }
                                    if (finfo?.link_target && !disclosedOts.has(finfo.link_target) && !reqSet.has(pn) && !missingSet.has(pn)) {
                                      return false;
                                    }
                                    return true;
                                  });
                                  if (rawEntries.length === 0) return null;
                                  const nonDownstreamEntries = rawEntries.filter(([pn]) => {
                                    if (reqSet.has(pn) || missingSet.has(pn)) return true;
                                    if (actMeta?.action_kind === "create" && downstreamOnlyFields.has(pn)) {
                                      return false;
                                    }
                                    return true;
                                  });
                                  const intakeEntries =
                                    nonDownstreamEntries.length <= 8
                                      ? nonDownstreamEntries
                                      : nonDownstreamEntries.filter(([pn]) => {
                                          if (reqSet.has(pn) || missingSet.has(pn)) return true;
                                          if (reqSet.size > 0) return false;
                                          return true;
                                        });
                                  const primaryEntries =
                                    intakeEntries.length > 0 ? intakeEntries : rawEntries.slice(0, 6);
                                  const primaryNameSet = new Set(primaryEntries.map(([pn]) => pn));
                                  const extraCount = rawEntries.filter(([pn]) => !primaryNameSet.has(pn)).length;
                                  const shownEntries = showOptionalParams ? rawEntries : primaryEntries;
                                  const extOtRows = otDef?.name
                                    ? snap?.visible_records_by_type?.[otDef.name] || []
                                    : [];
                                  const pkToOt = {};
                                  for (const oDef of snap?.object_types || []) {
                                    if (oDef?.primary_key && !(actMeta?.action_kind === "create" && oDef.name === otDef?.name)) {
                                      pkToOt[oDef.primary_key] = oDef.name;
                                    }
                                  }
                                  return jsxs("div", {
                                    style: { display: "flex", flexDirection: "column", gap: "8px" },
                                    children: [
                                      jsx("div", {
                                        style: {
                                          display: "grid",
                                          gridTemplateColumns: "repeat(auto-fill, minmax(235px, 1fr))",
                                          gap: "8px",
                                        },
                                        children: shownEntries.map(([pn, ps]) => {
                                          const isMiss = missingSet.has(pn);
                                          const isReq = reqSet.has(pn);
                                          const fldLblRaw = getFieldLabel(otDef?.name || "", pn);
                                          const linkTargetOt = ps?.range || otFieldsByName[pn]?.link_target || pkToOt[pn] || "";
                                          const disclosedMatches = linkTargetOt
                                            ? (disclosure?.records || []).filter((r) => r.object_type === linkTargetOt)
                                            : [];
                                          const isNumType = ps?.type === "integer" || ps?.type === "number";
                                          const fldNeedsYuan =
                                            isNumType &&
                                            !/([（(][^）)]*[）)]|(?:元|￥|¥|%|折|率|天|小时|分钟|次|个|台|名|人数|单数))$/.test(
                                              fldLblRaw
                                            ) &&
                                            /(金额|费用|报价|总价|总额|合计|实收|应收|优惠|折扣|定金|押金|工时费|配件费|材料费|维修费|收费|货款|退款|单价|价格|amount|fee|price|cost|discount|paid|total)/i.test(
                                              `${pn} ${fldLblRaw}`
                                            );
                                          const fldLbl = fldNeedsYuan ? `${fldLblRaw}（元）` : fldLblRaw;
                                          const enumOpts = Array.isArray(ps?.enum)
                                            ? ps.enum.map(String)
                                            : [];
                                          const quickChips = [];
                                          if (enumOpts.length === 0 && !isNumType) {
                                            const seen = new Set();
                                            const pushOpt = (rv) => {
                                              const s = String(rv || "").trim();
                                              if (
                                                !s ||
                                                s.length > 8 ||
                                                seen.has(s) ||
                                                /^[A-Z]{2,8}[-_]\d+$/i.test(s) ||
                                                /^\d{4}-\d{2}/.test(s) ||
                                                /^\d{11}$/.test(s) ||
                                                /^(?:无|空|暂无|未填写|未填|未定|待定|待查|待检|待检查|待填写|待填|待补充|待补|待确认|待核实|待录入|待处理|N\/A|none|null|tbd)$/i.test(s)
                                              ) {
                                                return;
                                              }
                                              seen.add(s);
                                              quickChips.push(s);
                                            };
                                            const descStr = String(ps?.description || otFieldsByName[pn]?.description || "");
                                            const em = /([\u4e00-\u9fa5A-Za-z]{2,6}(?:\s*[/、]\s*[\u4e00-\u9fa5A-Za-z]{2,6}){1,5})/.exec(descStr);
                                            if (em) em[1].split(/\s*[/、]\s*/).forEach(pushOpt);
                                            if (/(类别|类型|紧急|程度|级别|方式|渠道|优先级|type|category|level|priority|urgency)/i.test(`${pn} ${fldLblRaw}`)) {
                                              for (const row of extOtRows) {
                                                if (row && typeof row[pn] === "string") pushOpt(row[pn]);
                                              }
                                            }
                                          }
                                          const isLongTextField =
                                            !isNumType &&
                                            enumOpts.length === 0 &&
                                            /(描述|详情|说明|原因|备注|内容|诉求|情况|问题|desc|detail|reason|note|content|issue)/i.test(
                                              `${pn} ${fldLblRaw}`
                                            );
                                          const isWideInputField =
                                            !isNumType &&
                                            enumOpts.length === 0 &&
                                            !isLongTextField &&
                                            /(地址|位置|门店|地点|设备|机型|型号|主题|标题|address|location|device|equipment|model|title)/i.test(
                                              `${pn} ${fldLblRaw}`
                                            );
                                          return jsxs(
                                            "label",
                                            {
                                              style: {
                                                display: "flex",
                                                flexDirection: "column",
                                                gap: "3px",
                                                fontSize: "11.5px",
                                                color: isMiss ? "#b45309" : "#334155",
                                                fontWeight: isMiss || isReq ? 600 : 500,
                                                gridColumn: isLongTextField || isWideInputField ? "1 / -1" : undefined,
                                              },
                                              children: [
                                                jsx("span", {
                                                  children: `${fldLbl}${isReq ? " *" : ""}${
                                                    isMiss ? "（待补充）" : ""
                                                  }`,
                                                }),
                                                enumOpts.length > 0
                                                  ? jsxs("select", {
                                                      className: "oo-select",
                                                      "data-oo-counter-param": pn,
                                                      value: draftParams[pn] ?? "",
                                                      onChange: (e) => {
                                                        if (errNotice) setErrNotice("");
                                                        setDraftParams((prev) => ({
                                                          ...prev,
                                                          [pn]: e.target.value,
                                                        }));
                                                      },
                                                      children: [
                                                        jsx("option", { value: "", children: `请选择${fldLbl}` }),
                                                        ...enumOpts.map((ev) =>
                                                          jsx("option", { value: ev, children: ev }, ev)
                                                        ),
                                                      ],
                                                    })
                                                  : disclosedMatches.length > 0
                                                    ? jsxs("select", {
                                                        className: "oo-select",
                                                        "data-oo-counter-param": pn,
                                                        value: draftParams[pn] ?? "",
                                                        onChange: (e) => {
                                                          if (errNotice) setErrNotice("");
                                                          const val = e.target.value;
                                                          setDraftParams((prev) => ({ ...prev, [pn]: val }));
                                                          const hit = disclosedMatches.find((r) => r.object_id === val);
                                                          if (hit) {
                                                            setSelectedRefs((prev) => [
                                                              ...prev.filter((r) => r[0] !== hit.object_type),
                                                              [hit.object_type, hit.object_id, hit.version],
                                                            ]);
                                                          } else if (linkTargetOt) {
                                                            setSelectedRefs((prev) =>
                                                              prev.filter((r) => r[0] !== linkTargetOt)
                                                            );
                                                          }
                                                        },
                                                        children: [
                                                          jsx("option", { value: "", children: `请选择${fldLblRaw}` }),
                                                          ...disclosedMatches.map((rec) => {
                                                            const fTitle = getRecFriendlyTitle(rec);
                                                            const baseTxt =
                                                              fTitle && fTitle !== rec.object_id
                                                                ? `${fTitle}（${rec.object_id}）`
                                                                : rec.object_id;
                                                            const stLbl = rec.fields?.status ? getStatusLabel(rec.fields.status) : "";
                                                            const isUnavail = /(休假|停诊|停用|暂停|已离职|已排满|维修中|故障|unavailable|inactive)/i.test(
                                                              stLbl || String(rec.fields?.status || "")
                                                            );
                                                            const stTxt = stLbl
                                                              ? ` · ${stLbl}${isUnavail ? "（暂不可约）" : ""}`
                                                              : "";
                                                            return jsx(
                                                              "option",
                                                              {
                                                                value: rec.object_id,
                                                                disabled: isUnavail && String(draftParams[pn] ?? "") !== rec.object_id,
                                                                children: `${baseTxt}${stTxt}`,
                                                              },
                                                              `fk-${pn}-${rec.object_id}`
                                                            );
                                                          }),
                                                        ],
                                                      })
                                                    : isLongTextField
                                                    ? jsx("textarea", {
                                                        rows: 2,
                                                        className: "oo-input",
                                                        "data-oo-counter-param": pn,
                                                        style: {
                                                          padding: "5px 8px",
                                                          fontSize: "12px",
                                                          resize: "vertical",
                                                          borderColor: isMiss ? "#f59e0b" : undefined,
                                                          background: isMiss ? "#fffbeb" : undefined,
                                                        },
                                                        value: draftParams[pn] ?? "",
                                                        placeholder: isReq
                                                          ? `请填写${fldLblRaw}（必填）`
                                                          : `输入${fldLblRaw}`,
                                                        onChange: (e) => {
                                                          if (errNotice) setErrNotice("");
                                                          setDraftParams((prev) => ({
                                                            ...prev,
                                                            [pn]: e.target.value,
                                                          }));
                                                        },
                                                      })
                                                    : jsx("input", {
                                                        type: isNumType ? "number" : "text",
                                                        className: "oo-input",
                                                        "data-oo-counter-param": pn,
                                                        style: {
                                                          padding: "4px 7px",
                                                          fontSize: "12px",
                                                          borderColor: isMiss ? "#f59e0b" : undefined,
                                                          background: isMiss ? "#fffbeb" : undefined,
                                                        },
                                                        value: draftParams[pn] ?? "",
                                                        placeholder: isReq
                                                          ? `请填写${fldLblRaw}（必填）`
                                                          : `输入${fldLblRaw}`,
                                                        onChange: (e) => {
                                                          if (errNotice) setErrNotice("");
                                                          setDraftParams((prev) => ({
                                                            ...prev,
                                                            [pn]: e.target.value,
                                                          }));
                                                        },
                                                      }),
                                                quickChips.length >= 2 && quickChips.length <= 6
                                                  ? jsx("div", {
                                                      style: { display: "flex", flexWrap: "wrap", gap: "3px" },
                                                      children: quickChips.slice(0, 6).map((qc) =>
                                                        jsx(
                                                          "button",
                                                          {
                                                            type: "button",
                                                            className: "oo-btn",
                                                            style: {
                                                              padding: "1px 6px",
                                                              fontSize: "10.5px",
                                                              background:
                                                                String(draftParams[pn] ?? "") === qc
                                                                  ? "#dbeafe"
                                                                  : "#f8fafc",
                                                            },
                                                            onClick: () => {
                                                              if (errNotice) setErrNotice("");
                                                              setDraftParams((prev) => ({
                                                                ...prev,
                                                                [pn]: qc,
                                                              }));
                                                            },
                                                            children: qc,
                                                          },
                                                          `qc-${pn}-${qc}`
                                                        )
                                                      ),
                                                    })
                                                  : null,
                                              ],
                                            },
                                            `cparam-${pn}`
                                          );
                                        }),
                                      }),
                                      extraCount > 0
                                        ? jsx("button", {
                                            type: "button",
                                            className: "oo-btn",
                                            "data-oo-toggle-reception-optional": "true",
                                            style: {
                                              alignSelf: "flex-start",
                                              padding: "2px 8px",
                                              fontSize: "11.5px",
                                              color: "#64748b",
                                            },
                                            onClick: () => setShowOptionalParams((v) => !v),
                                            children: showOptionalParams
                                              ? `▴ 收起 ${extraCount} 项补充字段`
                                              : `▸ 展开其余 ${extraCount} 项可选补充`,
                                          })
                                        : null,
                                    ],
                                  });
                                })()
                              : null,
                          ],
                        })
                      : null,
                    // 3) Drift / Error Banners
                    driftNotice
                      ? jsx("div", {
                          "data-oo-drift-notice": "true",
                          style: {
                            padding: "8px 10px",
                            borderRadius: "7px",
                            background: "#fffbeb",
                            border: "1px solid #f59e0b",
                            color: "#92400e",
                            fontSize: "12px",
                            fontWeight: 600,
                          },
                          children: driftNotice,
                        })
                      : null,
                    errNotice
                      ? jsx("div", {
                          style: {
                            padding: "8px 10px",
                            borderRadius: "7px",
                            background: "#fef2f2",
                            border: "1px solid #fecaca",
                            color: "#991b1b",
                            fontSize: "12px",
                            fontWeight: 600,
                          },
                          children: `🛑 ${errNotice}`,
                        })
                      : null,
                    // 4) Multi-turn Negotiation Stream
                    jsx("div", {
                      ref: turnsBoxRef,
                      "data-oo-negotiation-turns": "true",
                      style: {
                        display: "flex",
                        flexDirection: "column",
                        gap: "6px",
                        maxHeight: inModal ? "620px" : (session?.turns || []).length <= 6 ? "none" : "560px",
                        overflowY: "auto",
                        padding: "10px 4px",
                      },
                      children: (() => {
                        const rawTurns = session?.turns || [];
                        const errRe = /^(?:预演校验未通过|信息尚不完整|部分填写内容格式不符合要求)/;
                        let lastOpenErrIdx = -1;
                        rawTurns.forEach((t, i) => {
                          if (t.phase === "OPEN" && errRe.test(String(t.counter_reply || ""))) {
                            lastOpenErrIdx = i;
                          }
                        });
                        return rawTurns
                          .filter((t, i) => {
                            const rep = String(t.counter_reply || "");
                            if (t.phase === "OPEN" && errRe.test(rep)) {
                              if (phase === "PROPOSED" || phase === "MATERIALIZED") {
                                return false;
                              }
                              if (lastOpenErrIdx >= 0 && i < lastOpenErrIdx) {
                                return false;
                              }
                            }
                            return true;
                          })
                          .map((t) => {
                        const rawUtt = String(t.utterance || "").trim();
                        const isConfirmTurn =
                          t.phase === "MATERIALIZED" && rawUtt.toUpperCase() === "CONFIRM";
                        const dispUtt = isConfirmTurn ? "✅ 已核对并确认提交申请" : rawUtt;
                        const hideDupConfirmReply =
                          phase === "MATERIALIZED" && t.phase === "MATERIALIZED";
                        return jsxs(
                          Fragment,
                          {
                            children: [
                              dispUtt
                                ? jsx("div", {
                                    style: {
                                      alignSelf: "flex-end",
                                      maxWidth: "82%",
                                      padding: "7px 10px",
                                      borderRadius: "10px 10px 2px 10px",
                                      background: isConfirmTurn ? "#059669" : "#eff6ff",
                                      border: isConfirmTurn ? "none" : "1px solid #bfdbfe",
                                      color: isConfirmTurn ? "#ffffff" : "#1e3a8a",
                                      fontSize: "12.5px",
                                      cursor: "default",
                                      userSelect: "text",
                                    },
                                    children: dispUtt,
                                  })
                                : null,
                              t.counter_reply && !hideDupConfirmReply
                                ? jsx("div", {
                                    "data-oo-turn-phase": t.phase,
                                    style: {
                                      alignSelf: "flex-start",
                                      maxWidth: "94%",
                                      padding: "7px 10px",
                                      borderRadius: "10px 10px 10px 2px",
                                      background:
                                        t.phase === "REJECTED"
                                          ? "#fef2f2"
                                          : t.phase === "MATERIALIZED"
                                            ? "#f0fdf4"
                                            : "#f1f5f9",
                                      border:
                                        t.phase === "REJECTED"
                                          ? "1px solid #fecaca"
                                          : t.phase === "MATERIALIZED"
                                            ? "1px solid #86efac"
                                            : "1px solid #e2e8f0",
                                      color:
                                        t.phase === "REJECTED"
                                          ? "#991b1b"
                                          : t.phase === "MATERIALIZED"
                                            ? "#166534"
                                            : "#0f172a",
                                      fontSize: "12.5px",
                                    },
                                    children: renderMarkdownLite(t.counter_reply, `rc-${t.turn_index}`),
                                  })
                                : null,
                            ],
                          },
                          `turn-${t.turn_index}`
                        );
                      });
                      })(),
                    }),
                    // 5) Structured CounterProposal Confirmation Gate (Stage 2)
                    phase === "PROPOSED" && session?.active_proposal
                      ? jsxs("div", {
                          "data-oo-counter-proposal": "true",
                          style: {
                            border: "2px solid #2563eb",
                            borderRadius: "9px",
                            padding: "10px 12px",
                            background: "#eff6ff",
                            display: "flex",
                            flexDirection: "column",
                            gap: "8px",
                          },
                          children: [
                            jsxs("div", {
                              style: {
                                display: "flex",
                                justifyContent: "space-between",
                                alignItems: "center",
                                flexWrap: "wrap",
                                gap: "6px",
                              },
                              children: [
                                jsx("span", {
                                  style: { fontSize: "13px", fontWeight: 700, color: "#1e3a8a" },
                                  children: `📋 请核对您的申请内容 · ${getActLabel(
                                    session.active_proposal.target_action
                                  )}`,
                                }),
                                jsx("span", {
                                  className: "oo-badge oo-badge-ok",
                                  style: { fontSize: "11px" },
                                  children: "✅ 已核验通过，请确认提交",
                                }),
                              ],
                            }),
                            jsx("div", {
                              style: {
                                display: "flex",
                                flexWrap: "wrap",
                                gap: "6px 12px",
                                fontSize: "12.5px",
                                color: "#1e293b",
                              },
                              children: (() => {
                                const pp = session.active_proposal.proposed_params || {};
                                const items = Object.entries(pp).filter(
                                  ([, v]) => v !== null && v !== undefined && String(v).trim() !== ""
                                );
                                if (items.length === 0) {
                                  return [jsx("span", { children: session.active_proposal.summary_text }, "p-sum")];
                                }
                                return items.map(([k, v]) =>
                                  jsxs(
                                    "span",
                                    {
                                      style: {
                                        padding: "2px 8px",
                                        borderRadius: "6px",
                                        background: "#ffffff",
                                        border: "1px solid #bfdbfe",
                                      },
                                      children: [
                                        jsx("span", {
                                          style: { color: "#64748b", fontWeight: 600 },
                                          children: `${getFieldLabel("", k)}：`,
                                        }),
                                        jsx("strong", {
                                          style: { color: "#0f172a" },
                                          children: getFriendlyIdValue(v),
                                        }),
                                      ],
                                    },
                                    `prop-${k}`
                                  )
                                );
                              })(),
                            }),
                            jsxs("div", {
                              style: { display: "flex", gap: "8px", flexWrap: "wrap" },
                              children: [
                                jsx("button", {
                                  type: "button",
                                  className: "oo-btn oo-btn-primary",
                                  "data-oo-confirm-proposal": "true",
                                  disabled: busy,
                                  onClick: confirmProposal,
                                  children: busy
                                    ? "提交中..."
                                    : activeInstanceId === "scratch" ||
                                        snap?.active_instance?.kind === "scratch"
                                      ? "✅ 确认提交演练工单"
                                      : "✅ 确认提交正式工单",
                                }),
                                jsx("button", {
                                  type: "button",
                                  className: "oo-btn",
                                  "data-oo-revise-proposal": "true",
                                  disabled: busy,
                                  onClick: () => {
                                    setEditingProposal(true);
                                    setTimeout(() => {
                                      try {
                                        if (inputRef.current) inputRef.current.focus();
                                      } catch {}
                                    }, 40);
                                  },
                                  children: "✏️ 返回修改",
                                }),
                                jsx("button", {
                                  type: "button",
                                  className: "oo-btn",
                                  "data-oo-cancel-negotiation": "true",
                                  disabled: busy,
                                  onClick: cancelNegotiation,
                                  children: "✕ 取消申请",
                                }),
                              ],
                            }),
                          ],
                        })
                      : null,
                    // 6) Materialized Receipt (Stage 2 complete)
                    phase === "MATERIALIZED"
                      ? jsxs("div", {
                          "data-oo-materialized-receipt": "true",
                          style: {
                            border: "1px solid #86efac",
                            borderRadius: "9px",
                            padding: "10px 12px",
                            background: "#f0fdf4",
                            color: "#166534",
                            display: "flex",
                            flexDirection: "column",
                            gap: "8px",
                          },
                          children: [
                            jsx("div", {
                              style: { fontSize: "13px", fontWeight: 700 },
                              children:
                                activeInstanceId === "scratch" ||
                                snap?.active_instance?.kind === "scratch"
                                  ? `✅ 演练申请已提交并送达「${counterLabel}」待办收件箱（仅在演练账本生效）`
                                  : `✅ 业务申请已确认并送达「${counterLabel}」待办收件箱`,
                            }),
                            lastReceiptSummary
                              ? jsx("div", {
                                  style: {
                                    fontSize: "12px",
                                    color: "#14532d",
                                    background: "#ffffff",
                                    border: "1px solid #bbf7d0",
                                    borderRadius: "6px",
                                    padding: "6px 8px",
                                  },
                                  children: `📋 已提交明细：${lastReceiptSummary}`,
                                })
                              : null,
                            activeInstanceId === "scratch" ||
                            snap?.active_instance?.kind === "scratch"
                              ? jsx("div", {
                                  style: { fontSize: "11.5px", color: "#15803d" },
                                  children: "演练工作台提示：可点击「左右对照查看内部待办」观察内部岗位的实时受理与审批进度。",
                                })
                              : null,
                            jsxs("div", {
                              style: { display: "flex", gap: "8px", flexWrap: "wrap" },
                              children: [
                                jsx("button", {
                                  type: "button",
                                  className: "oo-btn oo-btn-primary",
                                  onClick: () => {
                                    setImmersiveOpen(true);
                                    setSplitMode(true);
                                  },
                                  children: "◫ 左右对照查看内部待办",
                                }),
                                jsx("button", {
                                  type: "button",
                                  className: "oo-btn",
                                  onClick: () => setSessionNonce((n) => n + 1),
                                  children: "🆕 发起新申请",
                                }),
                              ],
                            }),
                          ],
                        })
                      : null,
                    // 7) Terminal restart bar (REJECTED / CANCELLED / EXPIRED)
                    isTerminal && phase !== "MATERIALIZED"
                      ? jsx("div", {
                          style: { display: "flex", justifyContent: "flex-end" },
                          children: jsx("button", {
                            type: "button",
                            className: "oo-btn",
                            onClick: () => setSessionNonce((n) => n + 1),
                            children: "🔄 重新发起申请",
                          }),
                        })
                      : null,
                    // 8) External Chat Input Row
                    !isTerminal && (phase !== "PROPOSED" || editingProposal)
                      ? jsxs("div", {
                          style: {
                            display: "flex",
                            gap: "8px",
                            alignItems: "center",
                            borderTop: "1px solid #e2e8f0",
                            paddingTop: "8px",
                          },
                          children: [
                            jsx("input", {
                              ref: inputRef,
                              type: "text",
                              className: "oo-input",
                              "data-oo-reception-input": "true",
                              style: { flex: 1 },
                              placeholder: `以【${extLabel}】身份向【${counterLabel}】描述需求…（仅发送给受理窗口，不修改系统规则）`,
                              value: utterance,
                              onChange: (e) => setUtterance(e.target.value),
                              onKeyDown: (e) => {
                                if (e.key === "Enter" && !e.shiftKey) {
                                  e.preventDefault();
                                  sendExchange();
                                }
                              },
                            }),
                            jsx("button", {
                              type: "button",
                              className: "oo-btn oo-btn-primary",
                              "data-oo-send-negotiation-turn": "true",
                              disabled: busy,
                              onClick: () => sendExchange(),
                              children: busy ? "处理中..." : "发送申请",
                            }),
                            jsx("button", {
                              type: "button",
                              className: "oo-btn",
                              disabled: busy,
                              onClick: cancelNegotiation,
                              children: "取消",
                            }),
                          ],
                        })
                      : null,
                  ],
                }),
          ],
        });

      return jsxs(Fragment, {
        children: [
          jsx("div", {
            className: "oo-inline-card",
            "data-oo-reception-counter": "true",
            "data-oo-card-layer": "external-counter",
            children: renderCounterBody(false),
          }),
          immersiveOpen
            ? jsx("div", {
                "data-oo-immersive-modal": "true",
                style: {
                  position: "fixed",
                  inset: 0,
                  zIndex: 99999,
                  background: "rgba(15, 23, 42, 0.62)",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  padding: "18px",
                },
                children: jsxs("div", {
                  style: {
                    width: "100%",
                    maxWidth: splitMode ? "1440px" : "920px",
                    height: "90vh",
                    background: "#f8fafc",
                    borderRadius: "14px",
                    boxShadow: "0 24px 60px rgba(15, 23, 42, 0.35)",
                    display: "flex",
                    flexDirection: "column",
                    overflow: "hidden",
                    border: "1px solid #cbd5e1",
                  },
                  children: [
                    jsxs("div", {
                      style: {
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        padding: "10px 16px",
                        background: "#0f172a",
                        color: "#ffffff",
                        gap: "10px",
                      },
                      children: [
                        jsx("span", {
                          style: { fontSize: "14px", fontWeight: 700 },
                          children: `⛶ 沉浸试跑 · 💬 接待柜台（已遮蔽外层建模输入框，防打错框）`,
                        }),
                        jsxs("div", {
                          style: { display: "flex", gap: "8px", alignItems: "center" },
                          children: [
                            jsx("button", {
                              type: "button",
                              className: "oo-btn",
                              "data-oo-toggle-split-mode": "true",
                              style: {
                                background: splitMode ? "#2563eb" : "#1e293b",
                                color: "#ffffff",
                                borderColor: splitMode ? "#60a5fa" : "#475569",
                                fontWeight: 600,
                              },
                              onClick: () => setSplitMode((v) => !v),
                              children: splitMode ? "◫ 左右对照演练（已开启）" : "◫ 开启左右对照演练",
                            }),
                            jsx("button", {
                              type: "button",
                              className: "oo-btn",
                              "data-oo-close-immersive": "true",
                              style: {
                                background: "#334155",
                                color: "#ffffff",
                                borderColor: "#64748b",
                              },
                              onClick: () => setImmersiveOpen(false),
                              children: "✕ 退出全屏",
                            }),
                          ],
                        }),
                      ],
                    }),
                    jsxs("div", {
                      style: {
                        flex: 1,
                        display: "grid",
                        gridTemplateColumns: splitMode ? "minmax(0, 1fr) minmax(0, 1fr)" : "minmax(0, 1fr)",
                        gap: "12px",
                        padding: "12px",
                        overflow: "hidden",
                      },
                      children: [
                        jsx("div", {
                          style: {
                            overflowY: "auto",
                            paddingBottom: "8px",
                            borderRadius: "10px",
                            border: "1px solid #cbd5e1",
                            background: "#ffffff",
                            display: "flex",
                            flexDirection: "column",
                          },
                          children: renderCounterBody(true),
                        }),
                        splitMode
                          ? jsx("div", {
                              "data-oo-split-internal-pane": "true",
                              style: {
                                overflowY: "auto",
                                borderRadius: "10px",
                                background: "#ffffff",
                              },
                              children: jsx(
                                OoInlineObjectViewCard,
                                {
                                  embedded: true,
                                  data: {
                                    base_url: baseUrl,
                                    selected_actor_id: counterInternalActorId || undefined,
                                    initial_section: "inbox",
                                    caption_zh: `内部旁观 · ${counterLabel}待办与台账`,
                                    studio_snapshot: rightRefreshTick === 0 ? snap : undefined,
                                  },
                                },
                                `split-ledger-${counterInternalActorId}-${rightRefreshTick}`
                              ),
                            })
                          : null,
                      ],
                    }),
                  ],
                }),
              })
            : null,
        ],
      });
    }

    function OoLedgerExternalCounter({ snap, baseUrl, externalRole, onSent }) {
      const allowedTargets = useMemo(() => {
        const explicit = externalRole?.allowed_target_roles || [];
        const winSet = new Set(
          (snap?.roles || []).filter((r) => r.accepts_external).map((r) => r.name)
        );
        if (explicit.length > 0) {
          const intersect = explicit.filter((n) => winSet.size === 0 || winSet.has(n));
          return new Set(intersect.length > 0 ? intersect : explicit);
        }
        return winSet;
      }, [externalRole, snap]);
      const internalRoles = useMemo(() => {
        const list = (snap?.roles || []).filter((r) => r.kind !== "external" && r.name !== "admin");
        return [...list].sort(
          (a, b) => (allowedTargets.has(b.name) ? 1 : 0) - (allowedTargets.has(a.name) ? 1 : 0)
        );
      }, [snap, allowedTargets]);
      const [targetRole, setTargetRole] = useState(
        () =>
          internalRoles.find((r) => allowedTargets.has(r.name))?.name ||
          externalRole?.allowed_target_roles?.[0] ||
          snap?.window_roles?.[0]?.name ||
          internalRoles[0]?.name ||
          ""
      );
      const [message, setMessage] = useState("");
      const [busy, setBusy] = useState(false);
      const [receipts, setReceipts] = useState([]);
      const openWindowRoles = useMemo(
        () => internalRoles.filter((r) => allowedTargets.has(r.name)),
        [internalRoles, allowedTargets]
      );
      const selectableRoles = openWindowRoles.length > 0 ? openWindowRoles : internalRoles;

      useEffect(() => {
        const defTgt =
          internalRoles.find((r) => allowedTargets.has(r.name))?.name ||
          externalRole?.allowed_target_roles?.[0] ||
          snap?.window_roles?.[0]?.name ||
          internalRoles[0]?.name ||
          "";
        setTargetRole((cur) =>
          cur && internalRoles.some((r) => r.name === cur) ? cur : defTgt
        );
      }, [externalRole?.name, snap?.window_roles, internalRoles, allowedTargets]);

      useEffect(() => {
        setReceipts([]);
      }, [externalRole?.name]);

      const sendExternal = async () => {
        if (!externalRole || !targetRole || !message.trim()) return;
        setBusy(true);
        try {
          const resp = await fetch(`${baseUrl}/api/builder/studio/roleplay`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              mode: "send_work_item",
              external_role: externalRole.name,
              target_role: targetRole,
              message: message.trim(),
            }),
          });
          const res = await resp.json();
          setReceipts((prev) => [res, ...prev].slice(0, 2));
          if (res.accepted) setMessage("");
          if (typeof onSent === "function") await onSent();
        } catch (err) {
          setReceipts((prev) => [
            { ok: false, accepted: false, mode: "send_work_item", business_hint: String(err) },
            ...prev,
          ]);
        } finally {
          setBusy(false);
        }
      };

      const extLabel = externalRole?.display_label || externalRole?.name || "外部人员";
      const tgtRoleObj = internalRoles.find((r) => r.name === targetRole);
      const tgtLabel = tgtRoleObj?.display_label || tgtRoleObj?.name || "接待岗位";
      const modelTitleHint = snap?.active_model?.title_zh || "当前业务";
      const openWindowLabelStr =
        openWindowRoles.map((r) => r.display_label || r.name).join("、") || "对外接待岗位";

      return jsxs("div", {
        "data-oo-external-ledger-panel": externalRole?.name || "external",
        style: { padding: "14px", display: "flex", flexDirection: "column", gap: "12px" },
        children: [
          jsxs("div", {
            style: {
              padding: "10px 12px",
              borderRadius: "9px",
              background: "#fffbeb",
              border: "1px solid #fde68a",
              color: "#92400e",
              fontSize: "12.5px",
              lineHeight: 1.55,
            },
            children: [
              jsx("strong", {
                children: `🌐 外部身份「${extLabel}」· 内部台账已隔离`,
              }),
              jsx("div", {
                style: { marginTop: "3px" },
                children: `为保护企业内部数据，外部身份无法查阅内部台账或直接操作业务，可通过下方窗口向「${openWindowLabelStr}」提交咨询、进度问询或业务诉求。`,
              }),
            ],
          }),
          jsxs("div", {
            style: {
              display: "flex",
              flexDirection: "column",
              gap: "8px",
              padding: "12px",
              borderRadius: "9px",
              background: "#f8fafc",
              border: "1px solid #e2e8f0",
            },
            children: [
              jsxs("div", {
                style: { display: "flex", alignItems: "center", flexWrap: "wrap", gap: "8px" },
                children: [
                  jsx("span", {
                    style: { fontSize: "12px", fontWeight: 600, color: "#334155" },
                    children: "受理接待窗口：",
                  }),
                  jsx("select", {
                    className: "oo-select",
                    style: { width: "auto", minWidth: "220px" },
                    "data-oo-external-target-select": "true",
                    value: targetRole,
                    onChange: (e) => setTargetRole(e.target.value),
                    children: selectableRoles.map((r) =>
                      jsx(
                        "option",
                        {
                          value: r.name,
                          children: `${r.display_label || r.name}（对外接待窗口）`,
                        },
                        `ext-tgt-${r.name}`
                      )
                    ),
                  }),
                ],
              }),
              jsx("textarea", {
                className: "oo-input",
                rows: 3,
                "data-oo-external-message": "true",
                placeholder: `以「${extLabel}」身份输入关于「${modelTitleHint}」的诉求或反馈，提交后将进入「${tgtLabel}」的待办收件箱...`,
                value: message,
                onChange: (e) => setMessage(e.target.value),
              }),
              jsxs("div", {
                style: { display: "flex", alignItems: "center", gap: "10px", flexWrap: "wrap" },
                children: [
                  jsx("button", {
                    type: "button",
                    className: "oo-btn oo-btn-primary",
                    "data-oo-send-external-btn": "true",
                    title: !message.trim() ? "请先填写诉求内容" : undefined,
                    disabled: busy || !targetRole || !message.trim(),
                    onClick: sendExternal,
                    children: busy ? "发送中..." : "📨 提交诉求",
                  }),
                  !message.trim()
                    ? jsx("span", {
                        style: { fontSize: "12px", color: "#64748b" },
                        children: "请先在上方输入框填写您的诉求内容后即可提交",
                      })
                    : null,
                ],
              }),
            ],
          }),
          receipts.length > 0
            ? jsx("div", {
                style: { display: "flex", flexDirection: "column", gap: "8px" },
                children: receipts.map((r, idx) =>
                  jsx(OoReceiptBanner, { receipt: r, actions: snap?.actions, snap }, `ext-rc-${idx}`)
                ),
              })
            : null,
        ],
      });
    }

    function OoInlineObjectViewCard({ data, embedded = false }) {
      const PAGE_SIZE = 24;
      const baseUrl = data?.studio_snapshot?.base_url || data?.base_url || DEFAULT_OO_BASE;
      const initialFocusOid = String(data?.focus_object_id || "").trim();
      const initialFocusOt = String(data?.focus_object_type || "").trim();

      const [snap, setSnap] = useState(data?.studio_snapshot || null);
      const [actorId, setActorId] = useState(
        data?.selected_actor_id || data?.studio_snapshot?.active_actor?.actor_id || ""
      );
      const [actorChangedByUser, setActorChangedByUser] = useState(false);
      const [selectedExternalRole, setSelectedExternalRole] = useState(
        () => String(data?.external_role || "").trim()
      );
      const ledgerCardIdRef = useRef(`lg-${Math.random().toString(36).slice(2, 10)}`);
      const [isStaleLedger, setIsStaleLedger] = useState(false);
      const [staleLedgerExpanded, setStaleLedgerExpanded] = useState(false);
      useEffect(() => {
        if (embedded) return;
        const myId = ledgerCardIdRef.current;
        window.dispatchEvent(new CustomEvent("oo-close-modals"));
        window.dispatchEvent(new CustomEvent("oo-ledger-mounted", { detail: { id: myId } }));
        window.dispatchEvent(new CustomEvent("oo:studio-state-changed"));
        const onNewLedger = (ev) => {
          if (ev?.detail?.id && ev.detail.id !== myId) {
            setIsStaleLedger(true);
          }
        };
        window.addEventListener("oo-ledger-mounted", onNewLedger);
        return () => window.removeEventListener("oo-ledger-mounted", onNewLedger);
      }, [embedded]);
      const [browseAllMode, setBrowseAllMode] = useState(false);
      const [ledgerSection, setLedgerSection] = useState(
        () => String(data?.initial_section || "objects")
      );
      const hasInitialSingleTarget = Boolean(data?.focus_object_id);
      const isSingleFocus = hasInitialSingleTarget && !browseAllMode;

      const [focusSingleOt, setFocusSingleOt] = useState(initialFocusOt);
      const [focusSingleOid, setFocusSingleOid] = useState(initialFocusOid);

      const [selectedOt, setSelectedOt] = useState(initialFocusOt);
      const [selectedOid, setSelectedOid] = useState(initialFocusOid);
      const pendingCreatedOidRef = useRef("");
      const [searchText, setSearchText] = useState(() => String(data?.query || ""));
      const [debouncedSearch, setDebouncedSearch] = useState(() => String(data?.query || ""));
      const [activeFilters, setActiveFilters] = useState(() =>
        Array.isArray(data?.filters) ? data.filters : []
      );
      const [pageOffset, setPageOffset] = useState(0);
      const [refreshSeq, setRefreshSeq] = useState(0);
      const [launchedAction, setLaunchedAction] = useState(null);
      const [showEmptyFields, setShowEmptyFields] = useState(false);
      const [expandDossierWhileEditing, setExpandDossierWhileEditing] = useState(false);
      const [handoffNotice, setHandoffNotice] = useState(null);

      useEffect(() => {
        setShowEmptyFields(false);
        setExpandDossierWhileEditing(false);
      }, [selectedOt, selectedOid, focusSingleOt, focusSingleOid]);

      useEffect(() => {
        setExpandDossierWhileEditing(false);
      }, [launchedAction?.actionName, launchedAction?.objectId]);

      const [singleQueryState, setSingleQueryState] = useState({
        key: "",
        item: null,
        totalVisible: null,
        done: false,
      });

      const [catalogState, setCatalogState] = useState({
        key: "",
        objectType: initialFocusOt,
        items:
          !hasInitialSingleTarget && Array.isArray(data?.read_only_items)
            ? data.read_only_items
            : [],
        totalVisible: typeof data?.total_visible === "number" ? data.total_visible : null,
        matchedCount: typeof data?.matched_count === "number" ? data.matched_count : null,
        offset: 0,
        hasMore: false,
        errorMsg: "",
        loaded: false,
      });

      const [showOnboardForm, setShowOnboardForm] = useState(false);
      const [onboardKind, setOnboardKind] = useState("agent");
      const [onboardRole, setOnboardRole] = useState("");
      const [onboardName, setOnboardName] = useState("");
      const [onboardTags, setOnboardTags] = useState("");
      const [onboardAdapter, setOnboardAdapter] = useState("");
      const [onboardAutonomy, setOnboardAutonomy] = useState("AUTO");
      const [onboardAutoInbox, setOnboardAutoInbox] = useState(true);
      const [onboardCaps, setOnboardCaps] = useState([]);
      const [staffBusy, setStaffBusy] = useState(false);
      const [staffNotice, setStaffNotice] = useState("");
      const [chatActorId, setChatActorId] = useState("");
      const [chatHistory, setChatHistory] = useState([]);
      const [chatInput, setChatInput] = useState("");
      const [chatBusy, setChatBusy] = useState(false);
      const actorChatBoxRef = useRef(null);
      const [inboxBusyId, setInboxBusyId] = useState("");
      const [inboxNotice, setInboxNotice] = useState(null);
      const [rejectingInboxId, setRejectingInboxId] = useState("");
      const [rejectReasonInput, setRejectReasonInput] = useState("");

      useEffect(() => {
        if (actorChatBoxRef.current) {
          actorChatBoxRef.current.scrollTop = actorChatBoxRef.current.scrollHeight;
        }
      }, [chatHistory.length, chatActorId]);

      const mountedActors = useMemo(
        () => (Array.isArray(snap?.mounted_actors) ? snap.mounted_actors : []),
        [snap]
      );
      const regAdapters = useMemo(
        () => (Array.isArray(snap?.registered_adapter_kinds) ? snap.registered_adapter_kinds : []),
        [snap]
      );
      const staffInternalRoles = useMemo(
        () => (snap?.roles || []).filter((r) => r.kind !== "external" && r.name !== "admin"),
        [snap]
      );

      useEffect(() => {
        if (staffInternalRoles.length === 0) return;
        if (!onboardRole || !staffInternalRoles.some((r) => r.name === onboardRole)) {
          setOnboardRole(staffInternalRoles[0].name);
        }
      }, [staffInternalRoles, onboardRole]);

      useEffect(() => {
        if (regAdapters.length > 0 && (!onboardAdapter || !regAdapters.includes(onboardAdapter))) {
          setOnboardAdapter(regAdapters[0]);
        }
      }, [regAdapters, onboardAdapter]);

      useEffect(() => {
        const rObj = staffInternalRoles.find((r) => r.name === onboardRole);
        if (rObj) {
          setOnboardCaps((rObj.workbench_capabilities || []).map((c) => c.capability_id));
        }
      }, [onboardRole, staffInternalRoles]);

      const loadChatHistory = useCallback(
        async (aid) => {
          if (!baseUrl || !aid) return;
          try {
            const resp = await fetch(`${baseUrl}/api/builder/studio/actors`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ op: "history", actor_id: aid }),
            });
            const body = await resp.json();
            if (resp.ok && Array.isArray(body?.history)) {
              setChatHistory(body.history);
            }
          } catch {}
        },
        [baseUrl]
      );

      const refreshObjectView = useCallback(
        async (overrideAid) => {
          const aid = overrideAid !== undefined ? overrideAid : actorId;
          setRefreshSeq((n) => n + 1);
          try {
            const q = aid ? `?actor_id=${encodeURIComponent(aid)}` : "";
            const resp = await fetch(`${baseUrl}/api/builder/studio/state${q}`, { cache: "no-store" });
            if (resp.ok) {
              const next = await resp.json();
              if (next && next.ok) {
                setSnap(next);
                if (!aid && next.active_actor?.actor_id) {
                  setActorId(next.active_actor.actor_id);
                }
              }
            }
          } catch {}
        },
        [baseUrl, actorId]
      );

      const parentInstId = data?.studio_snapshot?.active_instance?.instance_id || "";
      const lastParentInstRef = useRef(parentInstId);

      useEffect(() => {
        refreshObjectView(actorId);
      }, [refreshObjectView, actorId]);

      useEffect(() => {
        const onStudioStateChanged = () => {
          refreshObjectView(actorId);
        };
        window.addEventListener("oo:studio-state-changed", onStudioStateChanged);
        return () => window.removeEventListener("oo:studio-state-changed", onStudioStateChanged);
      }, [refreshObjectView, actorId]);

      useEffect(() => {
        if (!parentInstId || parentInstId === lastParentInstRef.current) return;
        lastParentInstRef.current = parentInstId;
        if (data?.studio_snapshot) {
          setSnap(data.studio_snapshot);
        }
        refreshObjectView(actorId);
      }, [parentInstId, data?.studio_snapshot, refreshObjectView, actorId]);

      useEffect(() => {
        if (searchText === debouncedSearch) return;
        const timer = setTimeout(() => {
          setDebouncedSearch(searchText);
        }, 150);
        return () => clearTimeout(timer);
      }, [searchText, debouncedSearch]);

      const domainOts = useMemo(() => {
        const list = (snap?.object_types || []).filter((o) => o.name !== "WorkItem");
        const acts = snap?.actions || [];
        const scoreOt = (o) => {
          const stCnt = Object.keys(o.transitions || {}).length;
          const actCnt = acts.filter(
            (a) => a.action_kind !== "work_item" && a.primary_object_type === o.name
          ).length;
          return stCnt * 10 + actCnt;
        };
        return [...list].sort((a, b) => scoreOt(b) - scoreOt(a));
      }, [snap]);

      useEffect(() => {
        if (domainOts.length === 0) return;
        if (!selectedOt || !domainOts.some((o) => o.name === selectedOt)) {
          const initOt =
            initialFocusOt && domainOts.some((o) => o.name === initialFocusOt)
              ? initialFocusOt
              : domainOts[0].name;
          setSelectedOt(initOt);
        }
        if (hasInitialSingleTarget && (!focusSingleOt || !domainOts.some((o) => o.name === focusSingleOt))) {
          const initSingleOt =
            initialFocusOt && domainOts.some((o) => o.name === initialFocusOt)
              ? initialFocusOt
              : domainOts[0].name;
          setFocusSingleOt(initSingleOt);
        }
      }, [domainOts, selectedOt, focusSingleOt, initialFocusOt, hasInitialSingleTarget]);

      const activeOt = useMemo(() => {
        if (isSingleFocus) {
          const wanted = focusSingleOt || initialFocusOt;
          return (wanted && domainOts.find((o) => o.name === wanted)) || domainOts[0] || null;
        }
        return domainOts.find((o) => o.name === selectedOt) || domainOts[0] || null;
      }, [isSingleFocus, focusSingleOt, initialFocusOt, domainOts, selectedOt]);

      const visibleDemoActors = useMemo(() => {
        const all = snap?.demo_actors || [];
        const extSet = new Set((snap?.external_roles || []).map((er) => er.name));
        const adminHasDomainActions = (snap?.actions || []).some(
          (a) =>
            a.action_kind !== "work_item" &&
            (a.allowed_roles || []).includes("admin")
        );
        const nonAdminInternal = all.filter(
          (a) => a.actor_id !== "act-admin" && a.role !== "admin" && !extSet.has(a.role)
        );
        if (nonAdminInternal.length > 0 && !adminHasDomainActions) {
          return nonAdminInternal;
        }
        const internalOnly = all.filter((a) => !extSet.has(a.role));
        return internalOnly.length > 0 ? internalOnly : all;
      }, [snap]);

      const mountedIdSet = useMemo(
        () => new Set(mountedActors.map((m) => m.actor_id)),
        [mountedActors]
      );

      const humanStaffActors = useMemo(
        () =>
          visibleDemoActors.filter(
            (a) => !mountedIdSet.has(a.actor_id) && a.actor_kind !== "agent"
          ),
        [visibleDemoActors, mountedIdSet]
      );

      const currentActor = useMemo(
        () =>
          visibleDemoActors.find((a) => a.actor_id === actorId) ||
          (snap?.demo_actors || []).find((a) => a.actor_id === actorId) ||
          visibleDemoActors[0] ||
          snap?.demo_actors?.[0] ||
          null,
        [visibleDemoActors, snap, actorId]
      );

      useEffect(() => {
        setChatHistory([]);
      }, [currentActor?.actor_id, chatActorId]);

      const handleResolveInboxItem = useCallback(
        async (wi, decision, noteText) => {
          if (!baseUrl || !wi?.item_id || inboxBusyId) return;
          setInboxBusyId(wi.item_id);
          setInboxNotice(null);
          try {
            const resp = await fetch(`${baseUrl}/api/builder/studio/inbox/resolve`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                item_id: wi.item_id,
                decision,
                note: noteText || "",
                actor_id: currentActor?.actor_id || actorId || "",
                instance_id: snap?.active_instance?.instance_id || "",
              }),
            });
            const body = await resp.json();
            if (!resp.ok || !body?.ok) {
              setInboxNotice({
                ok: false,
                text: `🛑 ${body?.business_hint || body?.error || body?.message || "办理失败"}`,
              });
              return;
            }
            const firstHit = (body.created || [])[0] || (body.updated || [])[0] || null;
            setInboxNotice({
              ok: true,
              text: `✅ ${body.message || "办理成功"}`,
              created: firstHit,
            });
            setRejectingInboxId("");
            setRejectReasonInput("");
            await refreshObjectView(currentActor?.actor_id || actorId);
            try {
              window.dispatchEvent(
                new CustomEvent("oo:studio-state-changed", {
                  detail: { source: "inbox_resolve", item_id: wi.item_id },
                })
              );
            } catch {}
          } catch (err) {
            setInboxNotice({
              ok: false,
              text: `🛑 办理请求异常：${err?.message || String(err)}`,
            });
          } finally {
            setInboxBusyId("");
          }
        },
        [baseUrl, inboxBusyId, currentActor?.actor_id, actorId, snap?.active_instance?.instance_id, refreshObjectView]
      );

      const effActorId = currentActor?.actor_id || actorId || "";
      const targetOt =
        activeOt?.name || (isSingleFocus ? focusSingleOt || initialFocusOt : selectedOt) || "";
      const effectiveSingleOid = focusSingleOid || initialFocusOid;
      const singleQueryKey = `${effActorId}::${targetOt}::${effectiveSingleOid}::${refreshSeq}`;

      // Mode A: Direct single-record query (handles records beyond [:40] and strict RLS check)
      useEffect(() => {
        if (!isSingleFocus || !targetOt || !effectiveSingleOid) return;
        let cancelled = false;
        const qs =
          `object_type=${encodeURIComponent(targetOt)}` +
          `&object_id=${encodeURIComponent(effectiveSingleOid)}` +
          `&actor_id=${encodeURIComponent(effActorId)}`;
        fetch(`${baseUrl}/api/builder/studio/query?${qs}`, { cache: "no-store" })
          .then(async (resp) => {
            if (!resp.ok) return { ok: false, items: [] };
            return resp.json();
          })
          .then((res) => {
            if (cancelled) return;
            const row = Array.isArray(res?.items) && res.items.length > 0 ? res.items[0] : null;
            const tv = typeof res?.total_visible === "number" ? res.total_visible : null;
            setSingleQueryState({
              key: singleQueryKey,
              item: row,
              totalVisible: tv,
              done: true,
            });
          })
          .catch(() => {
            if (!cancelled) {
              setSingleQueryState({
                key: singleQueryKey,
                item: null,
                totalVisible: null,
                done: true,
              });
            }
          });
        return () => {
          cancelled = true;
        };
      }, [isSingleFocus, baseUrl, targetOt, effectiveSingleOid, effActorId, singleQueryKey]);

      // Mode B: Server-side search, filtering, and pagination
      const filtersJson = useMemo(() => JSON.stringify(activeFilters || []), [activeFilters]);
      useEffect(() => {
        if (isSingleFocus || !activeOt?.name) return;
        const controller = new AbortController();
        const otName = activeOt.name;
        const reqKey = `${effActorId}::${otName}::${debouncedSearch}::${filtersJson}::${pageOffset}::${refreshSeq}`;
        fetch(`${baseUrl}/api/builder/studio/query`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            object_type: otName,
            actor_id: effActorId || undefined,
            query: debouncedSearch,
            filters: activeFilters,
            limit: PAGE_SIZE,
            offset: pageOffset,
          }),
          signal: controller.signal,
        })
          .then(async (resp) => {
            const payload = await resp.json().catch(() => null);
            if (!resp.ok || !payload || payload.ok === false) {
              return {
                ok: false,
                errorMsg:
                  payload?.business_hint || payload?.detail || payload?.error_code || "检索请求未通过",
              };
            }
            return payload;
          })
          .then((res) => {
            if (controller.signal.aborted) return;
            if (!res.ok) {
              setCatalogState((prev) => ({
                ...prev,
                key: reqKey,
                objectType: otName,
                items: [],
                matchedCount: 0,
                offset: pageOffset,
                hasMore: false,
                errorMsg: res.errorMsg || "检索请求未通过",
                loaded: true,
              }));
              return;
            }
            setCatalogState({
              key: reqKey,
              objectType: otName,
              items: Array.isArray(res.items) ? res.items : [],
              totalVisible: typeof res.total_visible === "number" ? res.total_visible : 0,
              matchedCount: typeof res.matched_count === "number" ? res.matched_count : 0,
              offset: typeof res.offset === "number" ? res.offset : pageOffset,
              hasMore: Boolean(res.has_more),
              errorMsg: "",
              loaded: true,
            });
          })
          .catch((err) => {
            if (err?.name === "AbortError" || controller.signal.aborted) return;
          });
        return () => controller.abort();
      }, [
        isSingleFocus,
        baseUrl,
        activeOt?.name,
        effActorId,
        debouncedSearch,
        filtersJson,
        activeFilters,
        pageOffset,
        refreshSeq,
      ]);

      const visibleRows = useMemo(
        () => (activeOt ? snap?.visible_records_by_type?.[activeOt.name] || [] : []),
        [snap, activeOt]
      );

      const isCatalogCurrentOt = catalogState.loaded && catalogState.objectType === activeOt?.name;
      const catalogItems = useMemo(() => {
        if (isCatalogCurrentOt) return catalogState.items;
        if (
          !actorChangedByUser &&
          !hasInitialSingleTarget &&
          Array.isArray(data?.read_only_items) &&
          (!initialFocusOt || activeOt?.name === initialFocusOt)
        ) {
          return data.read_only_items;
        }
        return visibleRows.slice(0, PAGE_SIZE);
      }, [
        isCatalogCurrentOt,
        catalogState.items,
        actorChangedByUser,
        hasInitialSingleTarget,
        data?.read_only_items,
        initialFocusOt,
        activeOt?.name,
        visibleRows,
      ]);

      // Auto-select first row ONLY in catalog mode (NEVER in single-focus mode or while awaiting a newly created row!)
      useEffect(() => {
        if (isSingleFocus || !activeOt) return;
        const pk = activeOt.primary_key;
        const pendingId = pendingCreatedOidRef.current;
        if (pendingId) {
          const foundInCatalog = catalogItems.some((r) => String(r[pk]) === pendingId);
          const foundInVisible = visibleRows.some((r) => String(r[pk]) === pendingId);
          if (foundInCatalog || foundInVisible) {
            setSelectedOid(pendingId);
            pendingCreatedOidRef.current = "";
            return;
          }
          // Still awaiting refresh containing newly created record: do NOT overwrite selectedOid with old row 0
          return;
        }
        if (catalogItems.length === 0) return;
        if (
          !selectedOid ||
          (!catalogItems.some((r) => String(r[pk]) === String(selectedOid)) &&
            !visibleRows.some((r) => String(r[pk]) === String(selectedOid)))
        ) {
          setSelectedOid(String(catalogItems[0][pk] ?? ""));
        }
      }, [isSingleFocus, activeOt, catalogItems, visibleRows, selectedOid]);

      const fmtSt = useCallback(
        (st) => (snap?.status_labels && snap.status_labels[st]) || String(st ?? ""),
        [snap]
      );

      if (!snap) {
        return jsx("div", {
          className: embedded ? "" : "oo-inline-card",
          style: { padding: "14px", color: "#64748b" },
          children: "正在加载业务台账...",
        });
      }

      const pkName = activeOt?.primary_key || "id";

      // Resolve selectedRow & isolation status per mode
      const singleDoneForCurrent = singleQueryState.key === singleQueryKey && singleQueryState.done;
      const canUseSingleFallback =
        !singleDoneForCurrent &&
        !actorChangedByUser &&
        effectiveSingleOid === initialFocusOid &&
        (!initialFocusOt || targetOt === initialFocusOt) &&
        Array.isArray(data?.read_only_items);
      const singleFallbackRow = canUseSingleFallback
        ? data.read_only_items.find((r) => String(r[pkName] ?? "") === String(effectiveSingleOid)) ||
          data.read_only_items[0] ||
          null
        : null;
      const singleRow = singleDoneForCurrent ? singleQueryState.item : singleFallbackRow;
      const singleIsolated =
        isSingleFocus &&
        ((singleDoneForCurrent && !singleQueryState.item) ||
          (canUseSingleFallback && data.read_only_items.length === 0));

      const effectiveOid = isSingleFocus ? effectiveSingleOid : selectedOid;
      const selectedRow = isSingleFocus
        ? singleRow
        : activeOt && effectiveOid
          ? catalogItems.find((r) => String(r[pkName]) === String(effectiveOid)) ||
            visibleRows.find((r) => String(r[pkName]) === String(effectiveOid)) ||
            null
          : null;

      const totalVisibleCount = isSingleFocus
        ? (singleDoneForCurrent && typeof singleQueryState.totalVisible === "number"
            ? singleQueryState.totalVisible
            : undefined) ??
          snap?.visible_counts_by_type?.[targetOt] ??
          (!actorChangedByUser && typeof data?.total_visible === "number"
            ? data.total_visible
            : undefined) ??
          visibleRows.length
        : isCatalogCurrentOt && typeof catalogState.totalVisible === "number"
          ? catalogState.totalVisible
          : snap?.visible_counts_by_type?.[activeOt?.name] ?? visibleRows.length;

      const matchedCount =
        isCatalogCurrentOt && typeof catalogState.matchedCount === "number"
          ? catalogState.matchedCount
          : !actorChangedByUser &&
              !hasInitialSingleTarget &&
              typeof data?.matched_count === "number" &&
              (!initialFocusOt || activeOt?.name === initialFocusOt)
            ? data.matched_count
            : totalVisibleCount;

      const effectiveOffset = isCatalogCurrentOt ? catalogState.offset : pageOffset;
      const hasMore = isCatalogCurrentOt
        ? catalogState.hasMore
        : effectiveOffset + catalogItems.length < matchedCount;

      const resolvedInitialSingleOt =
        (initialFocusOt && domainOts.some((o) => o.name === initialFocusOt)
          ? initialFocusOt
          : domainOts[0]?.name) || initialFocusOt;
      const navigatedAwayFromInitialSingle =
        isSingleFocus &&
        (effectiveSingleOid !== initialFocusOid ||
          (Boolean(resolvedInitialSingleOt) && Boolean(targetOt) && targetOt !== resolvedInitialSingleOt));

      const curStField = activeOt?.status_field || "status";
      const curSt = selectedRow && activeOt?.status_field ? selectedRow[curStField] : null;

      // Incoming links from downstream domain objects referencing effectiveOid
      const incomingRefs = [];
      if (activeOt && selectedRow && effectiveOid) {
        for (const lnk of snap.links || []) {
          if (lnk.target === activeOt.name && lnk.source !== "WorkItem") {
            const srcOt = domainOts.find((o) => o.name === lnk.source);
            const srcRows = snap.visible_records_by_type?.[lnk.source] || [];
            if (srcOt) {
              for (const sr of srcRows) {
                const refVal = sr[lnk.field];
                const matched = Array.isArray(refVal)
                  ? refVal.map(String).includes(String(effectiveOid))
                  : String(refVal ?? "") === String(effectiveOid);
                if (matched) {
                  incomingRefs.push({
                    otName: srcOt.name,
                    otLabel: srcOt.display_label,
                    pkVal: String(sr[srcOt.primary_key] ?? ""),
                  });
                }
              }
            }
          }
        }
      }

      // Governed actions for this object type and current actor
      const otActionsForActor = activeOt
        ? (snap.actions || []).filter((a) => {
            if (a.action_kind === "work_item" || a.primary_object_type !== activeOt.name) return false;
            if (!currentActor) return true;
            if (!a.allowed_roles || a.allowed_roles.length === 0) return true;
            return a.allowed_roles.includes(currentActor.role);
          })
        : [];
      const createActions = otActionsForActor.filter((a) => a.action_kind === "create");
      const mutateCandidates = otActionsForActor.filter((a) => a.action_kind !== "create");
      const validMutateActions = selectedRow
        ? mutateCandidates.filter((a) => {
            if (a.action_kind === "transition") {
              return !a.from_statuses?.length || a.from_statuses.includes(curSt);
            }
            if (a.action_kind === "update") {
              return !a.allowed_statuses?.length || a.allowed_statuses.includes(curSt);
            }
            return true;
          })
        : [];
      const anyOtMutateActions = (snap?.actions || []).some(
        (a) =>
          a.primary_object_type === activeOt?.name &&
          a.action_kind !== "work_item" &&
          a.action_kind !== "create"
      );
      const isStatusLocked =
        Boolean(selectedRow) && (mutateCandidates.length > 0 || anyOtMutateActions) && validMutateActions.length === 0;

      const opLabels = {
        eq: "=",
        ne: "≠",
        lt: "<",
        le: "≤",
        gt: ">",
        ge: "≥",
        contains: "包含",
        in: "属于",
      };

      const renderDossierPanel = () => {
        if (!activeOt || !selectedRow) return null;
        const allFields = (activeOt.fields || []).filter((f) => !(f.is_status_field && curSt));
        const isUnenteredZeroAmount = (f, v) =>
          (f.type === "number" || f.type === "float" || f.type === "integer" || f.type === "int") &&
          Number(v) === 0 &&
          /(金额|费用|报价|总价|总额|合计|实收|应收|优惠|折扣|定金|押金|工时费|配件费|材料费|货款|退款|amount|fee|price|cost|discount|paid|total)/i.test(
            `${f.name} ${f.display_label || ""}`
          );
        const isEmptyField = (f) => {
          if (f.is_primary_key || f.is_status_field || f.masked) return false;
          const v = selectedRow[f.name];
          if (v === null || v === undefined || v === "" || (Array.isArray(v) && v.length === 0)) {
            return true;
          }
          return isUnenteredZeroAmount(f, v);
        };
        const filledFields = allFields.filter((f) => !isEmptyField(f));
        const emptyFields = allFields.filter(isEmptyField);
        const fieldsToRender =
          showEmptyFields || filledFields.length === 0 ? allFields : filledFields;
        const renderFieldTile = (f) => {
          const val = selectedRow[f.name];
          const maskedForActor =
            f.masked &&
            currentActor &&
            currentActor.role !== "admin" &&
            !(f.masked_allowed_roles || []).includes(currentActor.role);
          const linkRefs =
            f.link_target && val
              ? Array.isArray(val)
                ? val.map(String).filter(Boolean)
                : [String(val)].filter(Boolean)
              : [];
          return jsxs(
            "div",
            {
              "data-oo-readonly-field": f.name,
              style: {
                padding: "7px 10px",
                borderRadius: "7px",
                background: "#ffffff",
                border: "1px solid #e2e8f0",
              },
              children: [
                jsx("div", {
                  style: { fontSize: "11px", color: "#64748b", marginBottom: "2px" },
                  children: `${
                    f.is_primary_key && (!f.display_label || f.display_label === f.name)
                      ? `${activeOt.display_label}编号`
                      : f.display_label || f.name
                  }${maskedForActor ? " 🔒" : ""}`,
                }),
                jsx("div", {
                  style: { fontSize: "13px", fontWeight: 600, color: "#0f172a" },
                  children: maskedForActor
                    ? jsx("span", {
                        className: "oo-badge oo-badge-warn",
                        children: formatMaskedBadgeText(val),
                      })
                    : f.is_status_field
                      ? jsx("span", {
                          className: statusBadgeClass(activeOt, val, fmtSt(val)),
                          children: fmtSt(val),
                        })
                      : linkRefs.length > 0
                        ? jsx("div", {
                            style: { display: "flex", flexWrap: "wrap", gap: "4px" },
                            children: linkRefs.map((refId) =>
                              jsx(
                                "button",
                                {
                                  type: "button",
                                  className: "oo-btn",
                                  style: {
                                    padding: "3px 8px",
                                    fontSize: "11.5px",
                                    maxWidth: "100%",
                                    whiteSpace: "normal",
                                    textAlign: "left",
                                    lineHeight: 1.35,
                                    wordBreak: "break-word",
                                  },
                                  title: resolveLinkedRecordLabel(
                                    snap,
                                    f.link_target,
                                    refId,
                                    currentActor,
                                    true
                                  ),
                                  onClick: () => {
                                    if (isSingleFocus) {
                                      setFocusSingleOt(f.link_target);
                                      setFocusSingleOid(refId);
                                    } else {
                                      setSelectedOt(f.link_target);
                                      setSelectedOid(refId);
                                      setActiveFilters([]);
                                      setPageOffset(0);
                                    }
                                    setLaunchedAction(null);
                                  },
                                  children: `🔗 ${resolveLinkedRecordLabel(
                                    snap,
                                    f.link_target,
                                    refId,
                                    currentActor
                                  )}`,
                                },
                                refId
                              )
                            ),
                          })
                        : val === null || val === undefined || val === "" || isUnenteredZeroAmount(f, val)
                          ? jsx("span", { style: { color: "#94a3b8", fontWeight: 400 }, children: "未填写" })
                          : typeof val === "boolean"
                            ? val
                              ? "是"
                              : "否"
                            : String(val),
                }),
              ],
            },
            f.name
          );
        };
        const isCompactDossier =
          Boolean(launchedAction) &&
          !launchedAction.committed &&
          !expandDossierWhileEditing;
        return jsxs("div", {
          "data-oo-objectview-dossier": "true",
          style: {
            padding: isCompactDossier ? "8px 12px" : "12px",
            borderRadius: "10px",
            border: "1px solid #cbd5e1",
            background: "#f8fafc",
          },
          children: [
            jsxs("div", {
              style: {
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                flexWrap: "wrap",
                gap: "8px",
                marginBottom: isCompactDossier ? "0px" : "10px",
              },
              children: [
                jsxs("div", {
                  style: { display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" },
                  children: [
                    jsx("span", {
                      style: { fontSize: "13px", fontWeight: 700, color: "#0f172a" },
                      children: `📄 ${activeOt.display_label}只读详情 · ${effectiveOid}`,
                    }),
                    curSt
                      ? jsx("span", {
                          className: statusBadgeClass(activeOt, curSt, fmtSt(curSt)),
                          children: `当前状态：${fmtSt(curSt)}`,
                        })
                      : null,
                  ],
                }),
                Boolean(launchedAction) && !launchedAction.committed
                  ? jsx("button", {
                      type: "button",
                      className: "oo-btn",
                      "data-oo-toggle-compact-dossier": "true",
                      style: { padding: "2px 8px", fontSize: "11.5px" },
                      onClick: () => setExpandDossierWhileEditing((v) => !v),
                      children: expandDossierWhileEditing ? "▴ 收起档案详情" : "▾ 展开完整详情",
                    })
                  : jsx("span", {
                      style: { fontSize: "11.5px", color: "#64748b" },
                      children: "如需变更，请通过下方业务动作办理",
                    }),
              ],
            }),
            !isCompactDossier
              ? jsxs(Fragment, {
                  children: [
                    jsx("div", {
                      style: {
                        display: "grid",
                        gridTemplateColumns: "repeat(auto-fill, minmax(175px, 1fr))",
                        gap: "8px",
                        marginBottom: emptyFields.length > 0 ? "6px" : "10px",
                      },
                      children: fieldsToRender.map(renderFieldTile),
                    }),
                    emptyFields.length > 0
                      ? jsx("div", {
                          style: { marginBottom: "10px" },
                          children: jsx("button", {
                            type: "button",
                            className: "oo-btn",
                            style: {
                              padding: "3px 9px",
                              fontSize: "11.5px",
                              color: "#64748b",
                              background: "#ffffff",
                            },
                            onClick: () => setShowEmptyFields((v) => !v),
                            children: showEmptyFields
                              ? `▾ 收起 ${emptyFields.length} 项暂未填写的信息`
                              : `▸ 展开其余 ${emptyFields.length} 项暂未填写的信息（${emptyFields
                                  .slice(0, 3)
                                  .map((ef) => ef.display_label || ef.name)
                                  .join("、")}${emptyFields.length > 3 ? " 等" : ""}）`,
                          }),
                        })
                      : null,
                  ],
                })
              : null,
            incomingRefs.length > 0
              ? jsxs("div", {
                  style: {
                    display: "flex",
                    alignItems: "center",
                    flexWrap: "wrap",
                    gap: "6px",
                    marginBottom: "10px",
                    fontSize: "12px",
                    color: "#475569",
                  },
                  children: [
                    jsx("span", { style: { fontWeight: 600 }, children: "🔗 相关记录：" }),
                    ...incomingRefs.slice(0, 8).map((ir) =>
                      jsx(
                        "button",
                        {
                          type: "button",
                          className: "oo-btn",
                          style: { padding: "2px 8px", fontSize: "11.5px" },
                          onClick: () => {
                            if (isSingleFocus) {
                              setFocusSingleOt(ir.otName);
                              setFocusSingleOid(ir.pkVal);
                            } else {
                              setSelectedOt(ir.otName);
                              setSelectedOid(ir.pkVal);
                              setActiveFilters([]);
                              setPageOffset(0);
                            }
                            setLaunchedAction(null);
                          },
                          children: `${ir.otLabel} · ${resolveLinkedRecordLabel(
                            snap,
                            ir.otName,
                            ir.pkVal,
                            currentActor
                          )}`,
                        },
                        `${ir.otName}:${ir.pkVal}`
                      )
                    ),
                  ],
                })
              : null,
            // 3) Governed Action Launcher Bar
            !isCompactDossier && validMutateActions.some((a) => a.linked_effects?.length > 0)
              ? jsx("div", {
                  "data-oo-linked-effects": "true",
                  style: {
                    marginBottom: "8px",
                    padding: "5px 9px",
                    borderRadius: "7px",
                    background: "#eff6ff",
                    border: "1px solid #dbeafe",
                    fontSize: "11.5px",
                    color: "#1e40af",
                    fontWeight: 600,
                  },
                  children: `🔗 同时自动更新：${validMutateActions
                    .filter((a) => a.linked_effects?.length > 0)
                    .map(
                      (a) =>
                        `${a.display_label}（${a.linked_effects
                          .map(fmtLinkedEffect)
                          .join("、")}）`
                    )
                    .join("；")}`,
                })
              : null,
            jsxs("div", {
              "data-oo-objectview-actions": "true",
              style: {
                display: "flex",
                alignItems: "center",
                justifyContent: "flex-start",
                flexWrap: "wrap",
                gap: "10px",
                paddingTop: "8px",
                borderTop: "1px dashed #cbd5e1",
              },
              children: [
                jsx("span", {
                  style: { fontSize: "12px", fontWeight: 600, color: "#334155" },
                  children: "⚡ 当前记录可执行操作：",
                }),
                jsxs("div", {
                  style: { display: "flex", alignItems: "center", flexWrap: "wrap", gap: "6px" },
                  children: [
                    ...(() => {
                      const isDossierDestructive = (a) => {
                        const toLbl = String((a.to_status && snap?.status_labels?.[a.to_status]) || a.to_status || "");
                        return /(取消|作废|驳回|拒绝|撤销|终止|删除|报废|放弃|退回|cancel|reject|void|abort|abandon)/i.test(
                          `${a.display_label || ""} ${a.name || ""} ${toLbl}`
                        );
                      };
                      const orderedValid = [...validMutateActions].sort((a, b) => {
                        const da = isDossierDestructive(a) ? 1 : 0;
                        const db = isDossierDestructive(b) ? 1 : 0;
                        if (da !== db) return da - db;
                        const ka = a.action_kind === "transition" ? 0 : 1;
                        const kb = b.action_kind === "transition" ? 0 : 1;
                        return ka - kb;
                      });
                      const roleLabelByCode = Object.fromEntries(
                        (snap.roles || []).map((r) => [r.name, r.display_label || r.name])
                      );
                      const hasOpenActionFormHere = Boolean(
                        launchedAction &&
                          !launchedAction.committed &&
                          launchedAction.objectId === String(effectiveOid)
                      );
                      return orderedValid.map((act) => {
                      const isDestructive = isDossierDestructive(act);
                      const isLaunchedHere =
                        hasOpenActionFormHere && launchedAction.actionName === act.name;
                      // Pre-evaluate ONLY read-only (non-editable) threshold guards against current record!
                      // If the guarded field IS an editable input of this action (e.g. entering discount during quoting),
                      // NEVER lock the launch button upfront before the user has even entered a value!
                      let blockedByRoleLabel = "";
                      const curRole = currentActor?.role || "";
                      const actEditProps = act.params_schema?.properties || {};
                      if (curRole && curRole !== "admin") {
                        for (const g of act.guards || []) {
                          if (g.kind !== "field_threshold" || !g.field) continue;
                          if (Object.prototype.hasOwnProperty.call(actEditProps, g.field)) continue;
                          const byps = (g.bypass_roles || []).filter((x) => x && x !== "admin");
                          if (byps.length === 0 || byps.includes(curRole)) continue;
                          const rawNum = Number(selectedRow?.[g.field]);
                          const lim = Number(g.value);
                          if (Number.isNaN(rawNum) || Number.isNaN(lim)) continue;
                          const op = String(g.op || "le");
                          const violated =
                            (op === "le" && rawNum > lim) ||
                            (op === "lt" && rawNum >= lim) ||
                            (op === "ge" && rawNum < lim) ||
                            (op === "gt" && rawNum <= lim);
                          if (violated) {
                            blockedByRoleLabel = byps
                              .map((r) => roleLabelByCode[r] || r)
                              .join("/");
                            break;
                          }
                        }
                      }
                      const needsEscalation = Boolean(blockedByRoleLabel);
                      const basePrimary =
                        !needsEscalation && !isDestructive && (!hasOpenActionFormHere || isLaunchedHere);
                      return jsx(
                        "button",
                        {
                          type: "button",
                          className: basePrimary ? "oo-btn oo-btn-primary" : "oo-btn",
                          "data-oo-launch-governed-action": act.name,
                          "data-active": isLaunchedHere ? "true" : undefined,
                          style: isLaunchedHere
                            ? {
                                background: "#1e40af",
                                borderColor: "#1e3a8a",
                                color: "#ffffff",
                                boxShadow: "0 0 0 2px #93c5fd",
                                fontWeight: 700,
                              }
                            : needsEscalation
                              ? {
                                  background: "#fffbeb",
                                  borderColor: "#f59e0b",
                                  color: "#92400e",
                                  fontWeight: 600,
                                }
                              : isDestructive
                                ? {
                                    background: "#ffffff",
                                    borderColor: "#fca5a5",
                                    color: "#b91c1c",
                                    fontWeight: 600,
                                  }
                                : undefined,
                          title: needsEscalation
                            ? `🔒 当前单据超出本岗权限，需由「${blockedByRoleLabel}」办理`
                            : act.linked_effects?.length
                              ? `🔗 办完后同时更新：${act.linked_effects.map(fmtLinkedEffect).join("；")}`
                              : undefined,
                          onClick: () =>
                            setLaunchedAction((prev) =>
                              prev?.actionName === act.name &&
                              prev?.objectId === String(effectiveOid)
                                ? null
                                : { actionName: act.name, objectId: String(effectiveOid) }
                            ),
                          children: isLaunchedHere
                            ? `▾ 填写中 · ${act.display_label}${
                                act.action_kind === "transition" && act.to_status
                                  ? ` → ${fmtSt(act.to_status)}`
                                  : ""
                              }`
                            : needsEscalation
                              ? `🔒 ${act.display_label}（需${blockedByRoleLabel}核准）`
                              : isDestructive
                                ? `✕ ${act.display_label}${act.linked_effects?.length ? " 🔗" : ""}`
                                : `${act.action_kind === "update" ? "✎" : "⚡"} ${
                                    act.display_label
                                  }${
                                    act.action_kind === "transition" && act.to_status
                                      ? ` → ${fmtSt(act.to_status)}`
                                      : ""
                                  }${act.linked_effects?.length ? " 🔗" : ""}`,
                        },
                        act.name
                      );
                    });
                    })(),
                    isStatusLocked
                      ? (() => {
                          const otherRoleActions = (snap.actions || []).filter((a) => {
                            if (a.action_kind === "work_item" || a.action_kind === "create") return false;
                            if (a.primary_object_type !== activeOt.name) return false;
                            if (a.action_kind === "transition") {
                              return !a.from_statuses?.length || a.from_statuses.includes(curSt);
                            }
                            if (a.action_kind === "update") {
                              return !a.allowed_statuses?.length || a.allowed_statuses.includes(curSt);
                            }
                            return false;
                          });
                          if (otherRoleActions.length === 0) {
                            return jsx("span", {
                              className: "oo-badge oo-badge-neutral",
                              "data-oo-status-locked": "true",
                              children: `🏁 当前状态「${fmtSt(curSt)}」已完结，无需再办`,
                            });
                          }
                          // Prefer non-destructive forward actions when recommending next handler role(s)
                          const isAbortAct = (a) =>
                            /(取消|作废|驳回|拒绝|撤销|终止|删除|报废|cancel|reject|void|abort)/i.test(
                              `${a.display_label || ""} ${a.name || ""} ${fmtSt(a.to_status)}`
                            );
                          const primaryNextActs = otherRoleActions.filter((a) => !isAbortAct(a));
                          const refActs = primaryNextActs.length > 0 ? primaryNextActs : otherRoleActions;
                          const nextRoleNames = [];
                          const nextRoleLabels = [];
                          for (const a of refActs) {
                            const rNames = a.allowed_roles || [];
                            const rLabels = a.allowed_role_labels || [];
                            rNames.forEach((rn, i) => {
                              if (rn && rn !== "admin" && rn !== currentActor?.role && !nextRoleNames.includes(rn)) {
                                nextRoleNames.push(rn);
                                nextRoleLabels.push(rLabels[i] || rn);
                              }
                            });
                          }
                          // Collect any person names explicitly assigned/linked on the current record (e.g. 指派师傅 -> 刘志强)
                          // so the 1-click handoff button ALWAYS recommends the actual assigned person instead of an unrelated teammate!
                          const rowMentionedNames = [];
                          if (selectedRow && activeOt?.fields) {
                            for (const f of activeOt.fields) {
                              const rv = selectedRow[f.name];
                              if (rv === null || rv === undefined || rv === "") continue;
                              if (f.link_target) {
                                const resolvedLbl = resolveLinkedRecordLabel(
                                  snap,
                                  f.link_target,
                                  String(rv),
                                  currentActor
                                );
                                if (resolvedLbl) rowMentionedNames.push(resolvedLbl);
                              } else if (typeof rv === "string" && rv.trim().length >= 2 && rv.trim().length <= 16) {
                                rowMentionedNames.push(rv.trim());
                              }
                            }
                          }
                          const nextActors = [];
                          for (const rn of nextRoleNames) {
                            const roleCandidates = visibleDemoActors.filter(
                              (da) => da.role === rn && da.actor_id !== currentActor?.actor_id
                            );
                            const assignedMatch = roleCandidates.find((da) => {
                              const dn = String(da.display_name || "").trim();
                              return (
                                dn.length >= 2 &&
                                rowMentionedNames.some(
                                  (m) => m === dn || m.includes(dn) || dn.includes(m)
                                )
                              );
                            });
                            const actObj = assignedMatch || roleCandidates[0] || null;
                            if (actObj && !nextActors.some((x) => x.actor_id === actObj.actor_id)) {
                              nextActors.push(actObj);
                            }
                            if (nextActors.length >= 2) break;
                          }
                          const nextActHint = refActs
                            .slice(0, 2)
                            .map((a) => a.display_label)
                            .filter(Boolean)
                            .join(" / ");
                          const whoLabel =
                            nextRoleLabels.length > 0
                              ? `「${nextRoleLabels.slice(0, 2).join(" / ")}」`
                              : "其他岗位";
                          return jsxs("div", {
                            "data-oo-status-locked": "true",
                            style: {
                              display: "flex",
                              alignItems: "center",
                              gap: "8px",
                              flexWrap: "wrap",
                            },
                            children: [
                              jsx("span", {
                                className: "oo-badge oo-badge-warn",
                                children: `👤 当前状态「${fmtSt(curSt)}」需由${whoLabel}办理${
                                  nextActHint ? `（下一步：${nextActHint}）` : ""
                                }`,
                              }),
                              ...nextActors.map((na) =>
                                jsx(
                                  "button",
                                  {
                                    type: "button",
                                    className: "oo-btn",
                                    "data-oo-handoff-switch-actor": na.actor_id,
                                    style: {
                                      padding: "2px 9px",
                                      fontSize: "11.5px",
                                      background: "#ffffff",
                                      borderColor: "#f59e0b",
                                      color: "#92400e",
                                      fontWeight: 600,
                                    },
                                    onClick: () => {
                                      setSelectedExternalRole("");
                                      setActorChangedByUser(true);
                                      setLaunchedAction(null);
                                      setHandoffNotice({
                                        name: na.display_name || na.actor_id,
                                        roleLabel: na.role_label || "",
                                      });
                                      setActorId(na.actor_id);
                                      refreshObjectView(na.actor_id);
                                    },
                                    children: `🔄 切换为「${na.display_name} · ${na.role_label}」办理`,
                                  },
                                  `handoff-${na.actor_id}`
                                )
                              ),
                            ],
                          });
                        })()
                      : null,
                    validMutateActions.length === 0 && !isStatusLocked
                      ? jsx("span", {
                          style: { fontSize: "12px", color: "#64748b" },
                          children: "当前记录暂无需进一步流转操作",
                        })
                      : null,
                  ],
                }),
              ],
            }),
          ],
        });
      };

      const rangeText =
        catalogItems.length > 0 && matchedCount > 0
          ? `${effectiveOffset + 1}-${Math.min(effectiveOffset + catalogItems.length, matchedCount)}`
          : "0-0";

      // Strict orthogonal 3-card separation: 📒 业务台账 is strictly for internal staff accounts only!
      // External roles live exclusively in the dedicated 💬 接待柜台 card (OoInlineReceptionCounterCard).
      const isExternalView = false;
      const activeExternalRoleObj = null;
      const allowedActionsForActor = currentActor
        ? (snap.actions || []).filter((a) => {
            if (a.action_kind === "work_item") return false;
            if (!a.allowed_roles || a.allowed_roles.length === 0) return true;
            return a.allowed_roles.includes(currentActor.role);
          })
        : [];
      const queryFunctionsCount = (snap.functions || []).filter((f) => f.kind === "query").length;
      const perspectiveVal = currentActor?.actor_id ? `int:${currentActor.actor_id}` : "";

      if (!embedded && isStaleLedger && !staleLedgerExpanded) {
        return jsxs("div", {
          className: "oo-inline-card",
          "data-oo-object-view": "true",
          "data-oo-card-layer": "m0-ledger",
          "data-oo-stale-ledger": "true",
          children: [
            jsxs("div", {
              className: "oo-card-head",
              children: [
                jsxs("div", {
                  className: "oo-card-title-group",
                  children: [
                    jsx("span", {
                      className: "oo-badge oo-badge-neutral",
                      children: "📦 旧版台账（已更新）",
                    }),
                    jsx("span", {
                      className: "oo-card-title",
                      children: snap.active_model?.title_zh || activeOt?.display_label || "业务台账",
                    }),
                  ],
                }),
                jsx("button", {
                  type: "button",
                  className: "oo-btn",
                  style: { padding: "3px 9px", fontSize: "11.5px" },
                  onClick: () => setStaleLedgerExpanded(true),
                  children: "展开查看旧版",
                }),
              ],
            }),
          ],
        });
      }

      return jsxs("div", {
        className: embedded ? "" : "oo-inline-card",
        "data-oo-object-view": "true",
        "data-oo-card-layer": "m0-ledger",
        "data-oo-object-view-scope": isExternalView ? "external" : isSingleFocus ? "single" : "catalog",
        style: embedded ? { border: "1px solid #e2e8f0", borderRadius: "10px", background: "#ffffff" } : undefined,
        children: [
          jsxs("div", {
            className: "oo-card-head",
            children: [
              jsxs("div", {
                className: "oo-card-title-group",
                children: [
                  jsx("span", {
                    className: isStaleLedger ? "oo-badge oo-badge-neutral" : "oo-badge oo-badge-ok",
                    children: isStaleLedger ? "📦 旧版台账（已更新）" : "📒 业务台账",
                  }),
                  jsx("span", {
                    className: "oo-card-title",
                    children: (() => {
                      const rawCap = String(data?.caption_zh || "").trim();
                      const actorNames = (snap?.demo_actors || [])
                        .map((a) => String(a.display_name || "").trim())
                        .filter((n) => n.length >= 2);
                      const curRoleLbl = String(currentActor?.role_label || "").trim();
                      const otherRoleNames = (snap?.roles || [])
                        .map((r) => String(r.display_label || "").trim())
                        .filter((n) => n.length >= 2 && n !== curRoleLbl);
                      const hasStaleContext =
                        /视角|已办结|演练账本|正式账本|主账本/.test(rawCap) ||
                        actorNames.some((n) => rawCap.includes(n)) ||
                        otherRoleNames.some((rn) => rawCap.includes(rn));
                      if (rawCap && !hasStaleContext) return rawCap;
                      const mTitle = snap.active_model?.title_zh || "";
                      if (ledgerSection === "objects" && activeOt?.display_label) {
                        return mTitle && mTitle !== activeOt.display_label
                          ? `${mTitle} · ${activeOt.display_label}`
                          : activeOt.display_label;
                      }
                      return mTitle || activeOt?.display_label || "业务台账";
                    })(),
                  }),
                  !embedded && isStaleLedger
                    ? jsx("button", {
                        type: "button",
                        className: "oo-btn",
                        style: { padding: "2px 8px", fontSize: "11.5px" },
                        onClick: () => setStaleLedgerExpanded(false),
                        children: "收起旧版",
                      })
                    : null,
                  jsx("span", {
                    className: "oo-badge oo-badge-neutral",
                    children: "🔒 数据受权限保护",
                  }),
                  !embedded && !isExternalView
                    ? jsx(OoInstanceBadgeAndSwitcher, {
                        snap,
                        baseUrl,
                        onSwitched: async () => {
                          setPageOffset(0);
                          setLaunchedAction(null);
                          await refreshObjectView(currentActor?.actor_id || actorId);
                        },
                      })
                    : null,
                  isExternalView
                    ? jsx("span", {
                        className: "oo-badge oo-badge-warn",
                        children: `🌐 外部角色：${activeExternalRoleObj.display_label || activeExternalRoleObj.name}`,
                      })
                    : isSingleFocus
                      ? jsxs(Fragment, {
                          children: [
                            jsx("span", {
                              className: "oo-badge oo-badge-neutral",
                              children: `单条档案 · ${effectiveSingleOid}`,
                            }),
                            navigatedAwayFromInitialSingle
                              ? jsx("button", {
                                  type: "button",
                                  className: "oo-btn",
                                  "data-oo-back-initial-single": "true",
                                  style: { padding: "3px 9px", fontSize: "11.5px" },
                                  onClick: () => {
                                    setFocusSingleOt(resolvedInitialSingleOt);
                                    setFocusSingleOid(initialFocusOid);
                                    setLaunchedAction(null);
                                  },
                                  children: `↩ 返回 ${data.focus_object_id}`,
                                })
                              : null,
                            jsx("button", {
                              type: "button",
                              className: "oo-btn",
                              "data-oo-expand-catalog": "true",
                              style: { padding: "3px 9px", fontSize: "11.5px" },
                              onClick: () => {
                                if (activeOt?.name) setSelectedOt(activeOt.name);
                                if (effectiveSingleOid) setSelectedOid(effectiveSingleOid);
                                setBrowseAllMode(true);
                                setLaunchedAction(null);
                              },
                              children: `📂 展开全部${activeOt?.display_label || ""}目录 (${totalVisibleCount})`,
                            }),
                          ],
                        })
                      : jsxs(Fragment, {
                          children: [
                            hasInitialSingleTarget && browseAllMode
                              ? jsx("button", {
                                  type: "button",
                                  className: "oo-btn",
                                  "data-oo-back-single": "true",
                                  style: { padding: "3px 9px", fontSize: "11.5px" },
                                  onClick: () => {
                                    setFocusSingleOt(initialFocusOt);
                                    setFocusSingleOid(initialFocusOid);
                                    setBrowseAllMode(false);
                                    setLaunchedAction(null);
                                  },
                                  children: `↩ 仅看单条档案 (${data.focus_object_id})`,
                                })
                              : null,
                          ],
                        }),
                ],
              }),
              jsxs("div", {
                className: "oo-card-title-group",
                children: [
                  jsx("span", {
                    style: { fontSize: "12px", color: "#475569", fontWeight: 600 },
                    children: "当前视角：",
                  }),
                  jsxs("select", {
                    className: "oo-select",
                    style: { width: "auto", minWidth: "220px" },
                    "data-oo-objectview-actor": "true",
                    value: perspectiveVal,
                    onChange: (e) => {
                      const val = e.target.value;
                      setPageOffset(0);
                      setLaunchedAction(null);
                      setHandoffNotice(null);
                      if (val.startsWith("int:")) {
                        const nextAid = val.slice(4);
                        setActorChangedByUser(true);
                        setActorId(nextAid);
                        refreshObjectView(nextAid);
                      }
                    },
                    children: [
                      jsx("optgroup", {
                        label: "内部人员账号（查台账 · 办理业务）",
                        children: visibleDemoActors.map((a) => {
                            const scopedTags = (a.clearance_tags || []).filter(
                              (t) => t && t !== "*"
                            );
                            const scopeSuffix =
                              scopedTags.length > 0
                                ? ` [${scopedTags
                                    .map((t) => formatClearanceTagZh(snap, t))
                                    .join("、")}]`
                                : "";
                            return jsx(
                              "option",
                              {
                                value: `int:${a.actor_id}`,
                                children: `${a.display_name} · ${a.role_label}${scopeSuffix}`,
                              },
                              `int-${a.actor_id}`
                            );
                          }),
                      }),
                    ],
                  }),
                ],
              }),
            ],
          }),
          !isExternalView &&
          (snap?.active_instance?.kind === "scratch" ||
            snap?.active_instance?.instance_id === "scratch")
            ? jsxs("div", {
                "data-oo-scratch-banner": "true",
                style: {
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  flexWrap: "wrap",
                  gap: "8px",
                  padding: "7px 14px",
                  background: "#fffbeb",
                  borderBottom: "1px solid #fde68a",
                  color: "#92400e",
                  fontSize: "12px",
                  fontWeight: 600,
                },
                children: [
                  jsx("span", {
                    children:
                      "🧪 当前处于「演练账本」：可放心试填与测试规则，不会改动正式账本",
                  }),
                  jsxs("div", {
                    style: { display: "flex", gap: "6px", flexWrap: "wrap" },
                    children: [
                      jsx("button", {
                        type: "button",
                        className: "oo-btn",
                        "data-oo-sync-scratch": "true",
                        style: {
                          padding: "2px 9px",
                          fontSize: "11.5px",
                          background: "#ffffff",
                          borderColor: "#f59e0b",
                          color: "#92400e",
                        },
                        onClick: async () => {
                          try {
                            const resp = await fetch(`${baseUrl}/api/builder/studio/instances`, {
                              method: "POST",
                              headers: { "Content-Type": "application/json" },
                              body: JSON.stringify({
                                op: "clone",
                                source_instance_id: "main",
                                instance_id: "scratch",
                                kind: "scratch",
                                title_zh: "演练账本",
                              }),
                            });
                            if (resp.ok) {
                              setPageOffset(0);
                              setLaunchedAction(null);
                              await refreshObjectView(currentActor?.actor_id || actorId);
                            }
                          } catch {}
                        },
                        title: "用正式账本当前数据重置演练账本",
                        children: "🔄 重置演练数据",
                      }),
                      jsx("button", {
                        type: "button",
                        className: "oo-btn",
                        style: {
                          padding: "2px 9px",
                          fontSize: "11.5px",
                          background: "#ffffff",
                          borderColor: "#f59e0b",
                          color: "#92400e",
                        },
                        onClick: async () => {
                          try {
                            const resp = await fetch(`${baseUrl}/api/builder/studio/instances`, {
                              method: "POST",
                              headers: { "Content-Type": "application/json" },
                              body: JSON.stringify({ op: "switch", instance_id: "main" }),
                            });
                            if (resp.ok) {
                              setPageOffset(0);
                              setLaunchedAction(null);
                              await refreshObjectView(currentActor?.actor_id || actorId);
                            }
                          } catch {}
                        },
                        children: "↩ 切回正式账本",
                      }),
                    ],
                  }),
                ],
              })
            : null,
          handoffNotice && !isExternalView
            ? jsxs("div", {
                "data-oo-handoff-notice": "true",
                style: {
                  padding: "7px 14px",
                  background: "#eff6ff",
                  borderBottom: "1px solid #bfdbfe",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: "10px",
                  flexWrap: "wrap",
                  fontSize: "12px",
                  color: "#1e40af",
                },
                children: [
                  jsx("span", {
                    style: { fontWeight: 600 },
                    children: `🎭 已切换为「${handoffNotice.name}${
                      handoffNotice.roleLabel ? ` · ${handoffNotice.roleLabel}` : ""
                    }」身份办理${
                      snap?.active_instance?.kind !== "scratch"
                        ? "（当前为正式账本，操作将直接生效）"
                        : "（当前为演练账本）"
                    }，下方可执行按钮已更新`,
                  }),
                  jsx("button", {
                    type: "button",
                    className: "oo-btn",
                    style: { padding: "1px 7px", fontSize: "11px" },
                    onClick: () => setHandoffNotice(null),
                    children: "知道了",
                  }),
                ],
              })
            : null,
          isExternalView
            ? jsx(OoLedgerExternalCounter, {
                snap,
                baseUrl,
                externalRole: activeExternalRoleObj,
                onSent: () => refreshObjectView(currentActor?.actor_id || actorId),
              })
            : jsxs(Fragment, {
                children: [
                  !isSingleFocus && (domainOts.length > 0 || (snap.demo_actors || []).length > 0)
                    ? jsxs(Fragment, {
                        children: [
                          jsxs("div", {
                            className: "oo-pill-bar",
                            style: { alignItems: "center" },
                            children: [
                              domainOts.length > 0
                                ? jsx("button", {
                                    type: "button",
                                    className: "oo-pill-choice",
                                    "data-active": String(ledgerSection === "objects"),
                                    "data-oo-objectview-data-tab": "true",
                                    onClick: () => {
                                      setLedgerSection("objects");
                                      setLaunchedAction(null);
                                      setInboxNotice(null);
                                      refreshObjectView(currentActor?.actor_id || actorId);
                                    },
                                    children: `📋 业务数据 (${domainOts.length} 类)`,
                                  })
                                : null,
                              jsx("button", {
                                type: "button",
                                className: "oo-pill-choice",
                                "data-active": String(ledgerSection === "actions"),
                                "data-oo-objectview-actions-tab": "true",
                                onClick: () => {
                                  setLedgerSection("actions");
                                  setLaunchedAction(null);
                                  setInboxNotice(null);
                                  refreshObjectView(currentActor?.actor_id || actorId);
                                },
                                children: `⚡ 执行动作 (${allowedActionsForActor.length})`,
                              }),
                              queryFunctionsCount > 0
                                ? jsx("button", {
                                    type: "button",
                                    className: "oo-pill-choice",
                                    "data-active": String(ledgerSection === "functions"),
                                    "data-oo-objectview-functions-tab": "true",
                                    onClick: () => {
                                      setLedgerSection("functions");
                                      setLaunchedAction(null);
                                      setInboxNotice(null);
                                      refreshObjectView(currentActor?.actor_id || actorId);
                                    },
                                    children: `📊 统计查询 (${queryFunctionsCount})`,
                                  })
                                : null,
                              jsx("button", {
                                type: "button",
                                className: "oo-pill-choice",
                                "data-active": String(ledgerSection === "inbox"),
                                "data-oo-objectview-inbox-tab": "true",
                                onClick: () => {
                                  setLedgerSection("inbox");
                                  setLaunchedAction(null);
                                  refreshObjectView(currentActor?.actor_id || actorId);
                                },
                                children: (() => {
                                  const allInbox = snap.inbox_items || [];
                                  const openCnt = allInbox.filter((w) =>
                                    ["OPEN", "CLAIMED", "IN_PROGRESS", "ESCALATED", "SLA_BREACHED"].includes(
                                      String(w?.status || "OPEN").toUpperCase()
                                    )
                                  ).length;
                                  if (allInbox.length === 0) return "📥 待办收件箱 (0)";
                                  if (openCnt === allInbox.length) return `📥 待办收件箱 (${openCnt})`;
                                  return `📥 待办收件箱 (${openCnt} 待办 · 共 ${allInbox.length})`;
                                })(),
                              }),
                              jsx("button", {
                                type: "button",
                                className: "oo-pill-choice",
                                "data-active": String(ledgerSection === "actors"),
                                "data-oo-objectview-actors-tab": "true",
                                onClick: () => {
                                  setLedgerSection("actors");
                                  setLaunchedAction(null);
                                  setInboxNotice(null);
                                  refreshObjectView(currentActor?.actor_id || actorId);
                                },
                                children: `👤 人员账号 (${humanStaffActors.length + mountedActors.length})`,
                              }),
                            ],
                          }),
                          ledgerSection === "objects" && domainOts.length > 0
                            ? (() => {
                                const workflowOts = domainOts.filter(
                                  (o) => Object.keys(o.transitions || {}).length > 0
                                );
                                const refOts = domainOts.filter(
                                  (o) => Object.keys(o.transitions || {}).length === 0
                                );
                                const showGroups = workflowOts.length > 0 && refOts.length > 0;
                                const renderOtBtn = (o) => {
                                  const otTotal =
                                    snap.visible_counts_by_type?.[o.name] ??
                                    (snap.visible_records_by_type?.[o.name] || []).length;
                                  return jsx(
                                    "button",
                                    {
                                      type: "button",
                                      className: "oo-pill-choice",
                                      "data-active": String(activeOt?.name === o.name),
                                      "data-oo-objectview-ot": o.name,
                                      onClick: () => {
                                        setLedgerSection("objects");
                                        setSelectedOt(o.name);
                                        setSelectedOid("");
                                        setSearchText("");
                                        setDebouncedSearch("");
                                        setActiveFilters([]);
                                        setPageOffset(0);
                                        setLaunchedAction(null);
                                      },
                                      children: `${o.display_label} (${otTotal})`,
                                    },
                                    o.name
                                  );
                                };
                                return jsxs("div", {
                                  className: "oo-pill-bar",
                                  style: {
                                    alignItems: "center",
                                    background: "#f8fafc",
                                    paddingTop: "6px",
                                    paddingBottom: "6px",
                                  },
                                  children: showGroups
                                    ? [
                                        jsx("span", {
                                          style: {
                                            fontSize: "11px",
                                            fontWeight: 600,
                                            color: "#64748b",
                                            marginRight: "2px",
                                          },
                                          children: "核心流程：",
                                        }),
                                        ...workflowOts.map(renderOtBtn),
                                        jsx("span", {
                                          style: {
                                            width: "1px",
                                            height: "15px",
                                            background: "#cbd5e1",
                                            margin: "0 4px",
                                          },
                                        }),
                                        jsx("span", {
                                          style: {
                                            fontSize: "11px",
                                            fontWeight: 600,
                                            color: "#64748b",
                                            marginRight: "2px",
                                          },
                                          children: "基础档案：",
                                        }),
                                        ...refOts.map(renderOtBtn),
                                      ]
                                    : domainOts.map(renderOtBtn),
                                });
                              })()
                            : null,
                        ],
                      })
                    : null,
                  !isSingleFocus && ledgerSection === "actions"
                    ? jsx("div", {
                        "data-oo-ledger-actions-panel": "true",
                        style: { padding: "12px 14px" },
                        children:
                          allowedActionsForActor.length === 0
                            ? jsx("div", {
                                style: {
                                  padding: "12px 14px",
                                  borderRadius: "8px",
                                  background: "#fffbeb",
                                  border: "1px solid #fde68a",
                                  color: "#92400e",
                                  fontSize: "12.5px",
                                  fontWeight: 600,
                                },
                                children: (() => {
                                  const actRoleHints = Array.from(
                                    new Set(
                                      (snap.actions || [])
                                        .filter((a) => a.action_kind !== "work_item")
                                        .flatMap((a) => a.allowed_role_labels || [])
                                        .filter((lbl) => lbl && lbl !== "系统管理员")
                                    )
                                  ).slice(0, 3);
                                  const hintPart =
                                    actRoleHints.length > 0 ? `（如：${actRoleHints.join("、")}等）` : "";
                                  return `当前身份「${currentActor?.display_name || ""}（${currentActor?.role_label || ""}）」暂未分配业务办理动作，请在右上角切换至可办理业务的岗位${hintPart}。`;
                                })(),
                              })
                            : jsx(
                                OoInlineCounterWorkbench,
                                {
                                  embedded: true,
                                  initialData: {
                                    base_url: baseUrl,
                                    selected_actor_id: currentActor?.actor_id || "",
                                    selected_action: data?.selected_action || "",
                                    prefill_params: data?.prefill_params || {},
                                    studio_snapshot: snap,
                                  },
                                  onActionCommitted: (commitRes) => {
                                    const createdHit =
                                      (commitRes?.created || []).find(
                                        (c) => c && c.object_type === activeOt?.name && c.object_id
                                      ) ||
                                      (commitRes?.created || []).find((c) => c && c.object_id);
                                    if (createdHit?.object_id) {
                                      const newId = String(createdHit.object_id);
                                      pendingCreatedOidRef.current = newId;
                                      setSelectedOid(newId);
                                    }
                                    refreshObjectView(currentActor?.actor_id || actorId);
                                  },
                                  onInstanceSwitched: () =>
                                    refreshObjectView(currentActor?.actor_id || actorId),
                                  onSwitchActor: (nextAid) => {
                                    setSelectedExternalRole("");
                                    setActorChangedByUser(true);
                                    setActorId(nextAid);
                                    refreshObjectView(nextAid);
                                  },
                                },
                                `ledger-wb-${snap?.active_instance?.instance_id || ""}`
                              ),
                      })
                    : !isSingleFocus && ledgerSection === "functions"
                      ? jsx("div", {
                          "data-oo-ledger-functions-panel": "true",
                          style: { padding: "12px 14px" },
                          children: jsx(OoLedgerFunctionRunner, {
                            snap,
                            baseUrl,
                            currentActor,
                          }),
                        })
                      : !isSingleFocus && ledgerSection === "inbox"
                        ? jsxs("div", {
                            "data-oo-ledger-inbox-panel": "true",
                            style: { padding: "12px 14px", overflowX: "auto", display: "flex", flexDirection: "column", gap: "8px" },
                            children: [
                              inboxNotice
                                ? jsxs("div", {
                                    "data-oo-inbox-notice": "true",
                                    style: {
                                      padding: "8px 11px",
                                      borderRadius: "8px",
                                      fontSize: "12.5px",
                                      fontWeight: 600,
                                      display: "flex",
                                      alignItems: "center",
                                      justifyContent: "space-between",
                                      flexWrap: "wrap",
                                      gap: "8px",
                                      background: inboxNotice.ok ? "#ecfdf5" : "#fef2f2",
                                      color: inboxNotice.ok ? "#065f46" : "#991b1b",
                                      border: `1px solid ${inboxNotice.ok ? "#a7f3d0" : "#fecaca"}`,
                                    },
                                    children: [
                                      jsx("span", { children: inboxNotice.text }),
                                      inboxNotice.ok && inboxNotice.created
                                        ? jsx("button", {
                                            type: "button",
                                            className: "oo-btn oo-btn-primary",
                                            "data-oo-inbox-jump-created": "true",
                                            style: { padding: "3px 10px", fontSize: "12px" },
                                            onClick: () => {
                                              setLedgerSection("objects");
                                              setSelectedOt(inboxNotice.created.object_type);
                                              setSelectedOid(inboxNotice.created.object_id);
                                              setPageOffset(0);
                                              setLaunchedAction(null);
                                              setInboxNotice(null);
                                            },
                                            children: `查看「${inboxNotice.created.object_type_label} · ${inboxNotice.created.object_id}」→`,
                                          })
                                        : null,
                                    ],
                                  })
                                : null,
                              (snap.inbox_items || []).length === 0
                                ? jsx("div", {
                                    style: {
                                      padding: "14px",
                                      borderRadius: "8px",
                                      background: "#f8fafc",
                                      border: "1px dashed #cbd5e1",
                                      color: "#64748b",
                                      fontSize: "12.5px",
                                    },
                                    children: `当前身份「${currentActor?.display_name || ""}（${currentActor?.role_label || ""}）」的待办收件箱为空。`,
                                  })
                                : jsx("div", {
                                    style: { display: "flex", flexDirection: "column", gap: "10px" },
                                    children: (snap.inbox_items || []).map((wi, idx) => {
                                      const roleLabelByCode = Object.fromEntries(
                                        (snap.roles || []).map((r) => [r.name, r.display_label || r.name])
                                      );
                                      const wiStatusZhMap = {
                                        OPEN: "待处理",
                                        CLAIMED: "已认领",
                                        IN_PROGRESS: "处理中",
                                        COMPLETED: "已完成",
                                        REJECTED: "已驳回",
                                        ESCALATED: "待核准",
                                        CANCELLED: "已取消",
                                      };
                                      const rawSender =
                                        wi.sender_role || wi.origin_role || wi.external_role || "";
                                      const senderZh =
                                        wi.sender_role_label ||
                                        roleLabelByCode[rawSender] ||
                                        rawSender ||
                                        "外部客户";
                                      const assigneeZh =
                                        wi.assignee_role_label ||
                                        roleLabelByCode[wi.assignee_role] ||
                                        wi.assignee_role ||
                                        "—";
                                      const rawSt = String(wi.status || "OPEN");
                                      const upSt = rawSt.toUpperCase();
                                      const statusZh =
                                        wi.status_label ||
                                        wiStatusZhMap[upSt] ||
                                        fmtSt(rawSt);
                                      const wiBadgeCls =
                                        upSt === "COMPLETED"
                                          ? "oo-badge oo-badge-ok"
                                          : upSt === "REJECTED"
                                            ? "oo-badge oo-badge-err"
                                            : upSt === "ESCALATED" || upSt === "SLA_BREACHED"
                                              ? "oo-badge oo-badge-warn"
                                              : upSt === "CANCELLED"
                                                ? "oo-badge oo-badge-neutral"
                                                : "oo-badge oo-badge-info";
                                      const paramsPreview = Array.isArray(wi.requested_params_preview)
                                        ? wi.requested_params_preview
                                        : [];
                                      const noteText =
                                        String(wi.resolution_note || "").trim() ||
                                        String(wi.description || wi.summary || "").trim() ||
                                        (wi.target_object_display
                                          ? `关联对象：${wi.target_object_display}`
                                          : wi.target_object_id
                                            ? `关联对象：${wi.target_object_id}`
                                            : "");
                                      const isRowBusy = inboxBusyId === wi.item_id;
                                      const isRejectingRow = rejectingInboxId === wi.item_id;
                                      const isApproval = String(wi.card_kind || "").toUpperCase() === "APPROVAL";
                                      const completeLabel = isApproval
                                        ? "核准并执行"
                                        : wi.requested_action
                                          ? "办理并落单"
                                          : "标记办结";
                                      const cardId = wi.item_id || wi.work_item_id || `WI-${idx + 1}`;
                                      return jsxs(
                                        "div",
                                        {
                                          "data-oo-inbox-card": cardId,
                                          style: {
                                            padding: "10px 12px",
                                            borderRadius: "8px",
                                            background: "#ffffff",
                                            border: "1px solid #e2e8f0",
                                            display: "flex",
                                            flexDirection: "column",
                                            gap: "7px",
                                          },
                                          children: [
                                            jsxs("div", {
                                              style: {
                                                display: "flex",
                                                justifyContent: "space-between",
                                                alignItems: "center",
                                                flexWrap: "wrap",
                                                gap: "6px",
                                              },
                                              children: [
                                                jsxs("div", {
                                                  style: { display: "flex", alignItems: "center", gap: "6px", flexWrap: "wrap" },
                                                  children: [
                                                    jsx("span", {
                                                      style: {
                                                        fontFamily:
                                                          "ui-monospace, SFMono-Regular, Menlo, monospace",
                                                        fontSize: "12px",
                                                        color: "#475569",
                                                        fontWeight: 600,
                                                      },
                                                      children: cardId,
                                                    }),
                                                    jsx("span", {
                                                      className: wiBadgeCls,
                                                      children: statusZh,
                                                    }),
                                                    jsx("span", {
                                                      className: "oo-badge oo-badge-info",
                                                      children: `${senderZh} → ${assigneeZh}`,
                                                    }),
                                                  ],
                                                }),
                                                jsx("div", {
                                                  "data-oo-inbox-actions": wi.item_id,
                                                  style: { display: "flex", alignItems: "center", gap: "4px", flexWrap: "wrap" },
                                                  children:
                                                    wi.can_claim || wi.can_complete || wi.can_reject
                                                      ? isRejectingRow
                                                        ? jsxs("div", {
                                                            style: { display: "flex", alignItems: "center", gap: "4px", flexWrap: "wrap" },
                                                            children: [
                                                              jsx("input", {
                                                                type: "text",
                                                                className: "oo-input",
                                                                "data-oo-inbox-reject-input": wi.item_id,
                                                                placeholder: "请输入驳回原因（可选）",
                                                                value: rejectReasonInput,
                                                                onChange: (e) => setRejectReasonInput(e.target.value),
                                                                style: { fontSize: "11.5px", padding: "3px 6px", width: "180px" },
                                                              }),
                                                              jsx("button", {
                                                                type: "button",
                                                                className: "oo-btn oo-btn-primary",
                                                                "data-oo-inbox-reject-confirm": wi.item_id,
                                                                disabled: isRowBusy,
                                                                style: { padding: "2px 8px", fontSize: "11.5px" },
                                                                onClick: () =>
                                                                  handleResolveInboxItem(wi, "reject", rejectReasonInput),
                                                                children: isRowBusy ? "提交中..." : "确认驳回",
                                                              }),
                                                              jsx("button", {
                                                                type: "button",
                                                                className: "oo-btn",
                                                                disabled: isRowBusy,
                                                                style: { padding: "2px 8px", fontSize: "11.5px" },
                                                                onClick: () => {
                                                                  setRejectingInboxId("");
                                                                  setRejectReasonInput("");
                                                                },
                                                                children: "取消",
                                                              }),
                                                            ],
                                                          })
                                                        : [
                                                            wi.can_claim
                                                              ? jsx(
                                                                  "button",
                                                                  {
                                                                    type: "button",
                                                                    className: "oo-btn",
                                                                    "data-oo-inbox-claim": wi.item_id,
                                                                    disabled: isRowBusy,
                                                                    style: { padding: "3px 8px", fontSize: "11.5px" },
                                                                    onClick: () => handleResolveInboxItem(wi, "claim", ""),
                                                                    children: isRowBusy ? "处理中..." : "认领",
                                                                  },
                                                                  `claim-${wi.item_id}`
                                                                )
                                                              : null,
                                                            wi.can_complete
                                                              ? jsx(
                                                                  "button",
                                                                  {
                                                                    type: "button",
                                                                    className: "oo-btn oo-btn-primary",
                                                                    "data-oo-inbox-complete": wi.item_id,
                                                                    disabled: isRowBusy,
                                                                    style: { padding: "3px 9px", fontSize: "11.5px" },
                                                                    onClick: () => handleResolveInboxItem(wi, "complete", ""),
                                                                    children: isRowBusy ? "办理中..." : completeLabel,
                                                                  },
                                                                  `cmp-${wi.item_id}`
                                                                )
                                                              : null,
                                                            wi.can_reject
                                                              ? jsx(
                                                                  "button",
                                                                  {
                                                                    type: "button",
                                                                    className: "oo-btn",
                                                                    "data-oo-inbox-reject": wi.item_id,
                                                                    disabled: isRowBusy,
                                                                    style: { padding: "3px 8px", fontSize: "11.5px" },
                                                                    onClick: () => {
                                                                      setRejectingInboxId(wi.item_id);
                                                                      setRejectReasonInput("");
                                                                    },
                                                                    children: "驳回",
                                                                  },
                                                                  `rej-${wi.item_id}`
                                                                )
                                                              : null,
                                                          ]
                                                      : jsx("span", {
                                                          style: { fontSize: "11.5px", color: "#94a3b8" },
                                                          children:
                                                            upSt === "COMPLETED"
                                                              ? "已办结"
                                                              : upSt === "REJECTED"
                                                                ? "已驳回"
                                                                : wi.claimed_by_label
                                                                  ? `已由 ${wi.claimed_by_label} 认领`
                                                                  : "无操作权限",
                                                        }),
                                                }),
                                              ],
                                            }),
                                            jsx("div", {
                                              style: {
                                                fontSize: "13px",
                                                fontWeight: 700,
                                                color: "#0f172a",
                                                lineHeight: 1.45,
                                                wordBreak: "break-word",
                                              },
                                              children: wi.title || "协同事项",
                                            }),
                                            jsxs("div", {
                                              "data-oo-inbox-note": "true",
                                              style: {
                                                fontSize: "12px",
                                                color: "#334155",
                                                whiteSpace: "pre-wrap",
                                                lineHeight: 1.5,
                                                wordBreak: "break-word",
                                              },
                                              children: [
                                                wi.resolved_by_label
                                                  ? jsx("div", {
                                                      style: { fontSize: "11px", color: "#64748b", fontWeight: 600, marginBottom: "2px" },
                                                      children: `办理人：${wi.resolved_by_label}`,
                                                    })
                                                  : !wi.resolved_by_label && wi.claimed_by_label
                                                    ? jsx("div", {
                                                        style: { fontSize: "11px", color: "#2563eb", fontWeight: 600, marginBottom: "2px" },
                                                        children: `认领人：${wi.claimed_by_label}`,
                                                      })
                                                    : null,
                                                wi.copilot_advice
                                                  ? jsx("div", {
                                                      "data-oo-copilot-advice": "true",
                                                      style: {
                                                        fontSize: "11.5px",
                                                        color: "#0369a1",
                                                        background: "#f0f9ff",
                                                        border: "1px solid #bae6fd",
                                                        borderRadius: "6px",
                                                        padding: "4px 8px",
                                                        marginBottom: "4px",
                                                      },
                                                      children: `💡 预审建议：${wi.copilot_advice}`,
                                                    })
                                                  : null,
                                                paramsPreview.length > 0
                                                  ? jsxs("div", {
                                                      style: {
                                                        display: "flex",
                                                        flexWrap: "wrap",
                                                        gap: "4px",
                                                        marginBottom: noteText ? "4px" : "0px",
                                                      },
                                                      children: [
                                                        wi.requested_action_label
                                                          ? jsx("span", {
                                                              className: "oo-badge oo-badge-neutral",
                                                              style: { fontSize: "11px" },
                                                              children: `拟办：${wi.requested_action_label}`,
                                                            })
                                                          : null,
                                                        ...paramsPreview.map((pp) =>
                                                          jsx(
                                                            "span",
                                                            {
                                                              style: {
                                                                fontSize: "11px",
                                                                background: "#f1f5f9",
                                                                color: "#334155",
                                                                padding: "1px 6px",
                                                                borderRadius: "4px",
                                                              },
                                                              children: `${pp.label}：${pp.value}`,
                                                            },
                                                            pp.key
                                                          )
                                                        ),
                                                      ],
                                                    })
                                                  : null,
                                                noteText
                                                  ? jsx("span", { children: noteText })
                                                  : paramsPreview.length === 0 && !wi.resolved_by_label && !wi.claimed_by_label
                                                    ? "—"
                                                    : null,
                                              ],
                                            }),
                                          ],
                                        },
                                        `inbox-${cardId}`
                                      );
                                    }),
                                  }),
                            ],
                          })
                        : !isSingleFocus && ledgerSection === "actors"
            ? (() => {
                const selectedStaffRole =
                  staffInternalRoles.find((r) => r.name === onboardRole) || staffInternalRoles[0] || null;
                const roleCaps = selectedStaffRole?.workbench_capabilities || [];
                const activeChatActor =
                  mountedActors.find((m) => m.actor_id === chatActorId) || null;
                const sendActorChat = async () => {
                  if (!baseUrl || !activeChatActor || !chatInput.trim() || chatBusy) return;
                  const text = chatInput.trim();
                  setChatBusy(true);
                  setChatInput("");
                  setChatHistory((prev) => [...prev, { role: "user", content: text }]);
                  try {
                    const resp = await fetch(`${baseUrl}/api/builder/studio/actors/chat`, {
                      method: "POST",
                      headers: { "Content-Type": "application/json" },
                      body: JSON.stringify({
                        actor_id: activeChatActor.actor_id,
                        message: text,
                        caller_actor_id: currentActor?.actor_id || actorId || "",
                      }),
                    });
                    let body = null;
                    try {
                      body = await resp.json();
                    } catch {
                      body = null;
                    }
                    if (!resp.ok || body?.ok === false) {
                      const errTxt = body?.business_hint || body?.detail || body?.error || "请稍后重试";
                      setChatHistory((prev) => [
                        ...prev,
                        { role: "assistant", content: `⚠️ 暂时未能完成回复：${errTxt}` },
                      ]);
                    } else if (Array.isArray(body?.history) && body.history.length > 0) {
                      setChatHistory(body.history);
                    } else if (body?.reply) {
                      setChatHistory((prev) => [
                        ...prev,
                        { role: "assistant", content: body.reply },
                      ]);
                    }
                    await refreshObjectView(currentActor?.actor_id || actorId);
                  } catch (err) {
                    setChatHistory((prev) => [
                      ...prev,
                      { role: "assistant", content: `⚠️ 发送失败：${err?.message || String(err)}` },
                    ]);
                  } finally {
                    setChatBusy(false);
                  }
                };
                return jsxs("div", {
                  "data-oo-actors-panel": "true",
                  style: { padding: "12px 14px", display: "flex", flexDirection: "column", gap: "10px" },
                  children: [
                    jsxs("div", {
                      style: {
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        flexWrap: "wrap",
                        gap: "8px",
                      },
                      children: [
                        jsx("span", {
                          style: { fontSize: "12.5px", fontWeight: 700, color: "#0f172a" },
                          children: `岗位在岗名录（${humanStaffActors.length} 名人类员工 · ${mountedActors.length} 名数字员工）`,
                        }),
                        jsx("button", {
                          type: "button",
                          className: "oo-btn oo-btn-primary",
                          "data-oo-toggle-onboard": "true",
                          onClick: () => {
                            setShowOnboardForm((v) => !v);
                            setStaffNotice("");
                          },
                          children: showOnboardForm ? "收起上岗表单" : "＋ 人员 / 数字员工上岗",
                        }),
                      ],
                    }),
                    staffNotice
                      ? jsx("div", {
                          "data-oo-staff-notice": "true",
                          style: {
                            padding: "7px 10px",
                            borderRadius: "8px",
                            fontSize: "12px",
                            fontWeight: 600,
                            background: staffNotice.startsWith("🛑") ? "#fef2f2" : "#ecfdf5",
                            color: staffNotice.startsWith("🛑") ? "#991b1b" : "#065f46",
                            border: `1px solid ${staffNotice.startsWith("🛑") ? "#fecaca" : "#a7f3d0"}`,
                          },
                          children: staffNotice,
                        })
                      : null,
                    showOnboardForm
                      ? jsxs("div", {
                          "data-oo-actor-onboard-form": "true",
                          style: {
                            padding: "12px 14px",
                            borderRadius: "10px",
                            background: "#f8fafc",
                            border: "1px solid #cbd5e1",
                            display: "flex",
                            flexDirection: "column",
                            gap: "10px",
                          },
                          children: [
                            jsxs("div", {
                              style: { display: "flex", flexWrap: "wrap", gap: "10px", alignItems: "flex-end" },
                              children: [
                                jsxs("label", {
                                  style: { display: "flex", flexDirection: "column", gap: "4px", fontSize: "12px" },
                                  children: [
                                    jsx("span", { style: { fontWeight: 600, color: "#334155" }, children: "员工类型" }),
                                    jsxs("select", {
                                      className: "oo-select",
                                      "data-oo-onboard-kind": "true",
                                      value: onboardKind,
                                      onChange: (e) => setOnboardKind(e.target.value),
                                      children: [
                                        jsx("option", { value: "agent", children: "🤖 数字员工" }),
                                        jsx("option", { value: "human", children: "👤 人类员工" }),
                                      ],
                                    }),
                                  ],
                                }),
                                jsxs("label", {
                                  style: { display: "flex", flexDirection: "column", gap: "4px", fontSize: "12px" },
                                  children: [
                                    jsx("span", { style: { fontWeight: 600, color: "#334155" }, children: "所属岗位" }),
                                    jsxs("select", {
                                      className: "oo-select",
                                      "data-oo-onboard-role": "true",
                                      value: selectedStaffRole?.name || "",
                                      onChange: (e) => setOnboardRole(e.target.value),
                                      children: staffInternalRoles.map((r) =>
                                        jsx(
                                          "option",
                                          { value: r.name, children: r.display_label || r.name },
                                          `onb-r-${r.name}`
                                        )
                                      ),
                                    }),
                                  ],
                                }),
                                jsxs("label", {
                                  style: { display: "flex", flexDirection: "column", gap: "4px", fontSize: "12px", minWidth: "170px" },
                                  children: [
                                    jsx("span", { style: { fontWeight: 600, color: "#334155" }, children: "姓名 / 称谓" }),
                                    jsx("input", {
                                      type: "text",
                                      className: "oo-input",
                                      "data-oo-onboard-name": "true",
                                      value: onboardName,
                                      onChange: (e) => setOnboardName(e.target.value),
                                      placeholder: selectedStaffRole
                                        ? onboardKind === "agent"
                                          ? `${selectedStaffRole.display_label || selectedStaffRole.name}（数字员工）`
                                          : `如：张明`
                                        : "填写姓名或称谓",
                                    }),
                                  ],
                                }),
                                jsxs("label", {
                                  style: { display: "flex", flexDirection: "column", gap: "4px", fontSize: "12px", minWidth: "185px" },
                                  children: [
                                    jsx("span", { style: { fontWeight: 600, color: "#334155" }, children: "可见数据范围" }),
                                    jsx("input", {
                                      type: "text",
                                      className: "oo-input",
                                      "data-oo-onboard-tags": "true",
                                      value: onboardTags,
                                      onChange: (e) => setOnboardTags(e.target.value),
                                      placeholder: "默认全部业务数据（可填区域/部门限定）",
                                    }),
                                  ],
                                }),
                              ],
                            }),
                            onboardKind === "agent"
                              ? jsxs("div", {
                                  style: { display: "flex", flexDirection: "column", gap: "8px" },
                                  children: [
                                    jsxs("div", {
                                      style: { display: "flex", flexWrap: "wrap", gap: "10px", alignItems: "center" },
                                      children: [
                                        ...(regAdapters.length > 1
                                          ? [
                                              jsxs("label", {
                                                style: { display: "flex", flexDirection: "column", gap: "4px", fontSize: "12px" },
                                                children: [
                                                  jsx("span", { style: { fontWeight: 600, color: "#334155" }, children: "智能引擎" }),
                                                  jsxs("select", {
                                                    className: "oo-select",
                                                    "data-oo-onboard-adapter": "true",
                                                    value: onboardAdapter || regAdapters[0] || "",
                                                    onChange: (e) => setOnboardAdapter(e.target.value),
                                                    children: regAdapters.map((ak) =>
                                                      jsx(
                                                        "option",
                                                        { value: ak, children: ak === "openai_agents" ? "智能协同引擎" : ak },
                                                        `adp-${ak}`
                                                      )
                                                    ),
                                                  }),
                                                ],
                                              }),
                                            ]
                                          : regAdapters.length === 0
                                            ? [
                                                jsx("span", {
                                                  style: { fontSize: "12px", color: "#b45309", padding: "6px 0" },
                                                  children: "暂无已启用的智能员工引擎",
                                                }),
                                              ]
                                            : []),
                                        jsxs("label", {
                                          style: { display: "flex", flexDirection: "column", gap: "4px", fontSize: "12px" },
                                          children: [
                                            jsx("span", { style: { fontWeight: 600, color: "#334155" }, children: "履职授权模式" }),
                                            jsxs("select", {
                                              className: "oo-select",
                                              "data-oo-onboard-autonomy": "true",
                                              value: onboardAutonomy,
                                              onChange: (e) => setOnboardAutonomy(e.target.value),
                                              children: [
                                                jsx("option", { value: "AUTO", children: "全权履职 · 按岗位规程自动处理待办与审批" }),
                                                jsx("option", { value: "COPILOT", children: "辅助预审 · 只读核查并记录建议" }),
                                              ],
                                            }),
                                          ],
                                        }),
                                        jsxs("label", {
                                          style: { display: "flex", alignItems: "center", gap: "6px", fontSize: "12px", paddingTop: "16px", color: "#334155" },
                                          children: [
                                            jsx("input", {
                                              type: "checkbox",
                                              "data-oo-onboard-autoinbox": "true",
                                              checked: onboardAutoInbox,
                                              onChange: (e) => setOnboardAutoInbox(Boolean(e.target.checked)),
                                            }),
                                            jsx("span", { children: "收件箱来单自动触发履职" }),
                                          ],
                                        }),
                                      ],
                                    }),
                                    roleCaps.length > 0
                                      ? jsxs("div", {
                                          style: { display: "flex", flexDirection: "column", gap: "4px" },
                                          children: [
                                            jsx("span", {
                                              style: { fontSize: "11.5px", fontWeight: 600, color: "#475569" },
                                              children: "岗位业务权限范围（只缩不扩 · 取消勾选可收敛实操权限）：",
                                            }),
                                            jsx("div", {
                                              style: { display: "flex", flexWrap: "wrap", gap: "6px" },
                                              children: roleCaps.map((cap) => {
                                                const checked = onboardCaps.includes(cap.capability_id);
                                                return jsxs(
                                                  "label",
                                                  {
                                                    style: {
                                                      display: "inline-flex",
                                                      alignItems: "center",
                                                      gap: "4px",
                                                      padding: "3px 8px",
                                                      borderRadius: "999px",
                                                      border: `1px solid ${checked ? "#93c5fd" : "#cbd5e1"}`,
                                                      background: checked ? "#eff6ff" : "#ffffff",
                                                      fontSize: "11.5px",
                                                      cursor: "pointer",
                                                    },
                                                    children: [
                                                      jsx("input", {
                                                        type: "checkbox",
                                                        "data-oo-cap-checkbox": cap.capability_id,
                                                        checked,
                                                        onChange: () => {
                                                          setOnboardCaps((prev) =>
                                                            prev.includes(cap.capability_id)
                                                              ? prev.filter((x) => x !== cap.capability_id)
                                                              : [...prev, cap.capability_id]
                                                          );
                                                        },
                                                      }),
                                                      jsx("span", { children: cap.label_zh }),
                                                    ],
                                                  },
                                                  `cap-${cap.capability_id}`
                                                );
                                              }),
                                            }),
                                          ],
                                        })
                                      : null,
                                  ],
                                })
                              : null,
                            jsxs("div", {
                              style: { display: "flex", gap: "8px", alignItems: "center" },
                              children: [
                                jsx("button", {
                                  type: "button",
                                  className: "oo-btn oo-btn-primary",
                                  "data-oo-submit-onboard": "true",
                                  disabled:
                                    staffBusy ||
                                    !selectedStaffRole ||
                                    (onboardKind === "agent" && regAdapters.length === 0),
                                  onClick: async () => {
                                    if (!baseUrl || !selectedStaffRole || staffBusy) return;
                                    setStaffBusy(true);
                                    setStaffNotice("");
                                    try {
                                      const cleanTags = String(onboardTags || "")
                                        .split(/[,，\s]+/)
                                        .map((s) => s.trim())
                                        .filter(Boolean)
                                        .map((s) =>
                                          ["全部", "全部业务数据", "全部业务行", "全部可见", "全局视野", "*"].includes(s)
                                            ? "*"
                                            : s
                                        );
                                      const effName =
                                        String(onboardName || "").trim() ||
                                        `${selectedStaffRole.display_label || selectedStaffRole.name}${onboardKind === "agent" ? "（数字员工）" : "专员"}`;
                                      let reqBody;
                                      if (onboardKind === "human") {
                                        const slug = `${selectedStaffRole.name.replace(/[^a-z0-9-]/gi, "-")}-${Date.now().toString(36).slice(-4)}`;
                                        reqBody = {
                                          op: "add",
                                          actor_id: `act-${slug}`,
                                          display_name: effName,
                                          role: selectedStaffRole.name,
                                          actor_kind: "human",
                                          clearance_tags: cleanTags.length > 0 ? cleanTags : ["*"],
                                        };
                                      } else {
                                        reqBody = {
                                          op: "mount",
                                          role: selectedStaffRole.name,
                                          display_name: effName,
                                          adapter_kind: onboardAdapter || regAdapters[0] || "",
                                          autonomy_mode: onboardAutonomy,
                                          auto_inbox: Boolean(onboardAutoInbox),
                                          allowed_capabilities: onboardCaps,
                                          clearance_tags: cleanTags.length > 0 ? cleanTags : ["*"],
                                        };
                                      }
                                      const resp = await fetch(`${baseUrl}/api/builder/studio/actors`, {
                                        method: "POST",
                                        headers: { "Content-Type": "application/json" },
                                        body: JSON.stringify(reqBody),
                                      });
                                      const body = await resp.json();
                                      if (!resp.ok || !body?.ok) {
                                        setStaffNotice(`🛑 ${body?.business_hint || body?.detail || "上岗失败"}`);
                                      } else {
                                        setOnboardName("");
                                        setShowOnboardForm(false);
                                        setStaffNotice(`✅ 「${effName}」已成功上岗到【${selectedStaffRole.display_label || selectedStaffRole.name}】`);
                                        try {
                                          window.dispatchEvent(new CustomEvent("oo:studio-state-changed"));
                                        } catch {}
                                        await refreshObjectView(currentActor?.actor_id || actorId);
                                      }
                                    } catch (err) {
                                      setStaffNotice(`🛑 上岗失败：${err?.message || String(err)}`);
                                    } finally {
                                      setStaffBusy(false);
                                    }
                                  },
                                  children: staffBusy ? "办理中..." : "确认上岗",
                                }),
                                jsx("button", {
                                  type: "button",
                                  className: "oo-btn",
                                  onClick: () => setShowOnboardForm(false),
                                  children: "取消",
                                }),
                              ],
                            }),
                          ],
                        })
                      : null,
                    humanStaffActors.length === 0 && mountedActors.length === 0
                      ? jsx("div", {
                          style: { color: "#64748b", fontSize: "12.5px", padding: "8px 0" },
                          children: "当前账本尚未配置岗位在岗人员或数字员工。",
                        })
                      : jsx("table", {
                          className: "oo-table",
                          "data-oo-actors-table": "true",
                          children: [
                            jsx("thead", {
                              children: jsxs("tr", {
                                children: [
                                  jsx("th", { children: "姓名 / 称谓" }),
                                  jsx("th", { children: "所属岗位" }),
                                  jsx("th", { children: "数据行范围 / 保密视野" }),
                                  jsx("th", { children: "在岗状态 / 操作" }),
                                ],
                              }),
                            }),
                            jsx("tbody", {
                              children: [
                                ...mountedActors.map((m) => {
                                  const tags = (m.clearance_tags || []).map((t) =>
                                    formatClearanceTagZh(snap, t)
                                  );
                                  const confInfo = roleConfidentialityInfo(snap, m.role);
                                  const runStatusTxt =
                                    m.status === "ONLINE" ? "🟢 在岗" : "⏸ 已暂停";
                                  const modeTxt =
                                    m.autonomy_mode === "COPILOT" ? "辅助预审" : "全权履职";
                                  const escCount = Number(m.escalated_count || 0);
                                  const handledNum = Number(m.handled_count || 0);
                                  const handledTxt =
                                    m.autonomy_mode === "COPILOT"
                                      ? `已留建议 ${handledNum} 条`
                                      : handledNum > 0 && escCount > 0
                                        ? `已办结 ${handledNum} 单 · 转人工 ${escCount} 单`
                                        : escCount > 0
                                          ? `待人工复核 ${escCount} 单`
                                          : `已办结 ${handledNum} 单`;
                                  return jsxs(
                                    "tr",
                                    {
                                      "data-oo-mounted-actor-row": m.actor_id,
                                      children: [
                                        jsxs("td", {
                                          children: [
                                            jsx("strong", { children: m.display_name || m.actor_id }),
                                            jsx("span", {
                                              className: "oo-badge oo-badge-info",
                                              style: { marginLeft: "6px", fontSize: "10.5px" },
                                              children: "🤖 数字员工",
                                            }),
                                            jsx("div", {
                                              style: { fontSize: "11px", color: "#64748b", marginTop: "2px" },
                                              children: `${modeTxt} · ${handledTxt}`,
                                            }),
                                          ],
                                        }),
                                        jsx("td", {
                                          children: jsx("span", {
                                            className: "oo-badge oo-badge-info",
                                            children: m.role_label || m.role,
                                          }),
                                        }),
                                        jsx("td", {
                                          children: jsxs("div", {
                                            style: { display: "flex", flexWrap: "wrap", gap: "4px" },
                                            children: [
                                              ...(tags.length > 0
                                                ? tags.map((tl, ti) =>
                                                    jsx(
                                                      "span",
                                                      {
                                                        className:
                                                          tl === "全部业务行" || tl === "全部可见" || tl === "全局视野"
                                                            ? "oo-badge oo-badge-ok"
                                                            : "oo-badge oo-badge-warn",
                                                        children: tl,
                                                      },
                                                      `${m.actor_id}-tg-${ti}`
                                                    )
                                                  )
                                                : [
                                                    jsx(
                                                      "span",
                                                      { style: { color: "#94a3b8", fontSize: "11.5px" }, children: "默认范围" },
                                                      `${m.actor_id}-tg-def`
                                                    ),
                                                  ]),
                                              ...(confInfo.hasMasked || m.autonomy_mode === "COPILOT"
                                                ? [renderConfBadge(confInfo, `${m.actor_id}-conf`, m.autonomy_mode === "COPILOT")].filter(Boolean)
                                                : []),
                                            ],
                                          }),
                                        }),
                                        jsxs("td", {
                                          children: [
                                            jsxs("div", {
                                              style: { display: "flex", flexWrap: "wrap", gap: "4px", alignItems: "center" },
                                              children: [
                                                jsx("span", {
                                                  className: m.status === "ONLINE" ? "oo-badge oo-badge-ok" : "oo-badge oo-badge-neutral",
                                                  children: runStatusTxt,
                                                }),
                                                jsx("button", {
                                                  type: "button",
                                                  className: "oo-btn",
                                                  "data-oo-actor-chat-btn": m.actor_id,
                                                  style: { padding: "2px 7px", fontSize: "11px" },
                                                  onClick: () => {
                                                    if (chatActorId === m.actor_id) {
                                                      setChatActorId("");
                                                    } else {
                                                      setChatActorId(m.actor_id);
                                                      loadChatHistory(m.actor_id);
                                                    }
                                                  },
                                                  children: chatActorId === m.actor_id ? "收起对话" : "💬 对话",
                                                }),
                                                jsx("button", {
                                                  type: "button",
                                                  className: "oo-btn",
                                                  "data-oo-actor-inbox-btn": m.actor_id,
                                                  disabled: staffBusy || m.status !== "ONLINE",
                                                  style: { padding: "2px 7px", fontSize: "11px" },
                                                  onClick: async () => {
                                                    if (!baseUrl || staffBusy) return;
                                                    setStaffBusy(true);
                                                    setStaffNotice("");
                                                    try {
                                                      const r = await fetch(`${baseUrl}/api/builder/studio/actors/process-inbox`, {
                                                        method: "POST",
                                                        headers: { "Content-Type": "application/json" },
                                                        body: JSON.stringify({ actor_id: m.actor_id }),
                                                      });
                                                      const b = await r.json();
                                                      setStaffNotice(
                                                        r.ok && b?.ok
                                                          ? `✅ 「${m.display_name}」已巡检收件箱（处理 ${b.processed_count || 0} 张工单）`
                                                          : `🛑 ${b?.business_hint || b?.detail || "处理待办失败"}`
                                                      );
                                                      await refreshObjectView(currentActor?.actor_id || actorId);
                                                    } catch (err) {
                                                      setStaffNotice(`🛑 ${err?.message || String(err)}`);
                                                    } finally {
                                                      setStaffBusy(false);
                                                    }
                                                  },
                                                  children: "⚡ 处理待办",
                                                }),
                                                jsx("button", {
                                                  type: "button",
                                                  className: "oo-btn",
                                                  "data-oo-actor-status-btn": m.actor_id,
                                                  disabled: staffBusy,
                                                  style: { padding: "2px 7px", fontSize: "11px" },
                                                  onClick: async () => {
                                                    if (!baseUrl || staffBusy) return;
                                                    setStaffBusy(true);
                                                    try {
                                                      const nxtOp = m.status === "ONLINE" ? "pause" : "resume";
                                                      await fetch(`${baseUrl}/api/builder/studio/actors`, {
                                                        method: "POST",
                                                        headers: { "Content-Type": "application/json" },
                                                        body: JSON.stringify({ op: nxtOp, actor_id: m.actor_id }),
                                                      });
                                                      try {
                                                        window.dispatchEvent(new CustomEvent("oo:studio-state-changed"));
                                                      } catch {}
                                                      await refreshObjectView(currentActor?.actor_id || actorId);
                                                    } finally {
                                                      setStaffBusy(false);
                                                    }
                                                  },
                                                  children: m.status === "ONLINE" ? "⏸ 暂停" : "▶ 上岗",
                                                }),
                                                jsx("button", {
                                                  type: "button",
                                                  className: "oo-btn",
                                                  "data-oo-actor-unmount-btn": m.actor_id,
                                                  disabled: staffBusy,
                                                  style: { padding: "2px 7px", fontSize: "11px", color: "#b91c1c" },
                                                  onClick: async () => {
                                                    if (!baseUrl || staffBusy) return;
                                                    setStaffBusy(true);
                                                    try {
                                                      await fetch(`${baseUrl}/api/builder/studio/actors`, {
                                                        method: "POST",
                                                        headers: { "Content-Type": "application/json" },
                                                        body: JSON.stringify({ op: "unmount", actor_id: m.actor_id }),
                                                      });
                                                      if (chatActorId === m.actor_id) setChatActorId("");
                                                      try {
                                                        window.dispatchEvent(new CustomEvent("oo:studio-state-changed"));
                                                      } catch {}
                                                      await refreshObjectView(currentActor?.actor_id || actorId);
                                                    } finally {
                                                      setStaffBusy(false);
                                                    }
                                                  },
                                                  children: "⏏ 下岗",
                                                }),
                                              ],
                                            }),
                                          ],
                                        }),
                                      ],
                                    },
                                    `mounted-row-${m.actor_id}`
                                  );
                                }),
                                ...humanStaffActors.map((a) => {
                                  const tags = (a.clearance_tags || []).map((t) =>
                                    formatClearanceTagZh(snap, t)
                                  );
                                  const confInfo = roleConfidentialityInfo(snap, a.role);
                                  const kindBadge = a.actor_kind === "agent" ? "🤖 数字员工" : "👤 人类";
                                  return jsxs(
                                    "tr",
                                    {
                                      children: [
                                        jsxs("td", {
                                          children: [
                                            jsx("strong", { children: a.display_name || a.actor_id }),
                                            jsx("span", {
                                              className: "oo-badge oo-badge-neutral",
                                              style: { marginLeft: "6px", fontSize: "10.5px" },
                                              children: kindBadge,
                                            }),
                                            a.unit_name
                                              ? jsx("span", {
                                                  style: {
                                                    marginLeft: "6px",
                                                    fontSize: "11.5px",
                                                    color: "#64748b",
                                                  },
                                                  children: a.unit_name,
                                                })
                                              : null,
                                          ],
                                        }),
                                        jsx("td", {
                                          children: jsx("span", {
                                            className: "oo-badge oo-badge-info",
                                            children: a.role_label || a.role,
                                          }),
                                        }),
                                        jsx("td", {
                                          children: jsxs("div", {
                                            style: { display: "flex", flexWrap: "wrap", gap: "4px" },
                                            children: [
                                              ...(tags.length > 0
                                                ? tags.map((tl, ti) =>
                                                    jsx(
                                                      "span",
                                                      {
                                                        className:
                                                          tl === "全部业务行" || tl === "全部可见" || tl === "全局视野"
                                                            ? "oo-badge oo-badge-ok"
                                                            : "oo-badge oo-badge-warn",
                                                        children: tl,
                                                      },
                                                      `${a.actor_id}-tg-${ti}`
                                                    )
                                                  )
                                                : [
                                                    jsx(
                                                      "span",
                                                      { style: { color: "#94a3b8", fontSize: "11.5px" }, children: "默认范围" },
                                                      `${a.actor_id}-tg-def`
                                                    ),
                                                  ]),
                                              ...(confInfo.hasMasked
                                                ? [renderConfBadge(confInfo, `${a.actor_id}-conf`)].filter(Boolean)
                                                : []),
                                            ],
                                          }),
                                        }),
                                        jsx("td", {
                                          style: { fontSize: "12px", color: "#64748b" },
                                          children: (() => {
                                            const dst = String(a.domain_status_label || "").trim();
                                            if (dst) {
                                              if (/休假|请假|离岗|停诊|停用|离职|休息|不可用/.test(dst)) {
                                                return jsx("span", {
                                                  className: "oo-badge",
                                                  style: { background: "#f1f5f9", color: "#475569", border: "1px solid #cbd5e1" },
                                                  children: `⏸ 业务状态：${dst}`,
                                                });
                                              }
                                              if (/忙碌|作业中|维修中|服务中|已满|排满/.test(dst)) {
                                                return jsx("span", {
                                                  className: "oo-badge oo-badge-warn",
                                                  children: `⏳ 业务状态：${dst}`,
                                                });
                                              }
                                              return jsx("span", {
                                                className: "oo-badge oo-badge-ok",
                                                children: `🟢 业务状态：${dst}`,
                                              });
                                            }
                                            return jsx("span", {
                                              className: "oo-badge",
                                              style: { background: "#f0fdf4", color: "#166534", border: "1px solid #bbf7d0" },
                                              children: "账号已启用",
                                            });
                                          })(),
                                        }),
                                      ],
                                    },
                                    `actor-row-${a.actor_id}`
                                  );
                                }),
                              ],
                            }),
                          ],
                        }),
                    activeChatActor
                      ? jsxs("div", {
                          "data-oo-actor-chat-drawer": "true",
                          style: {
                            padding: "12px 14px",
                            borderRadius: "10px",
                            background: "#f8fafc",
                            border: "1px solid #cbd5e1",
                            display: "flex",
                            flexDirection: "column",
                            gap: "8px",
                          },
                          children: [
                            jsxs("div", {
                              style: { display: "flex", justifyContent: "space-between", alignItems: "center" },
                              children: [
                                jsx("strong", {
                                  style: { fontSize: "13px", color: "#0f172a" },
                                  children: `💬 内部工作对话 · ${activeChatActor.display_name}（${activeChatActor.role_label}）`,
                                }),
                                jsx("button", {
                                  type: "button",
                                  className: "oo-btn",
                                  onClick: () => setChatActorId(""),
                                  children: "关闭",
                                }),
                              ],
                            }),
                            jsx("div", {
                              ref: actorChatBoxRef,
                              "data-oo-actor-chat-messages": "true",
                              style: {
                                maxHeight: chatHistory.length <= 4 ? "none" : "680px",
                                overflowY: "auto",
                                display: "flex",
                                flexDirection: "column",
                                gap: "6px",
                                padding: "10px",
                                background: "#ffffff",
                                borderRadius: "8px",
                                border: "1px solid #e2e8f0",
                              },
                              children:
                                chatHistory.length === 0 && !chatBusy
                                  ? jsx("div", {
                                      style: { fontSize: "12px", color: "#64748b", padding: "6px" },
                                      children: "可直接向该在岗数字员工下达核查、办理或统计指令。",
                                    })
                                  : [
                                      ...chatHistory.map((msg, mi) =>
                                        jsxs(
                                          "div",
                                          {
                                            style: {
                                              alignSelf: msg.role === "user" ? "flex-end" : "flex-start",
                                              maxWidth: msg.role === "user" ? "85%" : "96%",
                                              padding: "7px 10px",
                                              borderRadius: "8px",
                                              fontSize: "12.5px",
                                              lineHeight: 1.5,
                                              background: msg.role === "user" ? "#e0e7ff" : "#f1f5f9",
                                              color: "#0f172a",
                                              ...(msg.role === "user" ? { whiteSpace: "pre-wrap" } : {}),
                                            },
                                            children:
                                              msg.role === "user"
                                                ? msg.content
                                                : renderMarkdownLite(msg.content, `ac-${mi}`),
                                          },
                                          `chat-msg-${mi}`
                                        )
                                      ),
                                      chatBusy
                                        ? jsx(
                                            "div",
                                            {
                                              "data-oo-actor-chat-pending": "true",
                                              style: {
                                                alignSelf: "flex-start",
                                                maxWidth: "96%",
                                                padding: "7px 10px",
                                                borderRadius: "8px",
                                                fontSize: "12.5px",
                                                lineHeight: 1.5,
                                                background: "#f1f5f9",
                                                color: "#475569",
                                              },
                                              children: "⏳ 正在核查台账并整理回复...",
                                            },
                                            "chat-pending"
                                          )
                                        : null,
                                    ],
                            }),
                            jsxs("div", {
                              style: { display: "flex", gap: "8px" },
                              children: [
                                jsx("input", {
                                  type: "text",
                                  className: "oo-input",
                                  "data-oo-actor-chat-input": "true",
                                  style: { flex: 1 },
                                  value: chatInput,
                                  onChange: (e) => setChatInput(e.target.value),
                                  onKeyDown: (e) => {
                                    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
                                      e.preventDefault();
                                      sendActorChat();
                                    }
                                  },
                                  placeholder: `向「${activeChatActor.display_name}」发送工作指令...`,
                                }),
                                jsx("button", {
                                  type: "button",
                                  className: "oo-btn oo-btn-primary",
                                  "data-oo-actor-chat-send": "true",
                                  disabled: chatBusy || !chatInput.trim(),
                                  onClick: sendActorChat,
                                  children: chatBusy ? "处理中..." : "发送",
                                }),
                              ],
                            }),
                          ],
                        })
                      : null,
                    (snap.external_roles || []).length > 0
                      ? jsx("div", {
                          style: {
                            marginTop: "4px",
                            fontSize: "11.5px",
                            color: "#64748b",
                          },
                          children: `注：外部角色（${(snap.external_roles || [])
                            .map((r) => r.display_label || r.name)
                            .join("、")}）不设内部人员账号，可在「接待柜台」中直接对话体验。`,
                        })
                      : null,
                  ],
                });
              })()
            : activeOt
            ? jsxs("div", {
                style: { padding: "12px 14px" },
                children: [
                  isSingleFocus
                    ? singleIsolated
                      ? jsx("div", {
                          "data-oo-single-isolated": "true",
                          style: {
                            padding: "12px 14px",
                            borderRadius: "8px",
                            background: "#fef2f2",
                            border: "1px solid #fecaca",
                            color: "#991b1b",
                            fontSize: "12.5px",
                            fontWeight: 600,
                          },
                          children: `🔒 当前身份下不可见或未找到「${activeOt?.display_label || targetOt} · ${effectiveSingleOid}」（可能超出可见权限范围）。`,
                        })
                      : selectedRow
                        ? renderDossierPanel()
                        : jsx("div", {
                            style: { padding: "12px", color: "#64748b", fontSize: "12.5px" },
                            children: `正在读取「${activeOt.display_label} · ${effectiveSingleOid}」档案详情...`,
                          })
                    : jsxs(Fragment, {
                        children: [
                          // Live Search, Filter Chips & Pagination Bar
                          jsxs("div", {
                            style: {
                              display: "flex",
                              flexDirection: "column",
                              gap: "8px",
                              marginBottom: "10px",
                              padding: "9px 11px",
                              borderRadius: "9px",
                              background: "#f8fafc",
                              border: "1px solid #e2e8f0",
                            },
                            children: [
                              jsxs("div", {
                                style: {
                                  display: "flex",
                                  alignItems: "center",
                                  justifyContent: "space-between",
                                  flexWrap: "wrap",
                                  gap: "8px",
                                },
                                children: [
                                  jsxs("div", {
                                    style: {
                                      display: "flex",
                                      alignItems: "center",
                                      gap: "6px",
                                      flex: "1 1 280px",
                                      minWidth: "220px",
                                    },
                                    children: [
                                      jsx("input", {
                                        type: "text",
                                        className: "oo-input",
                                        "data-oo-objectview-search": "true",
                                        placeholder: (() => {
                                          const hintFields = (activeOt.fields || [])
                                            .filter((f) => {
                                              if (f.masked) return false;
                                              const t = String(f.type || "").toLowerCase();
                                              return !t.includes("bool") && !t.includes("int") && !t.includes("float");
                                            })
                                            .slice(0, 3)
                                            .map((f) => f.display_label || f.name);
                                          const hintStr =
                                            hintFields.length > 0 ? hintFields.join(" / ") : "编号 / 名称 / 状态";
                                          return `🔍 搜索${activeOt.display_label}（${hintStr}等关键词）...`;
                                        })(),
                                        value: searchText,
                                        onChange: (e) => {
                                          setSearchText(e.target.value);
                                          setPageOffset(0);
                                        },
                                      }),
                                      searchText
                                        ? jsx("button", {
                                            type: "button",
                                            className: "oo-btn",
                                            onClick: () => {
                                              setSearchText("");
                                              setDebouncedSearch("");
                                              setPageOffset(0);
                                            },
                                            children: "清空",
                                          })
                                        : null,
                                    ],
                                  }),
                                  jsxs("div", {
                                    style: {
                                      display: "flex",
                                      alignItems: "center",
                                      gap: "8px",
                                      flexWrap: "wrap",
                                    },
                                    children: [
                                      jsx("span", {
                                        style: { fontSize: "12px", color: "#475569", fontWeight: 600 },
                                        children:
                                          !debouncedSearch &&
                                          effectiveOffset === 0 &&
                                          !hasMore &&
                                          matchedCount === totalVisibleCount
                                            ? `共 ${totalVisibleCount} 条`
                                            : `显示 ${rangeText} / 命中 ${matchedCount} 条（共 ${totalVisibleCount} 条）`,
                                      }),
                                      jsx("button", {
                                        type: "button",
                                        className: "oo-btn",
                                        "data-oo-page-prev": "true",
                                        style: { padding: "4px 9px" },
                                        disabled: effectiveOffset <= 0,
                                        onClick: () => setPageOffset((p) => Math.max(0, p - PAGE_SIZE)),
                                        children: "上一页",
                                      }),
                                      jsx("button", {
                                        type: "button",
                                        className: "oo-btn",
                                        "data-oo-page-next": "true",
                                        style: { padding: "4px 9px" },
                                        disabled: !hasMore,
                                        onClick: () => setPageOffset((p) => p + PAGE_SIZE),
                                        children: "下一页",
                                      }),
                                      ...createActions.map((ca) =>
                                        jsx(
                                          "button",
                                          {
                                            type: "button",
                                            className: "oo-btn oo-btn-primary",
                                            "data-oo-launch-governed-action": ca.name,
                                            style: { padding: "4px 10px" },
                                            title: ca.linked_effects?.length
                                              ? `🔗 办完后同时更新：${ca.linked_effects.map(fmtLinkedEffect).join("；")}`
                                              : undefined,
                                            onClick: () =>
                                              setLaunchedAction((prev) =>
                                                prev?.actionName === ca.name && prev?.objectId === ""
                                                  ? null
                                                  : { actionName: ca.name, objectId: "" }
                                              ),
                                            children: `＋ ${ca.display_label}${ca.linked_effects?.length ? " 🔗" : ""}`,
                                          },
                                          `top-create-${ca.name}`
                                        )
                                      ),
                                    ],
                                  }),
                                ],
                              }),
                              activeFilters.length > 0
                                ? jsxs("div", {
                                    style: {
                                      display: "flex",
                                      alignItems: "center",
                                      flexWrap: "wrap",
                                      gap: "6px",
                                    },
                                    children: [
                                      jsx("span", {
                                        style: { fontSize: "11.5px", color: "#475569", fontWeight: 600 },
                                        children: "当前结构化筛选：",
                                      }),
                                      ...activeFilters.map((flt, fi) => {
                                        const fldZh = resolveFieldLabelZh(
                                          snap,
                                          flt.field,
                                          activeOt
                                        );
                                        const opZh = opLabels[flt.op || "eq"] || flt.op || "=";
                                        const rhsZh = flt.other_field
                                          ? resolveFieldLabelZh(snap, flt.other_field, activeOt)
                                          : JSON.stringify(flt.value);
                                        return jsx(
                                          "span",
                                          {
                                            className: "oo-badge oo-badge-info",
                                            children: `${fldZh} ${opZh} ${rhsZh}`,
                                          },
                                          `flt-${fi}`
                                        );
                                      }),
                                      jsx("button", {
                                        type: "button",
                                        className: "oo-btn",
                                        "data-oo-clear-filters": "true",
                                        style: { padding: "2px 8px", fontSize: "11.5px" },
                                        onClick: () => {
                                          setActiveFilters([]);
                                          setPageOffset(0);
                                        },
                                        children: "✕ 清除筛选条件",
                                      }),
                                    ],
                                  })
                                : null,
                            ],
                          }),
                          catalogState.errorMsg && isCatalogCurrentOt
                            ? jsx("div", {
                                style: {
                                  padding: "10px 12px",
                                  marginBottom: "10px",
                                  borderRadius: "8px",
                                  background: "#fef2f2",
                                  border: "1px solid #fecaca",
                                  color: "#991b1b",
                                  fontSize: "12.5px",
                                  fontWeight: 600,
                                },
                                children: `🔒 ${catalogState.errorMsg}`,
                              })
                            : totalVisibleCount === 0
                              ? jsx("div", {
                                  style: {
                                    padding: "12px",
                                    borderRadius: "8px",
                                    background: "#f8fafc",
                                    border: "1px solid #e2e8f0",
                                    color: "#64748b",
                                    fontSize: "12.5px",
                                  },
                                  children: `当前身份下暂无可见的「${activeOt.display_label}」记录（或受权限范围限制）。`,
                                })
                              : catalogItems.length === 0
                                ? jsx("div", {
                                    style: {
                                      padding: "12px",
                                      borderRadius: "8px",
                                      background: "#f8fafc",
                                      border: "1px solid #e2e8f0",
                                      color: "#64748b",
                                      fontSize: "12.5px",
                                    },
                                    children: `未检索到匹配的「${activeOt.display_label}」记录，请尝试修改关键词或清除筛选条件。`,
                                  })
                                : jsxs(Fragment, {
                                    children: [
                                      // 1) Menu / Catalog Cards Grid
                                      jsx("div", {
                                        "data-oo-objectview-catalog": "true",
                                        style: {
                                          display: "grid",
                                          gridTemplateColumns:
                                            catalogItems.length === 3 || catalogItems.length === 6
                                              ? "repeat(3, minmax(0, 1fr))"
                                              : catalogItems.length === 2 || catalogItems.length === 4
                                                ? "repeat(2, minmax(0, 1fr))"
                                                : "repeat(auto-fill, minmax(230px, 1fr))",
                                          gap: "8px",
                                          marginBottom: "12px",
                                        },
                                        children: catalogItems.map((row) => {
                                          const rid = String(row[pkName] ?? "");
                                          const isSel = rid === String(selectedOid);
                                          const nonPkFields = (activeOt.fields || []).filter(
                                            (f) => f.name !== pkName && !f.is_status_field
                                          );
                                          const titleField =
                                            nonPkFields.find(
                                              (f) =>
                                                (f.type === "string" || f.type === "str") &&
                                                !f.link_target &&
                                                !f.masked
                                            ) || nonPkFields[0];
                                          const nonEmptyOthers = nonPkFields.filter((f) => {
                                            if (f === titleField) return false;
                                            const v = row[f.name];
                                            return v !== null && v !== undefined && v !== "";
                                          });
                                          const linkPreviewFields = nonEmptyOthers
                                            .filter((f) => Boolean(f.link_target))
                                            .slice(0, 2);
                                          const scalarAll = nonEmptyOthers.filter(
                                            (f) => !f.link_target
                                          );
                                          const scalarNonZero = scalarAll.filter(
                                            (f) => row[f.name] !== 0 && row[f.name] !== false
                                          );
                                          const scalarPreviewFields =
                                            scalarNonZero.length > 0 || linkPreviewFields.length > 0
                                              ? scalarNonZero
                                              : scalarAll;
                                          const previewFields = [
                                            ...linkPreviewFields,
                                            ...scalarPreviewFields,
                                          ].slice(0, linkPreviewFields.length > 0 ? 3 : 2);
                                          const rowSt = activeOt.status_field ? row[curStField] : null;

                                          return jsxs(
                                            "button",
                                            {
                                              type: "button",
                                              "data-oo-catalog-item": rid,
                                              onClick: () => {
                                                setSelectedOid(rid);
                                                setLaunchedAction(null);
                                              },
                                              style: {
                                                textAlign: "left",
                                                padding: "9px 11px",
                                                borderRadius: "9px",
                                                border: isSel
                                                  ? "1.5px solid #2563eb"
                                                  : "1px solid #e2e8f0",
                                                background: isSel ? "#eff6ff" : "#ffffff",
                                                cursor: "pointer",
                                                display: "flex",
                                                flexDirection: "column",
                                                gap: "4px",
                                              },
                                              children: [
                                                jsxs("div", {
                                                  style: {
                                                    display: "flex",
                                                    alignItems: "center",
                                                    justifyContent: "space-between",
                                                    gap: "6px",
                                                  },
                                                  children: [
                                                    jsx("span", {
                                                      style: {
                                                        fontSize: "13px",
                                                        fontWeight: 700,
                                                        color: "#0f172a",
                                                      },
                                                      children: titleField
                                                        ? String(row[titleField.name] || rid)
                                                        : rid,
                                                    }),
                                                    rowSt
                                                      ? jsx("span", {
                                                          className: statusBadgeClass(
                                                            activeOt,
                                                            rowSt,
                                                            fmtSt(rowSt)
                                                          ),
                                                          children: fmtSt(rowSt),
                                                        })
                                                      : null,
                                                  ],
                                                }),
                                                jsx("div", {
                                                  style: {
                                                    fontSize: "11px",
                                                    color: "#64748b",
                                                    fontFamily: "monospace",
                                                  },
                                                  children: rid,
                                                }),
                                                previewFields.length > 0
                                                  ? jsx("div", {
                                                      style: {
                                                        display: "flex",
                                                        flexDirection: "column",
                                                        gap: "2px",
                                                        fontSize: "11.5px",
                                                        color: "#475569",
                                                        minWidth: 0,
                                                      },
                                                      children: previewFields.map((pf) => {
                                                        const isMasked =
                                                          pf.masked &&
                                                          currentActor &&
                                                          currentActor.role !== "admin" &&
                                                          !(pf.masked_allowed_roles || []).includes(
                                                            currentActor.role
                                                          );
                                                        const rawPv = row[pf.name];
                                                        const dispPv =
                                                          rawPv === null || rawPv === undefined || rawPv === ""
                                                            ? "—"
                                                            : typeof rawPv === "boolean"
                                                              ? rawPv
                                                                ? "是"
                                                                : "否"
                                                              : pf.link_target
                                                                ? resolveLinkedRecordLabel(
                                                                    snap,
                                                                  pf.link_target,
                                                                  String(rawPv),
                                                                  currentActor
                                                                )
                                                              : String(rawPv);
                                                        return jsx(
                                                          "div",
                                                          {
                                                            style: {
                                                              whiteSpace: "nowrap",
                                                              overflow: "hidden",
                                                              textOverflow: "ellipsis",
                                                            },
                                                            children: `${pf.display_label || pf.name}：${
                                                              isMasked ? "🔒 仅授权可见" : dispPv
                                                            }`,
                                                          },
                                                          `pf-${rid}-${pf.name}`
                                                        );
                                                      }),
                                                    })
                                                  : null,
                                              ],
                                            },
                                            rid
                                          );
                                        }),
                                      }),
                                      // 2) Selected Instance Read-Only Dossier (hide old record while creating a brand-new one!)
                                      launchedAction && !launchedAction.committed && !launchedAction.objectId
                                        ? null
                                        : renderDossierPanel(),
                                    ],
                                  }),
                        ],
                      }),
                  launchedAction
                    ? jsxs("div", {
                        "data-oo-embedded-workbench": "true",
                        style: { marginTop: "12px" },
                        children: [
                          jsxs("div", {
                            style: {
                              display: "flex",
                              justifyContent: "space-between",
                              alignItems: "center",
                              marginBottom: "6px",
                            },
                            children: [
                              jsx("span", {
                                style: {
                                  fontSize: "12px",
                                  fontWeight: 700,
                                  color: launchedAction.committed ? "#15803d" : "#1e40af",
                                },
                                children: launchedAction.committed
                                  ? "✅ 本项已办理完成（上方数据已实时刷新）："
                                  : "👇 请核对或填写下方办理信息（提交后上方数据将实时刷新）：",
                              }),
                              jsx("button", {
                                type: "button",
                                className: "oo-btn",
                                onClick: () => setLaunchedAction(null),
                                children: launchedAction.committed ? "✕ 关闭回执" : "✕ 收起办理表单",
                              }),
                            ],
                          }),
                          jsx(
                            OoInlineCounterWorkbench,
                            {
                              embedded: true,
                              initialData: {
                                base_url: baseUrl,
                                selected_actor_id: currentActor?.actor_id || actorId,
                                selected_action: launchedAction.actionName,
                                locked_single_action: true,
                                prefill_params:
                                  launchedAction.objectId && activeOt
                                    ? { [activeOt.primary_key]: launchedAction.objectId }
                                    : {},
                                studio_snapshot: snap,
                              },
                              onActionCommitted: (commitRes) => {
                                const createdHit =
                                  (commitRes?.created || []).find(
                                    (c) => c && c.object_type === activeOt?.name && c.object_id
                                  ) ||
                                  (commitRes?.created || []).find((c) => c && c.object_id);
                                if (createdHit?.object_id) {
                                  const newId = String(createdHit.object_id);
                                  pendingCreatedOidRef.current = newId;
                                  setSelectedOid(newId);
                                }
                                setLaunchedAction((prev) =>
                                  prev ? { ...prev, committed: true } : prev
                                );
                                refreshObjectView(currentActor?.actor_id || actorId);
                              },
                              onInstanceSwitched: () =>
                                refreshObjectView(currentActor?.actor_id || actorId),
                              onSwitchActor: (nextAid) => {
                                setSelectedExternalRole("");
                                setActorChangedByUser(true);
                                setActorId(nextAid);
                                refreshObjectView(nextAid);
                              },
                              onSwitchAction: (nextActName) => {
                                setLaunchedAction((prev) =>
                                  prev ? { ...prev, actionName: nextActName, committed: false } : prev
                                );
                              },
                            },
                            String(launchedAction.objectId || "__create__")
                          ),
                        ],
                      })
                    : null,
                ],
              })
            : null,
                ],
              }),
        ],
      });
    }

    function OoInlineSimtestCard({ data }) {
      const verdict = data?.overall_verdict || "PASS";
      const cov = data?.coverage || {};
      const dims = cov.dimensions || [];
      return jsxs("div", {
        className: "oo-inline-card",
        "data-oo-simtest-card": verdict,
        children: [
          jsxs("div", {
            className: "oo-card-head",
            children: [
              jsxs("div", {
                className: "oo-card-title-group",
                children: [
                  jsx("span", {
                    className: "oo-card-title",
                    children: "🧪 全角色覆盖仿真验收报告",
                  }),
                  jsx("span", {
                    className:
                      verdict === "PASS"
                        ? "oo-badge oo-badge-ok"
                        : verdict === "WARN"
                          ? "oo-badge oo-badge-warn"
                          : "oo-badge oo-badge-err",
                    children: `综合结论：${verdict}`,
                  }),
                  jsx("span", {
                    className: "oo-badge oo-badge-info",
                    children: `总覆盖率：${cov.coverage_pct ?? 0}% (${cov.covered_count ?? 0}/${cov.total_count ?? 0})`,
                  }),
                ],
              }),
            ],
          }),
          dims.length > 0
            ? jsx("div", {
                style: {
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))",
                  gap: "8px",
                  padding: "12px 14px",
                },
                children: dims.map((d) =>
                  jsxs(
                    "div",
                    {
                      style: {
                        padding: "8px 10px",
                        border: "1px solid #e2e8f0",
                        borderRadius: "8px",
                        background: "#f8fafc",
                      },
                      children: [
                        jsx("div", {
                          style: { fontSize: "11.5px", color: "#475569", fontWeight: 600 },
                          children: d.title_zh || d.dimension_id,
                        }),
                        jsx("div", {
                          style: { fontSize: "15px", fontWeight: 700, color: "#0f172a", marginTop: "2px" },
                          children: `${d.coverage_pct}% (${d.covered_count}/${d.total_count})`,
                        }),
                      ],
                    },
                    d.dimension_id
                  )
                ),
              })
            : null,
        ],
      });
    }

    const ReactComponentBase = react.Component || function () {};
    class OoCardErrorBoundary extends ReactComponentBase {
      constructor(props) {
        super(props);
        this.state = { error: null };
      }

      static getDerivedStateFromError(error) {
        return { error };
      }

      componentDidCatch(error, info) {
        console.error("[oo-card-error]", error, info);
      }

      componentDidUpdate(prevProps) {
        if (prevProps.resetKey !== this.props.resetKey && this.state.error) {
          this.setState({ error: null });
        }
      }

      render() {
        if (!this.state.error) {
          return this.props.children;
        }
        const msg = String(this.state.error?.message || this.state.error || "未知渲染错误");
        const isInline = Boolean(this.props.inline);
        return jsxs("div", {
          "data-oo-card-error": "true",
          className: isInline ? undefined : "oo-inline-card",
          style: isInline
            ? {
                margin: "12px",
                padding: "14px 16px",
                borderRadius: "10px",
                border: "1px solid #fecaca",
                background: "#fef2f2",
                color: "#991b1b",
              }
            : {
                padding: "14px 16px",
                borderColor: "#fecaca",
                background: "#fef2f2",
                color: "#991b1b",
              },
          children: [
            jsxs("div", {
              style: { display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px" },
              children: [
                jsx("strong", {
                  style: { fontSize: "13px" },
                  children: `⚠️ ${this.props.titleZh || "视图渲染遇到异常"}`,
                }),
                jsx("button", {
                  type: "button",
                  className: "oo-btn",
                  onClick: () => this.setState({ error: null }),
                  children: "重新渲染",
                }),
              ],
            }),
            jsx("div", {
              style: { marginTop: "6px", fontSize: "12px", color: "#7f1d1d", wordBreak: "break-word" },
              children: msg,
            }),
          ],
        });
      }
    }

    function OoCounterChatNode({ node }) {
      const payload = node?.data;
      if (!payload || typeof payload !== "object") return null;
      const { toolName, result } = payload;
      if (!result || result.ok !== true) return null;

      let cardEl = null;
      if (toolName === `${MCP_PREFIX}builder_present_view`) {
        if (result.card_type === "oo_reception_counter" || result.view_kind === "reception_counter") {
          cardEl = jsx(OoInlineReceptionCounterCard, { data: result });
        } else if (result.card_type === "oo_object_view" || result.view_kind === "object_view") {
          cardEl = jsx(OoInlineObjectViewCard, { data: result });
        } else {
          cardEl = jsx(OoInlineDiagramCard, { data: result });
        }
      } else if (toolName === `${MCP_PREFIX}builder_roleplay`) {
        if (result.mode === "open_form") {
          cardEl = jsx(OoInlineObjectViewCard, {
            data: {
              ...result,
              initial_section: "actions",
            },
          });
        } else {
          // Keep internal Builder self-test roleplay receipts folded in the process bar instead of flooding chat
          return null;
        }
      } else if (toolName === `${MCP_PREFIX}builder_simtest_run`) {
        cardEl = jsx(OoInlineSimtestCard, { data: result });
      }
      if (!cardEl) return null;
      const cardTitle =
        result.view_kind === "reception_counter"
          ? "接待柜台视图渲染遇到异常"
          : result.view_kind === "object_view"
            ? "业务台账视图渲染遇到异常"
            : "业务蓝图视图渲染遇到异常";
      return jsx(OoCardErrorBoundary, {
        titleZh: cardTitle,
        resetKey: `${toolName}:${result.model_id || ""}:${result.view_kind || ""}`,
        children: cardEl,
      });
    }

    // Compact Chinese process row inside "Completed in Xs" fold
    function OoProcessToolRow({ toolName, block }) {
      const rawName = toolName.startsWith(MCP_PREFIX)
        ? toolName.slice(MCP_PREFIX.length)
        : toolName;
      const labelZh = TOOL_LABELS_ZH[rawName] || rawName;
      const done = Boolean(block && "kind" in block);
      const isErr = done && Boolean(block.isError);
      const resJson = done ? extractToolResultJson(block.content) : null;

      let detail = "";
      if (!done) {
        detail = "正在执行...";
      } else if (isErr || (resJson && resJson.ok === false)) {
        detail = resJson?.business_hint || "未满足办理条件，已拦截";
      } else if (resJson) {
        if (rawName === "builder_create_ontology" || rawName === "builder_switch_ontology") {
          detail = `${resJson.title_zh || ""} (${resJson.model_id || ""})`;
        } else if (rawName === "builder_manage_instances") {
          detail = `当前实例账本：${resJson.active_instance?.title_zh || resJson.active_instance_id || ""} (${resJson.active_instance_id || ""})`;
        } else if (rawName === "builder_migrate_m0") {
          detail = `${resJson.dry_run ? "预演" : "已完成"} M0 原子迁移（扫描 ${resJson.scanned_records ?? 0} 条 · 更新 ${resJson.updated_records ?? 0} 条）`;
        } else if (rawName === "builder_apply_batch") {
          detail = `一次性应用 ${resJson.applied_count || 0} 项变更（${resJson.object_type_count ?? 0} 个业务对象 · ${resJson.action_count ?? 0} 项动作）`;
        } else if (rawName === "builder_apply_op") {
          detail =
            resJson.applied?.summary ||
            (resJson.applied?.op === "remove_action" && resJson.applied?.action_name
              ? `移除业务动作 ${resJson.applied.action_name}`
              : "");
        } else if (rawName === "builder_query_objects") {
          detail = `检索「${resJson.display_label || resJson.object_type || ""}」命中 ${resJson.matched_count ?? 0} / 共 ${resJson.total_visible ?? 0} 条可见记录`;
        } else if (rawName === "builder_present_view") {
          detail =
            resJson.view_kind === "reception_counter"
              ? `已投出「接待柜台」${resJson.caption_zh ? `（${resJson.caption_zh}）` : ""}`
              : resJson.view_kind === "object_view"
                ? `已投出「业务台账」${resJson.caption_zh ? `（${resJson.caption_zh}）` : ""}`
                : `已投出「业务蓝图」${resJson.caption_zh ? `（${resJson.caption_zh}）` : ""}`;
        } else if (rawName === "builder_roleplay") {
          detail =
            resJson.mode === "open_form"
              ? "已投出「业务台账 · 执行动作」"
              : resJson.accepted
                ? "执行通过"
                : resJson.business_hint || "未满足办理条件，已拦截";
        } else if (rawName === "builder_simtest_run") {
          detail = `${resJson.overall_verdict || "PASS"} · 覆盖率 ${resJson.coverage?.coverage_pct ?? 0}%`;
        }
      }

      return jsxs("div", {
        className: "oo-proc-row",
        children: [
          jsx("span", { children: isErr ? "⚠️" : done ? "✓" : "⋯" }),
          jsx("span", { className: "oo-proc-title", children: labelZh }),
          detail ? jsx("span", { children: `· ${detail}` }) : null,
        ],
      });
    }

    const ooCounterEventDefinition = {
      kind: "oo-counter-card",
      target: "chat",
      match: (event) => {
        if (event.type === "tool/call") {
          const name = String(event.data?.name || "");
          if (!TURN_CARD_TOOLS.has(name)) return null;
          return {
            id: `oo-card:${String(event.data.callId)}`,
            role: "start",
          };
        }
        if (event.type === "tool/result" && (!("surfaceOp" in event) || event.surfaceOp === "append")) {
          const callId = event.data?.message?.source?.callId;
          if (callId === undefined || callId === null) return null;
          return {
            id: `oo-card:${String(callId)}`,
            role: "update",
          };
        }
        return null;
      },
      start: (_context, match) => {
        if (match.event.type !== "tool/call") {
          return { toolName: "", callSeq: match.event.seq, resultSeq: null, settled: null };
        }
        return {
          toolName: String(match.event.data.name || ""),
          callSeq: match.event.seq,
          resultSeq: null,
          settled: null,
        };
      },
      update: (context, match) => {
        const prev = context.state || { toolName: "", callSeq: 0, resultSeq: null, settled: null };
        if (match.event.type === "tool/call") {
          return {
            ...prev,
            toolName: String(match.event.data.name || prev.toolName),
            callSeq: match.event.seq,
          };
        }
        if (match.event.type === "tool/result") {
          if (!prev.toolName || !TURN_CARD_TOOLS.has(prev.toolName)) return prev;
          const msg = match.event.data?.message;
          if (!msg || msg.isError === true) return prev;
          const parsed = extractToolResultJson(msg.content);
          if (!parsed || parsed.ok !== true) return prev;
          if (prev.toolName === `${MCP_PREFIX}builder_roleplay` && parsed.mode !== "open_form") {
            return prev;
          }
          return {
            ...prev,
            resultSeq: match.event.seq,
            settled: {
              toolName: prev.toolName,
              result: parsed,
            },
          };
        }
        return prev;
      },
      buildViewNode: (context) => {
        const st = context.state;
        if (!st || !st.settled) return null;
        const location =
          context.start?.location ?? context.matches[0]?.location ?? { kind: "unresolved" };
        return {
          key: context.key,
          kind: "oo-counter-card",
          id: context.id,
          target: "chat",
          anchorSeq: (st.resultSeq ?? st.callSeq ?? 0) + 0.01,
          location,
          visibility: "visible",
          groupTree: "turn",
          data: st.settled,
        };
      },
    };

    const inject = ["slots", "uiConversation"];

    function apply(ctx) {
      ctx.effect(() => installStyles(), "dsh-openontology-builder:styles");

      ctx.effect(
        () => ctx.uiConversation.events.register(ooCounterEventDefinition),
        "dsh-openontology-builder:turn-events"
      );

      ctx.effect(
        () =>
          ctx.slots.inject("conversation.chat.node", () =>
            ctx.slots.register(
              {
                name: "conversation.chat.node",
                key: "oo-counter-card",
              },
              OoCounterChatNode
            )
          ),
        "dsh-openontology-builder:turn-node"
      );

      ctx.effect(
        () =>
          ctx.slots.inject("tool.call.toolview", function* () {
            for (const rawName of ALL_OO_TOOLS) {
              yield ctx.slots.register(
                {
                  name: "tool.call.toolview",
                  key: `${MCP_PREFIX}${rawName}`,
                },
                OoProcessToolRow
              );
            }
          }),
        "dsh-openontology-builder:toolviews"
      );
    }

    exports.inject = inject;
    exports.apply = apply;
    return module.exports;
  },
});
