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
  opacity: 0.55;
  cursor: default;
}
.oo-svg-wrap {
  position: relative;
  background: radial-gradient(#e2e8f0 1px, transparent 1px) 0 0 / 18px 18px #fcfdff;
  min-height: 260px;
  max-height: 440px;
  overflow: auto;
  border-bottom: 1px solid #f1f5f9;
}
.oo-svg-wrap[data-fullscreen="true"] {
  max-height: calc(90vh - 110px);
  min-height: 420px;
}
.oo-zoom-bar {
  position: sticky;
  bottom: 8px;
  left: 8px;
  display: inline-flex;
  gap: 4px;
  padding: 3px;
  margin: 6px 8px;
  background: rgba(255, 255, 255, 0.92);
  border: 1px solid #e2e8f0;
  border-radius: 8px;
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
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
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
  background: rgba(15, 23, 42, 0.55);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
}
.oo-modal-box {
  width: min(1160px, 96vw);
  max-height: 92vh;
  background: #ffffff;
  border-radius: 14px;
  overflow: auto;
  box-shadow: 0 20px 50px rgba(15, 23, 42, 0.25);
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
      if (raw === "*") return "全局视野";
      const colonIdx = raw.indexOf(":");
      if (colonIdx > 0) {
        const dim = raw.slice(0, colonIdx);
        const val = raw.slice(colonIdx + 1);
        return `${resolveFieldLabelZh(snap, dim)}:${val}`;
      }
      return resolveFieldLabelZh(snap, raw);
    }

    function formatMaskedBadgeText(val) {
      if (typeof val === "string" && val && val !== "***") {
        return `🔒 已脱敏 (${val})`;
      }
      return "🔒 已脱敏";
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

      let bypassCount = 0;
      let maxEdgePillW = 84;
      for (const lnk of links || []) {
        const src = lnk.source;
        const dst = lnk.target;
        if (!byName[src] || !byName[dst] || src === dst) continue;
        const lbl = String(lnk.display_label || lnk.field || "");
        const pw = Math.max(52, measureSvgTextPx(lbl, 11) + 22);
        if (pw > maxEdgePillW) maxEdgePillW = pw;
        if (Math.abs(layer[src] - layer[dst]) >= 2) {
          bypassCount += 1;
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

      const topBypassCount = Math.ceil(bypassCount / 2);
      const botBypassCount = Math.floor(bypassCount / 2);
      const headerBottom = numCols >= 2 ? 34 : 8;
      const topBypassStartY = headerBottom + 20;
      const minNodeTop =
        topBypassCount > 0
          ? topBypassStartY + (topBypassCount - 1) * 28 + 24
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
      const botBypassStartY = maxNodeBottom + 26;
      const height = Math.max(
        250,
        botBypassCount > 0
          ? botBypassStartY + (botBypassCount - 1) * 28 + 26
          : maxNodeBottom + 28
      );
      return {
        nodes: list,
        coords,
        layer,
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
        width,
        height: baseHeight,
        numCols,
        boxW = 176,
        boxH = 58,
        topBypassStartY = 54,
        botBypassStartY = 220,
      } = useMemo(
        () => computeLayeredDomainLayout(snapshot?.object_types, snapshot?.links),
        [snapshot]
      );
      if (nodes.length === 0) {
        return jsx("div", {
          style: { padding: "24px", color: "#64748b", textAlign: "center" },
          children: "当前世界模型暂无领域对象，直接用自然语言告诉 Builder 即可创建。",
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
        for (const nm of Object.keys(coords)) {
          const cIdx = layer[nm];
          if (seenCols[cIdx] === undefined) seenCols[cIdx] = coords[nm].x;
        }
        Object.keys(seenCols)
          .map(Number)
          .sort((a, b) => a - b)
          .forEach((cIdx) => {
            const cx = seenCols[cIdx];
            const lbl =
              cIdx === 0
                ? "基础主体层"
                : cIdx === numCols - 1 && numCols >= 3
                  ? "衍生与履约层"
                  : numCols <= 3
                    ? "核心领域层"
                    : `核心领域层 ${cIdx}`;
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

      const pairCount = {};
      let bypassSeq = 0;
      let maxRenderedBottom = baseHeight;
      const edgeEls = [];
      (snapshot?.links || []).forEach((lnk, idx) => {
        const src = lnk.source;
        const dst = lnk.target;
        if (!coords[src] || !coords[dst] || src === dst) return;
        const u = dst;
        const v = src;
        const p1 = coords[u];
        const p2 = coords[v];
        const colSpan = Math.abs((layer[v] ?? 0) - (layer[u] ?? 0));
        const pKey = u < v ? `${u}:${v}` : `${v}:${u}`;
        const k = pairCount[pKey] || 0;
        pairCount[pKey] = k + 1;
        const lbl = String(lnk.display_label || lnk.field || "");
        const pillW = Math.max(52, measureSvgTextPx(lbl, 11) + 22);
        const pillH = 21;

        let dAttr = "";
        let lx = 0;
        let ly = 0;

        if (colSpan >= 2) {
          // Route cross-column edges via clean top/bottom bypass lanes above/below intermediate columns!
          const sign = p2.x >= p1.x ? 1 : -1;
          const useTop = bypassSeq % 2 === 0;
          const laneIdx = Math.floor(bypassSeq / 2);
          bypassSeq += 1;
          const rawLaneY = useTop
            ? topBypassStartY + laneIdx * 28
            : botBypassStartY + laneIdx * 28;
          lx = (p1.x + p2.x) / 2;
          ly = lbl ? placeFreePill(lx, rawLaneY, pillW, pillH) : rawLaneY;
          const sy = useTop ? p1.y - boxH / 2 : p1.y + boxH / 2;
          const ey = useTop ? p2.y - boxH / 2 - 2 : p2.y + boxH / 2 + 2;
          const sx = p1.x + sign * Math.min(boxW / 2 - 16, 48);
          const ex = p2.x - sign * Math.min(boxW / 2 - 16, 48);
          const ctrlY = useTop ? Math.min(sy - 24, ly - 6) : Math.max(sy + 24, ly + 6);
          dAttr = `M ${sx} ${sy} C ${sx + sign * 42} ${ctrlY}, ${ex - sign * 42} ${ctrlY}, ${ex} ${ey}`;
        } else if (Math.abs(p2.x - p1.x) > 36) {
          const sign = p2.x > p1.x ? 1 : -1;
          const yOff = k > 0 ? (k % 2 === 1 ? -1 : 1) * Math.ceil(k / 2) * 16 : 0;
          const sx = p1.x + sign * (boxW / 2);
          const sy = p1.y + yOff;
          const ex = p2.x - sign * (boxW / 2 + 4);
          const ey = p2.y + yOff;
          lx = (sx + ex) / 2;
          const idealLy = (sy + ey) / 2 - 8;
          ly = lbl ? placeFreePill(lx, idealLy, pillW, pillH) : idealLy;
          const bend = Math.max(44, Math.abs(ex - sx) * 0.42);
          dAttr = `M ${sx} ${sy} C ${sx + sign * bend} ${sy}, ${ex - sign * bend} ${ey}, ${ex} ${ey}`;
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
              children: [
                jsx("path", {
                  d: dAttr,
                  fill: "none",
                  stroke: active ? "#2563eb" : "#94a3b8",
                  strokeWidth: active ? 2 : 1.6,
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
                          fill: "#ffffff",
                          fillOpacity: 0.96,
                          stroke: "#cbd5e1",
                        }),
                        jsx("text", {
                          x: lx,
                          y: ly + 3.8,
                          textAnchor: "middle",
                          fontSize: "11",
                          fontWeight: "600",
                          fill: "#334155",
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
        const fldCnt = (ot.fields || []).length;
        const sub = stCnt >= 2 ? `状态机对象 · ${stCnt}阶段 · ${fldCnt}项属性` : `基础实体 · ${fldCnt}项属性`;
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
        style: { display: "block", minWidth: "100%" },
        role: "img",
        "aria-label": "领域对象关系图",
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
    }) {
      const trans = ot?.transitions || {};
      const inits = new Set(ot?.initial_statuses || []);
      const terms = new Set(ot?.terminal_statuses || []);
      const states = [];
      for (const s of ot?.initial_statuses || []) {
        if (!states.includes(s)) states.push(s);
      }
      for (const [src, dsts] of Object.entries(trans)) {
        if (!states.includes(src)) states.push(src);
        for (const dst of dsts || []) {
          if (!states.includes(dst)) states.push(dst);
        }
      }
      if (states.length === 0) {
        return jsx("div", {
          style: { padding: "18px", color: "#64748b" },
          children: `领域对象「${ot?.display_label || ""}」未声明生命周期状态机。`,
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
      // Also include raw FSM edges that don't have an explicit transition action yet
      for (const [src, dsts] of Object.entries(trans)) {
        for (const dst of dsts || []) {
          const k = `${src}=>${dst}`;
          if (!pairGroups[k]) {
            pairGroups[k] = [{ name: "", display_label: "状态流转", allowed_role_labels: [], guards: [] }];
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
        const rolesTxt = (act.allowed_role_labels || [])
          .filter((r) => r !== "系统管理员")
          .slice(0, 2)
          .join("/");
        const guardsArr = act.guards || [];
        const guardTxt = guardsArr
          .slice(0, 1)
          .map((g) => {
            const raw = String(g.summary_zh || g.kind || "");
            const short = raw.length > 10 ? `${raw.slice(0, 10)}…` : raw;
            return `🔒${short}${guardsArr.length > 1 ? `+${guardsArr.length - 1}` : ""}`;
          })
          .join(" ");
        const fullGuardTxt = guardsArr.map((g) => `🔒${g.summary_zh || g.kind}`).join("；");
        const linkEffTxt = act.linked_effects?.length ? "🔗联动" : "";
        const fullLinkTxt = (act.linked_effects || []).map(fmtLinkedEffect).join("；");
        const badgeText = [act.display_label, rolesTxt, guardTxt, linkEffTxt]
          .filter(Boolean)
          .join(" · ");
        const fullTitle = [act.display_label, rolesTxt, fullGuardTxt, fullLinkTxt]
          .filter(Boolean)
          .join(" · ");
        const pillW = Math.max(72, measureSvgTextPx(badgeText, 11) + 24);
        return { badgeText, fullTitle, pillW };
      };

      const maxParallel = Math.max(1, ...Object.values(pairGroups).map((g) => g.length));
      let skipUpCount = 0;
      let skipDownCount = 0;
      const adjMaxPillWBySrcIdx = {};
      let maxAdjPillW = 0;
      const skipEdgesMeta = [];

      Object.entries(pairGroups).forEach(([pairKey, groupList]) => {
        const [src, dst] = pairKey.split("=>");
        const sIdx = stateIdxMap[src];
        const dIdx = stateIdxMap[dst];
        if (sIdx === undefined || dIdx === undefined) return;
        const groupMaxW = Math.max(...groupList.map((a) => formatEdgeBadge(a).pillW));
        if (dIdx === sIdx + 1) {
          adjMaxPillWBySrcIdx[sIdx] = Math.max(adjMaxPillWBySrcIdx[sIdx] || 0, groupMaxW);
          if (groupMaxW > maxAdjPillW) maxAdjPillW = groupMaxW;
        } else {
          skipEdgesMeta.push({ sIdx, dIdx, groupMaxW });
          if (dIdx >= sIdx) skipUpCount += groupList.length;
          else skipDownCount += groupList.length;
        }
      });

      const maxNodeW = Math.max(104, ...Object.values(stateHalfWMap).map((hw) => hw * 2));
      let stepX = Math.max(244, maxNodeW + 132, maxAdjPillW + 42);
      for (let i = 0; i < states.length - 2; i++) {
        const w1 = adjMaxPillWBySrcIdx[i] || 0;
        const w2 = adjMaxPillWBySrcIdx[i + 1] || 0;
        if (w1 > 0 && w2 > 0) {
          stepX = Math.max(stepX, Math.ceil((w1 + w2) / 2 + 34));
        }
      }
      for (const sm of skipEdgesMeta) {
        const span = Math.max(1, Math.abs(sm.dIdx - sm.sIdx));
        stepX = Math.max(stepX, Math.ceil((sm.groupMaxW + 40) / span));
      }

      const firstHalfW = states[0] ? stateHalfWMap[states[0]] : 52;
      const lastHalfW = states[states.length - 1] ? stateHalfWMap[states[states.length - 1]] : 52;
      const createLabelW =
        createActs.length > 0
          ? measureSvgTextPx(`✦ ${createActs[0].display_label || ""}`, 11) + 28
          : 0;
      const firstEdgeHalfOverhang = Math.max(
        0,
        Math.ceil(((adjMaxPillWBySrcIdx[0] || 0) - stepX) / 2)
      );
      const lastEdgeHalfOverhang = Math.max(
        0,
        Math.ceil(((adjMaxPillWBySrcIdx[states.length - 2] || 0) - stepX) / 2)
      );
      const startX =
        createActs.length > 0
          ? Math.max(168, createLabelW + firstHalfW + 34, firstHalfW + 28 + firstEdgeHalfOverhang)
          : Math.max(96, firstHalfW + 28 + firstEdgeHalfOverhang);
      const rightPad = Math.max(118, lastHalfW + 28 + lastEdgeHalfOverhang);
      const baseW = Math.max(620, startX + (states.length - 1) * stepX + rightPad);

      const maxUpperAdjTier = Math.floor((maxParallel - 1) / 2);
      const maxLowerAdjTier = maxParallel >= 2 ? Math.floor((maxParallel - 2) / 2) : -1;
      const maxUpperAdjOffset = 37 + maxUpperAdjTier * 32;
      const maxLowerAdjOffset = maxLowerAdjTier >= 0 ? 37 + maxLowerAdjTier * 32 : 19;
      const skipUpBaseOffset = maxUpperAdjOffset + 32;
      const skipDownBaseOffset = maxLowerAdjTier >= 0 ? maxLowerAdjOffset + 32 : 44;

      const maxTopOffset =
        skipUpCount > 0 ? skipUpBaseOffset + (skipUpCount - 1) * 32 : maxUpperAdjOffset;
      const maxBotOffset =
        skipDownCount > 0 ? skipDownBaseOffset + (skipDownCount - 1) * 32 : maxLowerAdjOffset;

      const midY = Math.max(94, maxTopOffset + 28);
      const svgH = Math.max(182, midY + maxBotOffset + 28);
      const pos = {};
      states.forEach((st, idx) => {
        pos[st] = { x: startX + idx * stepX, y: midY };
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
                  x1: 26,
                  y1: p0.y,
                  x2: p0.x - firstHalfW - 4,
                  y2: p0.y,
                  stroke: "#16a34a",
                  strokeWidth: 2,
                  markerEnd: "url(#oo-fsm-green)",
                }),
                jsx("circle", { cx: 22, cy: p0.y, r: 5, fill: "#16a34a" }),
                jsx("text", {
                  x: (26 + p0.x - firstHalfW - 4) / 2,
                  y: p0.y - 22,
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
      Object.entries(pairGroups).forEach(([pairKey, groupList]) => {
        const [src, dst] = pairKey.split("=>");
        const p1 = pos[src];
        const p2 = pos[dst];
        if (!p1 || !p2) return;
        const hw1 = stateHalfWMap[src] || 52;
        const hw2 = stateHalfWMap[dst] || 52;
        const isAdjacentForward = p2.x > p1.x && p2.x - p1.x <= stepX + 6;
        groupList.forEach((act, gIdx) => {
          const total = groupList.length;
          const isSel = act.name && selectedAction === act.name;
          const { badgeText, fullTitle, pillW } = formatEdgeBadge(act);
          const pillH = 21;
          let pathD = "";
          let labelX = (p1.x + p2.x) / 2;
          let labelY = p1.y - 37;

          if (total === 1 && isAdjacentForward) {
            pathD = `M ${p1.x + hw1 + 2} ${p1.y} L ${p2.x - hw2 - 5} ${p2.y}`;
            labelY = p1.y - 37;
          } else if (isAdjacentForward) {
            const isUpper = gIdx % 2 === 0;
            const tier = Math.floor(gIdx / 2);
            const dir = isUpper ? -1 : 1;
            const labelOff = 37 + tier * 32;
            const curvePeak = dir * (58 + tier * 48);
            const sy = p1.y + dir * 12;
            const ey = p2.y + dir * 12;
            const cy = p1.y + curvePeak;
            pathD = `M ${p1.x + hw1 - 2} ${sy} Q ${(p1.x + p2.x) / 2} ${cy} ${p2.x - hw2 - 2} ${ey}`;
            labelY = p1.y + dir * labelOff;
          } else {
            const archDir = p2.x >= p1.x ? -1 : 1;
            const spanDir = p2.x >= p1.x ? 1 : -1;
            const slotIdx = archDir < 0 ? curSkipUpIdx++ : curSkipDownIdx++;
            const labelOff =
              (archDir < 0 ? skipUpBaseOffset : skipDownBaseOffset) + slotIdx * 32;
            const laneY = p1.y + archDir * labelOff;
            const sy = p1.y + archDir * 19;
            const ey = p2.y + archDir * 19;
            pathD = `M ${p1.x} ${sy} C ${p1.x + spanDir * 28} ${laneY}, ${
              p2.x - spanDir * 28
            } ${laneY}, ${p2.x} ${ey}`;
            labelY = laneY;
          }

          edgePathEls.push(
            jsx(
              "path",
              {
                d: pathD,
                fill: "none",
                stroke: isSel ? "#1d4ed8" : act.guards?.length ? "#d97706" : "#2563eb",
                strokeWidth: isSel ? 2.4 : 1.75,
                strokeDasharray: !isAdjacentForward && total === 1 ? "5 3" : undefined,
                markerEnd: act.guards?.length ? "url(#oo-fsm-amber)" : "url(#oo-fsm-blue)",
                style: { cursor: act.name ? "pointer" : "default" },
                onClick: () => {
                  if (act.name) onSelectAction(isSel ? "" : act.name);
                },
              },
              `path-${pairKey}-${gIdx}`
            )
          );

          edgePillEls.push(
            jsxs(
              "g",
              {
                "data-oo-fsm-action": act.name || undefined,
                style: { cursor: act.name ? "pointer" : "default" },
                onClick: () => {
                  if (act.name) onSelectAction(isSel ? "" : act.name);
                },
                children: [
                  fullTitle ? jsx("title", { children: fullTitle }) : null,
                  jsx("rect", {
                    x: labelX - pillW / 2,
                    y: labelY - pillH / 2,
                    width: pillW,
                    height: pillH,
                    rx: pillH / 2,
                    fill: isSel ? "#eff6ff" : "#ffffff",
                    stroke: isSel ? "#2563eb" : act.guards?.length ? "#fcd34d" : "#cbd5e1",
                    strokeWidth: 1,
                  }),
                  jsx("text", {
                    x: labelX,
                    y: labelY + 3.8,
                    textAnchor: "middle",
                    fontSize: "11",
                    fontWeight: "600",
                    fill: isSel ? "#1d4ed8" : "#1e293b",
                    children: badgeText,
                  }),
                ],
              },
              `pill-${pairKey}-${gIdx}`
            )
          );
        });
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
        style: { display: "block", minWidth: "100%" },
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
            ],
          }),
          ...edgePathEls,
          ...stateNodes,
          ...edgePillEls,
        ],
      });
    }

    function DomainObjectInspector({ ot, snapshot, onLaunchTryAction, onClose }) {
      const [subTab, setSubTab] = useState("actions");
      if (!ot) return null;
      const relatedActions = (snapshot?.actions || []).filter((a) =>
        (a.touched_object_types || []).includes(ot.name)
      );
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
                    children: `领域对象详情 · ${ot.display_label}`,
                  }),
                  ot.security_tag_fields?.length
                    ? jsx("span", {
                        className: "oo-badge oo-badge-info",
                        children: `行级隔离维度：${ot.security_tag_fields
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
                  children: "该领域对象暂未绑定业务动作。",
                })
              : jsx("table", {
                  className: "oo-table",
                  children: [
                    jsx("thead", {
                      children: jsxs("tr", {
                        children: [
                          jsx("th", { children: "业务动作" }),
                          jsx("th", { children: "类型 / 状态流转" }),
                          jsx("th", { children: "前置门禁 / 同事务联动" }),
                          jsx("th", { children: "允许执行岗位" }),
                          jsx("th", { children: "柜面试跑" }),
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
                                children: jsx("strong", { children: act.display_label }),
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
                                    : jsx("span", { style: { color: "#94a3b8" }, children: "无额外门禁" }),
                              }),
                              jsx("td", {
                                children: (act.allowed_role_labels || []).join("、") || "内部岗位",
                              }),
                              jsx("td", {
                                children: jsx("button", {
                                  type: "button",
                                  className: "oo-btn oo-btn-primary",
                                  onClick: () => onLaunchTryAction(act.name),
                                  children: "⚡ 填单试跑",
                                }),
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
                        jsx("th", { children: "属性名称" }),
                        jsx("th", { children: "数据类型" }),
                        jsx("th", { children: "治理与脱敏规则" }),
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
                                      children: "唯一主键",
                                    })
                                  : null,
                                f.is_status_field
                                  ? jsx("span", {
                                      className: "oo-badge oo-badge-info",
                                      style: { marginRight: "4px" },
                                      children: "生命周期状态",
                                    })
                                  : null,
                                f.masked
                                  ? jsx("span", {
                                      className: "oo-badge oo-badge-warn",
                                      children: `🔒 仅 ${(f.masked_allowed_labels || []).join("、")} 可见明文`,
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
                  children: "该领域对象暂无外部关联。",
                })
              : jsx("table", {
                  className: "oo-table",
                  children: [
                    jsx("thead", {
                      children: jsxs("tr", {
                        children: [
                          jsx("th", { children: "方向" }),
                          jsx("th", { children: "关联名称" }),
                          jsx("th", { children: "对端领域对象" }),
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
      const activeInstTitle =
        activeInst?.title_zh || (activeInstId === "scratch" ? "建模演练试验库" : "默认主业务账本");
      const activeInstKind =
        activeInst?.kind || (activeInstId === "scratch" ? "scratch" : "business");
      const instList = Array.isArray(snap?.instances) ? snap.instances : [];

      return jsxs("span", {
        style: { display: "inline-flex", alignItems: "center", gap: "6px", flexWrap: "wrap" },
        children: [
          jsx("span", {
            className:
              activeInstKind === "scratch" ? "oo-badge oo-badge-warn" : "oo-badge oo-badge-neutral",
            "data-oo-instance-badge": activeInstId,
            title: `当前连接 M0 实例数据库：${activeInstId}.db`,
            children: `🗄️ 账本：${activeInstTitle}`,
          }),
          instList.length > 1
            ? jsx("select", {
                className: "oo-select",
                style: { width: "auto", minWidth: "168px", fontSize: "12px", padding: "3px 8px" },
                "data-oo-instance-select": "true",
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
                      children: `🗄️ 实例：${inst.title_zh || inst.instance_id} (${inst.instance_id})`,
                    },
                    inst.instance_id
                  )
                ),
              })
            : null,
        ],
      });
    }

    function OoReceiptBanner({ receipt, actions, snap }) {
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
                accepted ? "✅ 外部协同事项已进入窗口收件箱" : "🛑 外部请求被前台窗口防火墙拦截",
                ` · 扮演身份：${receipt.external_role_label || receipt.external_role} → 目标岗位：${receipt.target_role_label || receipt.target_role}`,
              ],
            }),
            jsx("div", {
              style: { fontSize: "12px", color: "#334155" },
              children: `自然语言来件：「${receipt.message || ""}」`,
            }),
            accepted && receipt.work_item
              ? jsx("div", {
                  style: { fontSize: "12px", color: "#166534", marginTop: "4px" },
                  children: `事项编号：${receipt.work_item.item_id || "已生成"} · 状态：待受理`,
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
      const paramPairs = Object.entries(receipt.submitted_params || {});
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
                      ? "🧪 动作预演通过（未落库）"
                      : "✅ 业务动作执行成功"
                    : "🛑 业务动作被规则门禁拦截"
                } · 🎭 ${receipt.actor_display_name || receipt.actor_id}（${
                  receipt.actor_role_label || receipt.actor_role
                }） · ⚡ ${receipt.action_label_zh || receipt.action_name}`,
              }),
              accepted && touchedTotal >= 2
                ? jsx("span", {
                    className: "oo-badge oo-badge-info",
                    children: `🔗 同事务原子变更 ${touchedTotal} 个领域对象`,
                  })
                : null,
            ],
          }),
          paramPairs.length > 0
            ? jsx("div", {
                style: { fontSize: "12px", color: "#475569", marginBottom: "4px" },
                children: `提交结构化字段：${paramPairs
                  .map(([k, v]) => {
                    const pZh =
                      (paramLabelMap[k] && paramLabelMap[k] !== k ? paramLabelMap[k] : "") ||
                      resolveFieldLabelZh(effSnap, k);
                    return `${pZh}=${JSON.stringify(v)}`;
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
                        children: `✦ 新增领域对象「${c.object_label_zh}」(${c.object_id})`,
                      },
                      `c-${i}`
                    )
                  ),
                  ...(receipt.updated || []).map((u, i) =>
                    jsx(
                      "div",
                      {
                        children: `↻ 更新「${u.object_label_zh}」(${u.object_id})：${(u.field_deltas || [])
                          .map((d) => `${d.field_label} ${JSON.stringify(d.before)} → ${JSON.stringify(d.after)}`)
                          .join("；")}`,
                      },
                      `u-${i}`
                    )
                  ),
                ],
              })
            : jsx("div", {
                style: { fontSize: "12px", color: "#991b1b", fontWeight: 600 },
                children: receipt.business_hint || receipt.detail,
              }),
        ],
      });
    }

    function OoInlineCounterWorkbench({ initialData, onActionCommitted, onInstanceSwitched }) {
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
      const [receipts, setReceipts] = useState([]);
      const [paramSearchQueries, setParamSearchQueries] = useState({});
      const [paramSearchRows, setParamSearchRows] = useState({});
      const [cachedRemoteRowsByOt, setCachedRemoteRowsByOt] = useState({});
      const paramAbortRefs = useRef({});
      const lastActorRef = useRef("");
      const lastHydratedRef = useRef("");
      const initialPrefillUsedRef = useRef(false);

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

      const domainOts = useMemo(
        () => (snap?.object_types || []).filter((o) => o.name !== "WorkItem"),
        [snap]
      );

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

      const allowedActions = useMemo(() => {
        if (!snap || isExternal || !currentActor) return [];
        return (snap.actions || []).filter((a) => {
          if (a.action_kind === "work_item") return false;
          if (!a.allowed_roles || a.allowed_roles.length === 0) return true;
          return a.allowed_roles.includes(currentActor.role);
        });
      }, [snap, isExternal, currentActor]);

      useEffect(() => {
        if (!isExternal && allowedActions.length > 0) {
          if (!selectedAction || !allowedActions.some((a) => a.name === selectedAction)) {
            setSelectedAction(allowedActions[0].name);
          }
        }
      }, [isExternal, allowedActions, selectedAction]);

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
        let effectiveTargetId = "__CREATE__";
        if (isExistingTargetAction) {
          if (currentTargetPkVal !== undefined && String(currentTargetPkVal) !== "") {
            effectiveTargetId = String(currentTargetPkVal);
          } else if (targetRows.length > 0) {
            effectiveTargetId = String(targetRows[0][pkField] ?? "");
          } else {
            effectiveTargetId = "";
          }
        }
        const targetRow =
          isExistingTargetAction && effectiveTargetId
            ? targetRows.find((r) => String(r[pkField]) === effectiveTargetId) || null
            : null;
        const activeInstId = snap?.active_instance?.instance_id || "main";
        const hydKey = `${activeInstId}::${currentActor?.actor_id || ""}::${activeActionDef.name}::${effectiveTargetId}::${
          targetRow ? "row" : "norow"
        }`;
        if (lastHydratedRef.current === hydKey) return;
        lastHydratedRef.current = hydKey;

        const useInitPrefill = !initialPrefillUsedRef.current;
        if (!isExistingTargetAction || Boolean(targetRow) || !effectiveTargetId) {
          initialPrefillUsedRef.current = true;
        }

        setFormValues((prev) => {
          const next = { ...prev };
          if (isExistingTargetAction && effectiveTargetId) {
            next[pkField] = effectiveTargetId;
          }
          for (const [k, schema] of Object.entries(props)) {
            if (isExistingTargetAction && k === pkField) continue;
            if (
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
              targetRow[k] !== null
            ) {
              next[k] = Array.isArray(targetRow[k]) ? targetRow[k].join(",") : targetRow[k];
            } else if (isExistingTargetAction || next[k] === undefined) {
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
                next[k] = linkRows[0][targetOtDef.primary_key] || "";
              } else if (schema.default !== undefined && schema.default !== null) {
                next[k] = schema.default;
              } else if (schema.type === "integer" || schema.type === "number") {
                next[k] = 0;
              } else if (schema.type === "boolean") {
                next[k] = false;
              } else {
                next[k] = "";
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
          setReceipts((prev) => [res, ...prev].slice(0, 6));
          if (res.accepted) setExtMessage("");
          await refreshState();
        } finally {
          setBusy(false);
        }
      };

      const submitInternalAction = async (dryRun) => {
        if (!currentActor || !activeActionDef) return;
        setBusy(true);
        try {
          const props = activeActionDef.params_schema?.properties || {};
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
          const res = await resp.json();
          setReceipts((prev) => [res, ...prev].slice(0, 6));
          if (res.accepted && !dryRun) {
            setCachedRemoteRowsByOt({});
            setParamSearchRows({});
            lastHydratedRef.current = "";
            if (activeActionDef.action_kind === "create" && pkField) {
              setFormValues((prev) => ({ ...prev, [pkField]: "" }));
            }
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
        } finally {
          setBusy(false);
        }
      };

      if (!snap) {
        return jsx("div", {
          className: "oo-inline-card",
          style: { padding: "14px" },
          children: "正在连接当前世界模型柜面...",
        });
      }

      const activeOtForTable = domainOts.find((o) => o.name === selectedRecordOt) || domainOts[0];
      const visibleRows = activeOtForTable
        ? snap.visible_records_by_type?.[activeOtForTable.name] || []
        : [];

      return jsxs("div", {
        className: "oo-inline-card",
        "data-oo-counter-workbench": "true",
        children: [
          jsxs("div", {
            className: "oo-card-head",
            children: [
              jsxs("div", {
                className: "oo-card-title-group",
                children: [
                  jsx("span", {
                    className: "oo-card-title",
                    children: `🎭 柜面角色试跑台 · ${snap.active_model?.title_zh || ""}`,
                  }),
                  jsx("span", {
                    className: "oo-badge oo-badge-info",
                    children: "直连持久 Runtime · 零大模型中转",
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
          }),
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
                  // 1) Structured Action Form FIRST (front-and-center at eye level!)
                  jsxs("div", {
                    style: {
                      padding: "12px",
                      marginBottom: "12px",
                      border: "1px solid #cbd5e1",
                      borderRadius: "10px",
                      background: "#fcfdff",
                    },
                    children: [
                      jsx("div", {
                        style: { fontSize: "12px", fontWeight: 700, color: "#334155", marginBottom: "8px" },
                        children: "⚡ 选择当前岗位可执行业务动作并直接填写结构化字段：",
                      }),
                      allowedActions.length === 0
                        ? jsx("div", {
                            style: { color: "#64748b", fontSize: "12px" },
                            children: "当前扮演岗位暂无可执行的领域业务动作。",
                          })
                        : jsxs(Fragment, {
                            children: [
                              jsx("div", {
                                style: { display: "flex", flexWrap: "wrap", gap: "6px", marginBottom: "10px" },
                                children: allowedActions.map((act) =>
                                  jsx(
                                    "button",
                                    {
                                      type: "button",
                                      className: "oo-pill-choice",
                                      "data-active": String(selectedAction === act.name),
                                      "data-oo-action-choice": act.name,
                                      onClick: () => setSelectedAction(act.name),
                                      children: `${act.display_label}${
                                        act.action_kind === "transition"
                                          ? ` (${(act.from_statuses || []).map(fmtSt).join("/")}→${fmtSt(act.to_status)})`
                                          : act.action_kind === "update" && act.allowed_statuses?.length
                                            ? ` (✎ 限${act.allowed_statuses.map(fmtSt).join("/")})`
                                            : ""
                                      }${act.linked_effects?.length ? " 🔗" : ""}`,
                                    },
                                    act.name
                                  )
                                ),
                              }),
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
                                    children: `🔒 规则门禁：${activeActionDef.guards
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
                                    children: `🔗 同事务自动联动：${activeActionDef.linked_effects
                                      .map(fmtLinkedEffect)
                                      .join("；")}`,
                                  })
                                : null,
                              selectedTargetRow && primaryOtDef
                                ? (() => {
                                    const stFld = primaryOtDef.status_field || "status";
                                    const curSt = selectedTargetRow[stFld];
                                    const stBlocked =
                                      activeActionDef?.action_kind === "update" &&
                                      activeActionDef.allowed_statuses?.length > 0 &&
                                      curSt &&
                                      !activeActionDef.allowed_statuses.includes(curSt);
                                    const writeSet = new Set(
                                      Object.keys(activeActionDef?.params_schema?.properties || {})
                                    );
                                    const readonlyFields = (primaryOtDef.fields || []).filter(
                                      (f) => f.name !== pkField && !f.is_status_field && !writeSet.has(f.name)
                                    );
                                    return jsxs("div", {
                                      "data-oo-target-readonly-strip": "true",
                                      style: {
                                        padding: "8px 10px",
                                        marginBottom: "10px",
                                        borderRadius: "8px",
                                        background: stBlocked ? "#fef2f2" : "#f8fafc",
                                        border: stBlocked ? "1px solid #fecaca" : "1px solid #e2e8f0",
                                        fontSize: "12px",
                                        color: "#334155",
                                      },
                                      children: [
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
                                                `📄 关联对象只读快照：${primaryOtDef.display_label} `,
                                                jsx("code", { children: String(selectedTargetRow[pkField] ?? "") }),
                                              ],
                                            }),
                                            jsxs("div", {
                                              style: { display: "flex", alignItems: "center", gap: "6px", flexWrap: "wrap" },
                                              children: [
                                                curSt
                                                  ? jsx("span", {
                                                      className: "oo-badge oo-badge-info",
                                                      children: `当前状态：${fmtSt(curSt)}`,
                                                    })
                                                  : null,
                                                activeActionDef?.action_kind === "update"
                                                  ? jsx("span", {
                                                      className: stBlocked ? "oo-badge oo-badge-err" : "oo-badge oo-badge-ok",
                                                      children: stBlocked
                                                        ? `🔒 当前状态不可修订（仅限 ${activeActionDef.allowed_statuses.map(fmtSt).join("/")}）`
                                                        : "✎ 已自动回显当前字段原值",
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
                                                  !(f.masked_allowed_roles || []).includes(currentActor.role);
                                                return jsxs(
                                                  "span",
                                                  {
                                                    children: [
                                                      `${f.display_label || f.name}：`,
                                                      maskedForActor
                                                        ? jsx("span", {
                                                            className: "oo-badge oo-badge-warn",
                                                            children: "🔒 已脱敏",
                                                          })
                                                        : jsx("strong", {
                                                            style: { color: "#0f172a" },
                                                            children: String(selectedTargetRow[f.name] ?? "—"),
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
                                ? jsx("div", {
                                    className: "oo-form-grid",
                                    children: Object.entries(
                                      activeActionDef.params_schema?.properties || {}
                                    ).map(([pName, pSchema]) => {
                                      const reqList = activeActionDef.params_schema?.required || [];
                                      const isReq = reqList.includes(pName);
                                      const rawPl = activeActionDef.param_labels?.[pName];
                                      const lbl =
                                        (rawPl && rawPl !== pName ? rawPl : "") ||
                                        resolveFieldLabelZh(snap, pName, primaryOtDef) ||
                                        pSchema.title ||
                                        pName;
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
                                      const activeOptionRows =
                                        searchQ.trim() !== ""
                                          ? paramSearchRows[pName] || []
                                          : defaultOptionRows;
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

                                      return jsxs(
                                        "div",
                                        {
                                          className: "oo-field-box",
                                          children: [
                                            jsx("label", {
                                              className: "oo-field-label",
                                              children: isCreatePk
                                                ? `${lbl} (留空自动签发)`
                                                : `${lbl}${isReq ? " *" : ""}`,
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
                                                      value: curFieldStr,
                                                      onChange: (e) =>
                                                        setFormValues((prev) => ({
                                                          ...prev,
                                                          [pName]: e.target.value,
                                                        })),
                                                      children: [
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
                                                          const titlePart =
                                                            nonPkTitleFld && r[nonPkTitleFld.name]
                                                              ? ` · ${r[nonPkTitleFld.name]}`
                                                              : "";
                                                          const stField =
                                                            linkOtDef.status_field || "status";
                                                          const stRaw = linkOtDef.status_field
                                                            ? r[stField]
                                                            : null;
                                                          const stPart = stRaw
                                                            ? ` · ${fmtSt(stRaw)}`
                                                            : "";
                                                          return jsx(
                                                            "option",
                                                            {
                                                              value: pkVal,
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
                                                : jsx("input", {
                                                    type:
                                                      pSchema.type === "integer" ||
                                                      pSchema.type === "number"
                                                        ? "number"
                                                        : "text",
                                                    className: "oo-input",
                                                    "data-oo-param-input": pName,
                                                    placeholder: isCreatePk
                                                      ? "留空由柜台自动签发创世编号"
                                                      : lbl,
                                                    value: String(formValues[pName] ?? ""),
                                                    onChange: (e) =>
                                                      setFormValues((prev) => ({
                                                        ...prev,
                                                        [pName]: e.target.value,
                                                      })),
                                                  }),
                                          ],
                                        },
                                        pName
                                      );
                                    }),
                                  })
                                : null,
                              jsxs("div", {
                                style: { display: "flex", gap: "8px", alignItems: "center" },
                                children: [
                                  jsx("button", {
                                    type: "button",
                                    className: "oo-btn oo-btn-primary",
                                    "data-oo-submit-action": "commit",
                                    disabled: busy || !activeActionDef,
                                    onClick: () => submitInternalAction(false),
                                    children: busy ? "执行中..." : "⚡ 提交执行（写入持久库）",
                                  }),
                                  jsx("button", {
                                    type: "button",
                                    className: "oo-btn",
                                    "data-oo-submit-action": "dry_run",
                                    disabled: busy || !activeActionDef,
                                    onClick: () => submitInternalAction(true),
                                    children: "🧪 仅预演门禁",
                                  }),
                                ],
                              }),
                            ],
                          }),
                    ],
                  }),
                  receipts.length > 0
                    ? jsx("div", {
                        style: { marginBottom: "12px" },
                        children: receipts.map((r, idx) =>
                          jsx(OoReceiptBanner, { receipt: r, actions: snap.actions, snap }, idx)
                        ),
                      })
                    : null,
                  // 2) Live RLS & Masked Domain Object Instances + Inbox (click row to prefill PK!)
                  jsxs("div", {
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
                              `👁️ 当前账号可见领域对象实例`,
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
                          : jsx("table", {
                              className: "oo-table",
                              children: [
                                jsx("thead", {
                                  children: jsxs("tr", {
                                    children: [
                                      jsx("th", { children: "事项编号" }),
                                      jsx("th", { children: "发起方" }),
                                      jsx("th", { children: "诉求摘要" }),
                                      jsx("th", { children: "状态" }),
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
                                      IN_PROGRESS: "处理中",
                                      RESOLVED: "已办结",
                                      CLOSED: "已关闭",
                                    };
                                    const wiStZh = wiStMap[wi.status] || fmtSt(wi.status);
                                    return jsxs(
                                      "tr",
                                      {
                                        children: [
                                          jsx("td", { children: wi.item_id }),
                                          jsx("td", { children: reqLabel }),
                                          jsx("td", { children: wi.external_ref || wi.title }),
                                          jsx("td", {
                                            children: jsx("span", {
                                              className: "oo-badge oo-badge-info",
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
                                children: `当前账号视野下暂无「${activeOtForTable.display_label}」实例（或已被行级权限隔离）。`,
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
                                              }${f.masked ? " 🔒" : ""}`,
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
                  }),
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

      useEffect(() => {
        if (data?.studio_snapshot) {
          setSnap(data.studio_snapshot);
        }
        refreshDiagramState();
      }, [data?.studio_snapshot, data?.blueprint_fingerprint, refreshDiagramState]);

      const domainOts = useMemo(
        () => (snap?.object_types || []).filter((o) => o.name !== "WorkItem"),
        [snap]
      );
      const fsmOts = useMemo(
        () => domainOts.filter((o) => Object.keys(o.transitions || {}).length > 0),
        [domainOts]
      );

      const [viewKind, setViewKind] = useState(data?.view_kind || "domain_graph");
      const [selectedOt, setSelectedOt] = useState(
        data?.focus_object_type || (data?.view_kind === "state_flow" && fsmOts[0]?.name) || ""
      );
      const [selectedAction, setSelectedAction] = useState("");
      const [tryActionName, setTryActionName] = useState("");
      const [scale, setScale] = useState(1);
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
      const linkedDomainActions = useMemo(
        () => domainActions.filter((a) => Array.isArray(a.linked_effects) && a.linked_effects.length > 0),
        [domainActions]
      );

      if (!snap) {
        return jsx("div", {
          className: "oo-inline-card",
          style: { padding: "14px", color: "#64748b" },
          children: "正在从当前世界模型加载内嵌视图...",
        });
      }

      const renderMainBody = (isModal) =>
        jsxs("div", {
          className: isModal ? "oo-modal-box" : "oo-inline-card",
          "data-oo-diagram-card": viewKind,
          children: [
            jsxs("div", {
              className: "oo-card-head",
              children: [
                jsxs("div", {
                  className: "oo-card-title-group",
                  children: [
                    jsx("span", {
                      className: "oo-card-title",
                      children: data.caption_zh || `${data.title_zh || "当前世界模型"}`,
                    }),
                    jsx("span", {
                      className:
                        data.health_verdict === "HEALTHY"
                          ? "oo-badge oo-badge-ok"
                          : "oo-badge oo-badge-err",
                      children:
                        data.health_verdict === "HEALTHY" ? "结构体检通过" : "存在结构告警",
                    }),
                    jsx("span", {
                      className: "oo-badge oo-badge-neutral",
                      children: `${domainOts.length} 个领域对象 · ${domainActions.length} 项业务动作 · ${(snap.roles || []).length} 个岗位`,
                    }),
                    jsx(OoInstanceBadgeAndSwitcher, {
                      snap,
                      baseUrl,
                      onSwitched: refreshDiagramState,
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
                          children: "领域对象图",
                        }),
                        jsx("button", {
                          type: "button",
                          className: "oo-seg-btn",
                          "data-active": String(viewKind === "state_flow"),
                          onClick: () => setViewKind("state_flow"),
                          children: "状态与动作流转图",
                        }),
                        jsx("button", {
                          type: "button",
                          className: "oo-seg-btn",
                          "data-active": String(viewKind === "object_view"),
                          onClick: () => setViewKind("object_view"),
                          children: "只读对象视图",
                        }),
                        jsx("button", {
                          type: "button",
                          className: "oo-seg-btn",
                          "data-active": String(viewKind === "actions"),
                          onClick: () => setViewKind("actions"),
                          children: `业务动作 (${domainActions.length})`,
                        }),
                        jsx("button", {
                          type: "button",
                          className: "oo-seg-btn",
                          "data-active": String(viewKind === "mermaid"),
                          onClick: () => setViewKind("mermaid"),
                          children: "Mermaid",
                        }),
                      ],
                    }),
                    jsx("button", {
                      type: "button",
                      className: "oo-btn",
                      onClick: () => setFullscreen(!isModal),
                      children: isModal ? "✕ 关闭全屏" : "⤢ 放大查看",
                    }),
                  ],
                }),
              ],
            }),
            linkedDomainActions.length > 0 && viewKind !== "mermaid"
              ? jsx("div", {
                  "data-oo-linked-effects": "true",
                  style: {
                    padding: "6px 14px",
                    background: "#eff6ff",
                    borderBottom: "1px solid #dbeafe",
                    fontSize: "12px",
                    color: "#1e40af",
                    fontWeight: 600,
                  },
                  children: `🔗 同事务自动联动：${linkedDomainActions
                    .map(
                      (a) =>
                        `${a.display_label}（${(a.linked_effects || [])
                          .map(fmtLinkedEffect)
                          .join("、")}）`
                    )
                    .join("；")}`,
                })
              : null,
            viewKind === "domain_graph"
              ? jsxs(Fragment, {
                  children: [
                    jsxs("div", {
                      className: "oo-svg-wrap",
                      "data-fullscreen": String(Boolean(isModal)),
                      children: [
                        jsx(DomainGraphSvg, {
                          snapshot: snap,
                          selectedOt,
                          onSelectOt: setSelectedOt,
                          scale,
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
                              children: "100%",
                            }),
                            jsx("span", {
                              style: {
                                fontSize: "11px",
                                color: "#64748b",
                                alignSelf: "center",
                                padding: "0 6px",
                              },
                              children: "点击任意领域对象查看属性与关联业务动作",
                            }),
                          ],
                        }),
                      ],
                    }),
                    inspectedOt
                      ? jsx(DomainObjectInspector, {
                          ot: inspectedOt,
                          snapshot: snap,
                          onLaunchTryAction: (actName) => setTryActionName(actName),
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
                    jsxs("div", {
                      className: "oo-svg-wrap",
                      "data-fullscreen": String(Boolean(isModal)),
                      style: { padding: "8px 10px" },
                      children: [
                        activeFsmOt
                          ? jsx(StateFlowSvg, {
                              ot: activeFsmOt,
                              actions: snap.actions,
                              statusLabels: snap.status_labels,
                              selectedAction,
                              onSelectAction: setSelectedAction,
                              scale,
                            })
                          : jsx("div", {
                              style: { padding: "20px", color: "#64748b" },
                              children: "当前模型暂无带生命周期状态机的领域对象。",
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
                                  children: "100%",
                                }),
                                jsx("span", {
                                  style: {
                                    fontSize: "11px",
                                    color: "#64748b",
                                    alignSelf: "center",
                                    padding: "0 6px",
                                  },
                                  children: "点击任意动作连线查看门禁、同事务联动并发起试跑",
                                }),
                              ],
                            })
                          : null,
                      ],
                    }),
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
                                        className: "oo-btn oo-btn-primary",
                                        onClick: () => setTryActionName(act.name),
                                        children: "🎭 在下方打开此动作试跑单",
                                      }),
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
                                } · 必填参数：${
                                  (act.params_schema?.required || [])
                                    .map(
                                      (r) =>
                                        (act.param_labels &&
                                        act.param_labels[r] &&
                                        act.param_labels[r] !== r
                                          ? act.param_labels[r]
                                          : "") ||
                                        resolveFieldLabelZh(snap, r) ||
                                        act.params_schema?.properties?.[r]?.title ||
                                        r
                                    )
                                    .join("、") || "无"
                                }`,
                              }),
                              act.guards?.length
                                ? jsx("div", {
                                    style: { marginTop: "6px", fontSize: "12px", color: "#92400e" },
                                    children: `🔒 门禁条件：${act.guards
                                      .map((g) => `${g.summary_zh}（拦截提示：${g.message}）`)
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
                                    children: `🔗 同事务自动联动：${act.linked_effects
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
            viewKind === "actions"
              ? jsx("div", {
                  style: { padding: "12px 14px", overflowX: "auto" },
                  children: jsx("table", {
                    className: "oo-table",
                    children: [
                      jsx("thead", {
                        children: jsxs("tr", {
                          children: [
                            jsx("th", { children: "所属领域对象" }),
                            jsx("th", { children: "业务动作" }),
                            jsx("th", { children: "状态流转" }),
                            jsx("th", { children: "前置门禁 / 同事务联动" }),
                            jsx("th", { children: "执行岗位" }),
                            jsx("th", { children: "试跑" }),
                          ],
                        }),
                      }),
                      jsx("tbody", {
                        children: domainActions.map((act) =>
                          jsxs(
                            "tr",
                            {
                              children: [
                                jsx("td", { children: act.primary_object_label }),
                                jsx("td", {
                                  children: jsx("strong", { children: act.display_label }),
                                }),
                                jsx("td", {
                                  children:
                                    act.action_kind === "create"
                                      ? `✦ 创建 → ${(snap.status_labels && snap.status_labels[act.initial_status]) || act.initial_status || "初始"}`
                                      : act.action_kind === "transition"
                                        ? `${(act.from_statuses || [])
                                            .map((s) => (snap.status_labels && snap.status_labels[s]) || s)
                                            .join("/")} → ${(snap.status_labels && snap.status_labels[act.to_status]) || act.to_status}`
                                        : act.action_kind === "update" && act.allowed_statuses?.length
                                          ? `✎ 修订（限 ${act.allowed_statuses
                                              .map((s) => (snap.status_labels && snap.status_labels[s]) || s)
                                              .join("/")}）`
                                          : "✎ 属性修订",
                                }),
                                jsx("td", {
                                  children:
                                    act.guards?.length || act.linked_effects?.length
                                      ? jsxs("div", {
                                          style: { display: "flex", flexDirection: "column", gap: "3px" },
                                          children: [
                                            act.guards?.length
                                              ? jsx("span", {
                                                  children: act.guards
                                                    .map((g) => `🔒 ${g.summary_zh}`)
                                                    .join("；"),
                                                })
                                              : null,
                                            act.linked_effects?.length
                                              ? jsx("span", {
                                                  "data-oo-linked-effects": "true",
                                                  style: { color: "#1e40af", fontWeight: 600 },
                                                  children: `🔗 同事务自动联动：${act.linked_effects
                                                    .map(fmtLinkedEffect)
                                                    .join("；")}`,
                                                })
                                              : null,
                                          ],
                                        })
                                      : "—",
                                }),
                                jsx("td", {
                                  children: (act.allowed_role_labels || []).join("、"),
                                }),
                                jsx("td", {
                                  children: jsx("button", {
                                    type: "button",
                                    className: "oo-btn oo-btn-primary",
                                    onClick: () => setTryActionName(act.name),
                                    children: "⚡ 试跑",
                                  }),
                                }),
                              ],
                            },
                            act.name
                          )
                        ),
                      }),
                    ],
                  }),
                })
              : null,
            viewKind === "object_view"
              ? jsx("div", {
                  style: { padding: "10px 12px" },
                  children: jsx(OoInlineObjectViewCard, {
                    data: {
                      ...data,
                      focus_object_type: selectedOt || data.focus_object_type,
                      studio_snapshot: snap,
                    },
                    embedded: true,
                  }),
                })
              : null,
            viewKind === "mermaid"
              ? jsx("pre", {
                  className: "oo-code-pre",
                  children: data.mermaid || "",
                })
              : null,
            tryActionName
              ? jsx("div", {
                  style: { padding: "10px 14px", background: "#f8fafc", borderTop: "1px solid #e2e8f0" },
                  children: jsx(OoInlineCounterWorkbench, {
                    initialData: {
                      base_url: baseUrl,
                      selected_action: tryActionName,
                      studio_snapshot: snap,
                    },
                    onActionCommitted: refreshDiagramState,
                    onInstanceSwitched: refreshDiagramState,
                  }),
                })
              : null,
          ],
        });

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
      const [browseAllMode, setBrowseAllMode] = useState(false);
      const hasInitialSingleTarget = Boolean(data?.focus_object_id);
      const isSingleFocus = hasInitialSingleTarget && !browseAllMode;

      const [focusSingleOt, setFocusSingleOt] = useState(initialFocusOt);
      const [focusSingleOid, setFocusSingleOid] = useState(initialFocusOid);

      const [selectedOt, setSelectedOt] = useState(initialFocusOt);
      const [selectedOid, setSelectedOid] = useState(initialFocusOid);
      const [searchText, setSearchText] = useState(() => String(data?.query || ""));
      const [debouncedSearch, setDebouncedSearch] = useState(() => String(data?.query || ""));
      const [activeFilters, setActiveFilters] = useState(() =>
        Array.isArray(data?.filters) ? data.filters : []
      );
      const [pageOffset, setPageOffset] = useState(0);
      const [refreshSeq, setRefreshSeq] = useState(0);
      const [launchedAction, setLaunchedAction] = useState(null);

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

      const domainOts = useMemo(
        () => (snap?.object_types || []).filter((o) => o.name !== "WorkItem"),
        [snap]
      );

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

      const currentActor = useMemo(
        () =>
          (snap?.demo_actors || []).find((a) => a.actor_id === actorId) ||
          snap?.demo_actors?.[0] ||
          null,
        [snap, actorId]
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

      // Auto-select first row ONLY in catalog mode (NEVER in single-focus mode!)
      useEffect(() => {
        if (isSingleFocus || !activeOt) return;
        const pk = activeOt.primary_key;
        if (catalogItems.length === 0) return;
        if (!selectedOid || !catalogItems.some((r) => String(r[pk]) === String(selectedOid))) {
          setSelectedOid(String(catalogItems[0][pk] ?? ""));
        }
      }, [isSingleFocus, activeOt, catalogItems, selectedOid]);

      const fmtSt = useCallback(
        (st) => (snap?.status_labels && snap.status_labels[st]) || String(st ?? ""),
        [snap]
      );

      if (!snap) {
        return jsx("div", {
          className: embedded ? "" : "oo-inline-card",
          style: { padding: "14px", color: "#64748b" },
          children: "正在加载只读对象视图...",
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
      const isStatusLocked =
        Boolean(selectedRow) && mutateCandidates.length > 0 && validMutateActions.length === 0;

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
        return jsxs("div", {
          "data-oo-objectview-dossier": "true",
          style: {
            padding: "12px",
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
                marginBottom: "10px",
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
                          className: "oo-badge oo-badge-info",
                          children: `生命周期状态：${fmtSt(curSt)}`,
                        })
                      : null,
                  ],
                }),
                jsx("span", {
                  style: { fontSize: "11.5px", color: "#64748b" },
                  children: "只读字段不可直接编辑，避免破坏业务事务与审计链",
                }),
              ],
            }),
            jsx("div", {
              style: {
                display: "grid",
                gridTemplateColumns: "repeat(auto-fill, minmax(175px, 1fr))",
                gap: "8px",
                marginBottom: "10px",
              },
              children: (activeOt.fields || []).map((f) => {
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
                        }${f.masked ? " 🔒" : ""}`,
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
                                className: "oo-badge oo-badge-info",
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
                                        style: { padding: "2px 7px", fontSize: "11.5px" },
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
                                        children: `🔗 ${refId}`,
                                      },
                                      refId
                                    )
                                  ),
                                })
                              : String(val ?? "—") || "—",
                      }),
                    ],
                  },
                  f.name
                );
              }),
            }),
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
                    jsx("span", { style: { fontWeight: 600 }, children: "🔗 关联下游对象：" }),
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
                          children: `${ir.otLabel} · ${ir.pkVal}`,
                        },
                        `${ir.otName}:${ir.pkVal}`
                      )
                    ),
                  ],
                })
              : null,
            // 3) Governed Action Launcher Bar
            validMutateActions.some((a) => a.linked_effects?.length > 0)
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
                  children: `🔗 同事务自动联动：${validMutateActions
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
                justifyContent: "space-between",
                flexWrap: "wrap",
                gap: "8px",
                paddingTop: "8px",
                borderTop: "1px dashed #cbd5e1",
              },
              children: [
                jsx("span", {
                  style: { fontSize: "12px", fontWeight: 600, color: "#334155" },
                  children: "⚡ 发起受控业务动作（经事务与门禁校验）：",
                }),
                jsxs("div", {
                  style: { display: "flex", alignItems: "center", flexWrap: "wrap", gap: "6px" },
                  children: [
                    ...validMutateActions.map((act) =>
                      jsx(
                        "button",
                        {
                          type: "button",
                          className: "oo-btn oo-btn-primary",
                          "data-oo-launch-governed-action": act.name,
                          title: act.linked_effects?.length
                            ? `🔗 同事务自动联动：${act.linked_effects.map(fmtLinkedEffect).join("；")}`
                            : undefined,
                          onClick: () =>
                            setLaunchedAction((prev) =>
                              prev?.actionName === act.name &&
                              prev?.objectId === String(effectiveOid)
                                ? null
                                : { actionName: act.name, objectId: String(effectiveOid) }
                            ),
                          children: `${act.action_kind === "update" ? "✎" : "⚡"} ${
                            act.display_label
                          }${
                            act.action_kind === "transition" && act.to_status
                              ? ` → ${fmtSt(act.to_status)}`
                              : ""
                          }${act.linked_effects?.length ? " 🔗" : ""}`,
                        },
                        act.name
                      )
                    ),
                    isStatusLocked
                      ? jsx("span", {
                          className: "oo-badge oo-badge-err",
                          "data-oo-status-locked": "true",
                          children: `🔒 当前状态「${fmtSt(curSt)}」已锁定，不可修订或流转`,
                        })
                      : null,
                    ...createActions.map((ca) =>
                      jsx(
                        "button",
                        {
                          type: "button",
                          className: "oo-btn",
                          "data-oo-launch-governed-action": ca.name,
                          title: ca.linked_effects?.length
                            ? `🔗 同事务自动联动：${ca.linked_effects.map(fmtLinkedEffect).join("；")}`
                            : undefined,
                          onClick: () =>
                            setLaunchedAction((prev) =>
                              prev?.actionName === ca.name && prev?.objectId === ""
                                ? null
                                : { actionName: ca.name, objectId: "" }
                            ),
                          children: `＋ ${ca.display_label}${ca.linked_effects?.length ? " 🔗" : ""}`,
                        },
                        ca.name
                      )
                    ),
                    validMutateActions.length === 0 &&
                    !isStatusLocked &&
                    createActions.length === 0
                      ? jsx("span", {
                          style: { fontSize: "12px", color: "#64748b" },
                          children: "纯只读目录对象（当前身份无写动作）",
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

      return jsxs("div", {
        className: embedded ? "" : "oo-inline-card",
        "data-oo-object-view": "true",
        "data-oo-object-view-scope": isSingleFocus ? "single" : "catalog",
        style: embedded ? { border: "1px solid #e2e8f0", borderRadius: "10px", background: "#ffffff" } : undefined,
        children: [
          jsxs("div", {
            className: "oo-card-head",
            children: [
              jsxs("div", {
                className: "oo-card-title-group",
                children: [
                  jsx("span", {
                    className: "oo-card-title",
                    children: `📖 只读对象视图 · ${
                      data?.caption_zh || activeOt?.display_label || snap.active_model?.title_zh || ""
                    }`,
                  }),
                  jsx("span", {
                    className: "oo-badge oo-badge-ok",
                    children: "🔒 纯只读阅览 · 零裸写保护事务一致性",
                  }),
                  !embedded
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
                  isSingleFocus
                    ? jsxs(Fragment, {
                        children: [
                          jsx("span", {
                            className: "oo-badge oo-badge-neutral",
                            children: `单条只读卷宗 · ${effectiveSingleOid}`,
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
                          jsx("span", {
                            className: "oo-badge oo-badge-neutral",
                            children: `${totalVisibleCount} 条可见实例`,
                          }),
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
                                children: `↩ 仅看单条卷宗 (${data.focus_object_id})`,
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
                    children: "当前阅览视角：",
                  }),
                  jsx("select", {
                    className: "oo-select",
                    style: { width: "auto", minWidth: "200px" },
                    "data-oo-objectview-actor": "true",
                    value: currentActor?.actor_id || "",
                    onChange: (e) => {
                      const nextAid = e.target.value;
                      setActorChangedByUser(true);
                      setActorId(nextAid);
                      setPageOffset(0);
                      setLaunchedAction(null);
                      refreshObjectView(nextAid);
                    },
                    children: (snap.demo_actors || []).map((a) =>
                      jsx(
                        "option",
                        {
                          value: a.actor_id,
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
          !isSingleFocus && domainOts.length > 1
            ? jsx("div", {
                className: "oo-pill-bar",
                children: domainOts.map((o) => {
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
                }),
              })
            : null,
          activeOt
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
                          children: `🔒 当前身份视角下不可见或未找到「${activeOt?.display_label || targetOt} · ${effectiveSingleOid}」（可能已被厂区/行级权限隔离）。`,
                        })
                      : selectedRow
                        ? renderDossierPanel()
                        : jsx("div", {
                            style: { padding: "12px", color: "#64748b", fontSize: "12.5px" },
                            children: `正在读取「${activeOt.display_label} · ${effectiveSingleOid}」只读卷宗...`,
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
                                        placeholder: `🔍 搜索${activeOt.display_label}（编号 / 名称 / 规格 / 状态等关键词）...`,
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
                                        children: `显示 ${rangeText} / 命中 ${matchedCount} 条（共 ${totalVisibleCount} 条可见）`,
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
                                  children: `当前身份视角下暂无可见的「${activeOt.display_label}」实例（或已被行级权限隔离）。`,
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
                                          gridTemplateColumns: "repeat(auto-fill, minmax(195px, 1fr))",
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
                                          const previewFields = nonPkFields
                                            .filter((f) => f !== titleField)
                                            .slice(0, 2);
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
                                                          className: "oo-badge oo-badge-info",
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
                                                      style: { fontSize: "11.5px", color: "#475569" },
                                                      children: previewFields
                                                        .map((pf) => {
                                                          const isMasked =
                                                            pf.masked &&
                                                            currentActor &&
                                                            currentActor.role !== "admin" &&
                                                            !(pf.masked_allowed_roles || []).includes(
                                                              currentActor.role
                                                            );
                                                          return `${pf.display_label || pf.name}: ${
                                                            isMasked
                                                              ? "🔒已脱敏"
                                                              : String(row[pf.name] ?? "—")
                                                          }`;
                                                        })
                                                        .join(" · "),
                                                    })
                                                  : null,
                                              ],
                                            },
                                            rid
                                          );
                                        }),
                                      }),
                                      // 2) Selected Instance Read-Only Dossier (ZERO <input> elements!)
                                      renderDossierPanel(),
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
                                style: { fontSize: "12px", fontWeight: 700, color: "#1e40af" },
                                children:
                                  "👇 已为您展开关联受控动作单（原值已自动回显，提交后上方只读视图实时刷新）：",
                              }),
                              jsx("button", {
                                type: "button",
                                className: "oo-btn",
                                onClick: () => setLaunchedAction(null),
                                children: "✕ 收起动作单",
                              }),
                            ],
                          }),
                          jsx(
                            OoInlineCounterWorkbench,
                            {
                              initialData: {
                                base_url: baseUrl,
                                selected_actor_id: currentActor?.actor_id || actorId,
                                selected_action: launchedAction.actionName,
                                prefill_params:
                                  launchedAction.objectId && activeOt
                                    ? { [activeOt.primary_key]: launchedAction.objectId }
                                    : {},
                                studio_snapshot: snap,
                              },
                              onActionCommitted: () =>
                                refreshObjectView(currentActor?.actor_id || actorId),
                              onInstanceSwitched: () =>
                                refreshObjectView(currentActor?.actor_id || actorId),
                            },
                            `${launchedAction.actionName}::${launchedAction.objectId}::${currentActor?.actor_id || actorId}`
                          ),
                        ],
                      })
                    : null,
                ],
              })
            : null,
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

    function OoCounterChatNode({ node }) {
      const payload = node?.data;
      if (!payload || typeof payload !== "object") return null;
      const { toolName, result } = payload;
      if (!result || result.ok !== true) return null;

      if (toolName === `${MCP_PREFIX}builder_present_view`) {
        if (result.card_type === "oo_object_view" || result.view_kind === "object_view") {
          return jsx(OoInlineObjectViewCard, { data: result });
        }
        return jsx(OoInlineDiagramCard, { data: result });
      }
      if (toolName === `${MCP_PREFIX}builder_roleplay`) {
        if (result.mode === "open_form") {
          return jsx(OoInlineCounterWorkbench, { initialData: result });
        }
        return jsx("div", {
          className: "oo-inline-card",
          style: { padding: "2px 12px 12px" },
          children: jsx(OoReceiptBanner, { receipt: result }),
        });
      }
      if (toolName === `${MCP_PREFIX}builder_simtest_run`) {
        return jsx(OoInlineSimtestCard, { data: result });
      }
      return null;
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
        detail = resJson?.business_hint || "规则门禁拦截";
      } else if (resJson) {
        if (rawName === "builder_create_ontology" || rawName === "builder_switch_ontology") {
          detail = `${resJson.title_zh || ""} (${resJson.model_id || ""})`;
        } else if (rawName === "builder_manage_instances") {
          detail = `当前实例账本：${resJson.active_instance?.title_zh || resJson.active_instance_id || ""} (${resJson.active_instance_id || ""})`;
        } else if (rawName === "builder_migrate_m0") {
          detail = `${resJson.dry_run ? "预演" : "已完成"} M0 原子迁移（扫描 ${resJson.scanned_records ?? 0} 条 · 更新 ${resJson.updated_records ?? 0} 条）`;
        } else if (rawName === "builder_apply_batch") {
          detail = `一次性应用 ${resJson.applied_count || 0} 项变更（${resJson.object_type_count ?? 0} 个领域对象 · ${resJson.action_count ?? 0} 项动作）`;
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
            resJson.view_kind === "object_view"
              ? `已在对话流展开只读对象视图${resJson.caption_zh ? `（${resJson.caption_zh}）` : ""}`
              : resJson.caption_zh || resJson.view_kind || "已内嵌至对话流";
        } else if (rawName === "builder_roleplay") {
          detail =
            resJson.mode === "open_form"
              ? "已在对话流打开柜面动作单"
              : resJson.accepted
                ? "执行通过"
                : resJson.business_hint || "已被规则门禁拦截";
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
