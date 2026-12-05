#!/usr/bin/env python3
"""Autonomous Human-Like Interactive Subjective Judge for OpenOntology Builder & UI Cards.

Spawns an isolated OpenOntology Builder server + a live Playwright Chromium browser running
the real ``dsh_plugin/lib/client.js`` cards, and hands control to an independent, naive,
common-sense Business User Agent (zero engineering rules, zero hard-oracle spoilers).

The Business User Agent autonomously:
1. Chats freely with ``oo-builder`` (via real ``dsh --profile headless``) to build, evolve,
   trim, question, and verify a real business scenario;
2. Directly operates the real rendered Chromium cards (clicking tabs, switching ledgers and
   internal/external perspectives, filling & submitting action forms, running functions,
   checking inbox & actors, sending external natural-language requests);
3. Produces a genuine, unprompted human judgment of rationality (合理性) and usability (易用性).
"""

from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Mapping
import urllib.request

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response
import uvicorn

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from examples.enterprise_console_app import build_console_service
from open_ontology.console_server import check_agy_cli_auth, create_console_app
from open_ontology.simulation_test import (
    _call_agy_cli_json,
    _call_llm_json,
    _extract_json_dict,
    _resolve_judge_llm_config,
)

CARD_TOOL_SUFFIXES = (
    "builder_present_view",
    "builder_roleplay",
    "builder_simtest_run",
)

HUMAN_JUDGE_SYSTEM_PROMPT = """你是一位具备正常人类常识、完全不懂软件开发与计算机术语的普通业务人员。

你的唯一职责是：亲自上手试用这套「对话式业务系统搭建工具（Builder）」，主观评判**「Builder 的对话交互」和「屏幕上弹出的每一张页面卡片」的合理性与易用性**（包括视觉排版、图表清晰度、交互顺手度与反馈是否明确）。

重要边界：
- **不要去评判具体业务方案/行业模型本身合不合理**（例如某行业该设几级审批、金额定多少、该有几个状态，这些都不是你的打分对象）；
- 你可以**自由想象任何一个你熟悉的行业或日常业务**（比如连锁餐饮、汽修厂、口腔诊所、物业报修、仓储物流、酒店客房、采购合同等），纯粹把它当成测试素材，用来把 Builder 的对话和各类卡片的功能尽量全面地跑一遍；
- 你能**亲眼看到每一步的真实高清页面截图**，并且能**亲自点击卡片上的一切可交互元素**（页签、按钮、图表里的节点/连线/岗位气泡、台账卡片行、放大全屏、下拉框、表单提交、滚动查看被裁切图表）；
- 你的打分和吐槽，只针对**工具本身好不好用、合不合理、看着舒不舒服**：
  - 助手聊天时的回应方式、卡片弹出时机和数量是否自然合理（有没有没问乱弹、弹出一堆内部测试卡片或重复卡片、说法绕口等）；
  - 每一张卡片的视觉排版与信息层级（有没有文字折行错位、图表裁切/箭头穿线重叠、留白怪异、按钮拥挤、看不清重点）；
  - 交互是否直觉顺手（点页签、点图上节点/连线、点列表行看详情、切角色/外部角色/账本、填表提交成功或被拦后的界面反馈有没有让人困惑或误操作）。

请尽量在一轮体验里把 Builder 的典型交互和卡片能力都亲自试到：
1. 随便想象一个业务场景，用大白话让助手搭出来，看它怎么回复、弹了哪些卡片；
2. 亲自在业务蓝图卡片上切换页签，并**试着直接点击图表里的对象节点、动作连线或岗位节点**，看看联动详情好不好用、图画得清不清楚；
3. 试试中途提一个修改或删除要求（比如改条规矩或删掉某个不需要的东西），感受修改交互顺不顺手；
4. 让助手打开业务台账，亲自在卡片上点一条记录看详情、切换内部不同岗位视角、填表提交真实业务动作（也可试一次不合规操作）、看看待办/函数/人员等页签；如果业务涉及客户/外部来件，再让助手打开「接待柜台」试一次外部角色提问或提交需求；
5. 顺便用大白话问助手一个纯概念问题（比如某个词什么意思），看看对话交互是不是自然清爽；
6. 最后调用 `finish`，用普通正常人类的口吻给出完全真实、不客气也不编造的「Builder 交互与卡片」主观评审。

每次只能输出**一个严格合法的 JSON 动作**（不要输出 JSON 以外的文字；字符串内引号用中文引号「」）：
- 和助手对话：
  {"op": "chat", "thought": "我此刻想测试什么交互", "message": "发给助手的中文消息"}
- 切换当前查看/操作的卡片（当屏幕上有多张卡片时，card_index 填卡片清单里的编号 0/1/2...）：
  {"op": "focus_card", "thought": "想看看或操作哪张卡片", "card_index": 0}
- 点击当前卡片上的任意可点击元素（按钮、页签、图表里的节点/连线、列表卡片/行等；target 优先填清单里的 elem_id 如 "e5"，也可填文字子串）：
  {"op": "click", "thought": "为什么点它", "target": "e5"}
- 切换当前卡片上的下拉框（select_index 填编号 0/1/2...，option 填选项文字子串）：
  {"op": "select", "thought": "为什么切这个", "select_index": 0, "option": "选项文字"}
- 在当前卡片上一次填写一个或多个输入框/文本域（fields 为数组，可一次填完整个表单）：
  {"op": "fill_form", "thought": "填写表单字段", "fields": [{"input_index": 0, "value": "内容1"}, {"input_index": 1, "value": "内容2"}]}
- 滚动/拖移当前卡片中超出窗口的图表或列表区域（direction 为 "right" / "left" / "down" / "up"）：
  {"op": "scroll", "thought": "图太宽了向右滑看看后面", "direction": "right"}
- 结束体验并给出最终人类主观评审（请尽量先完整体验对话、看图点图、改删、切身份操作表单和提问后再结束）：
  {
    "op": "finish",
    "verdict": "PASS" | "WARN" | "FAIL",
    "score": 0到100整数,
    "rationality_score": 0到100整数,
    "usability_score": 0到100整数,
    "journey_highlights_zh": ["我实际操作了哪些对话和卡片交互、眼睛看到了什么、直观感受是什么"],
    "confused_or_awkward_points": ["Builder 对话或页面卡片本身（含视觉排版与交互反馈）让人困惑、反直觉、多余、看不全或难用的地方"],
    "what_worked_well": ["Builder 对话或卡片中设计得顺手、清晰、省心的地方"],
    "improvement_suggestions": ["针对 Builder 交互与卡片最值得优先改进的地方"],
    "rationale_zh": "200字以内，用普通用户的口吻总结这套工具的交互和卡片合理性与易用性"
  }
"""

_SCREEN_INSPECT_JS = """([activeIdx, newCardStartIdx]) => {
  for (const prev of document.querySelectorAll('[data-oo-judge-id]')) {
    prev.removeAttribute('data-oo-judge-id');
  }
  const root = document.getElementById('chat-cards');
  if (!root) {
    return { card_count: 0, active_card_index: -1, is_modal_open: false, all_cards: [], visual_notes: [], scrollable_dirs: [], screen_text: '（当前屏幕还没有弹出任何卡片）', clickables: [], selects: [], inputs: [], card_kind: 'none', card_notice: '', card_view: null };
  }
  const cardEls = Array.from(root.children);
  if (cardEls.length === 0) {
    return { card_count: 0, active_card_index: -1, is_modal_open: false, all_cards: [], visual_notes: [], scrollable_dirs: [], screen_text: '（当前屏幕还没有弹出任何卡片）', clickables: [], selects: [], inputs: [], card_kind: 'none', card_notice: '', card_view: null };
  }
  const idx = (activeIdx >= 0 && activeIdx < cardEls.length) ? activeIdx : (cardEls.length - 1);
  const activeCard = cardEls[idx];
  const isVisible = (el) => {
    if (!el || el.nodeType !== 1) return false;
    const st = window.getComputedStyle(el);
    if (!st || st.display === 'none' || st.visibility === 'hidden' || st.opacity === '0') return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };

  // Detect fullscreen modal overlay if open
  let scopeEl = activeCard;
  let isModalOpen = false;
  const fixedOverlays = Array.from(document.querySelectorAll('div')).filter((d) => {
    if (!isVisible(d)) return false;
    const st = window.getComputedStyle(d);
    if (st.position !== 'fixed') return false;
    const r = d.getBoundingClientRect();
    return r.width >= 400 && r.height >= 300;
  });
  if (fixedOverlays.length > 0) {
    scopeEl = fixedOverlays[fixedOverlays.length - 1];
    isModalOpen = true;
  }

  const allCards = cardEls.map((el, i) => {
    const hdr = [];
    const walkHdr = (n) => {
      if (!n || hdr.join(' ').length > 110) return;
      if (n.nodeType === 3) {
        const t = (n.nodeValue || '').trim();
        if (t) hdr.push(t);
        return;
      }
      if (n.nodeType !== 1) return;
      const tg = n.tagName.toUpperCase();
      if (tg === 'SCRIPT' || tg === 'STYLE' || tg === 'TITLE') return;
      if (tg === 'SELECT') {
        const o = n.options[n.selectedIndex];
        if (o) hdr.push(`[${o.text.trim()}]`);
        return;
      }
      for (const ch of n.childNodes) walkHdr(ch);
    };
    walkHdr(el);
    return {
      card_index: i,
      is_new_this_turn: newCardStartIdx >= 0 && i >= newCardStartIdx,
      is_focused: i === idx,
      header_preview: hdr.join(' ').replace(/\\s+/g, ' ').trim().slice(0, 96),
    };
  });

  const parts = [];
  const walk = (node) => {
    if (!node) return;
    if (node.nodeType === 3) {
      const t = (node.nodeValue || '').trim();
      if (t) parts.push(t);
      return;
    }
    if (node.nodeType !== 1) return;
    const tag = node.tagName;
    if (tag === 'SCRIPT' || tag === 'STYLE' || tag.toUpperCase() === 'TITLE') return;
    const st = window.getComputedStyle(node);
    if (st && (st.display === 'none' || st.visibility === 'hidden')) return;
    if (tag === 'SELECT') {
      const selOpt = node.options[node.selectedIndex];
      parts.push(`[下拉框当前=${selOpt ? selOpt.text.trim() : ''}]`);
      return;
    }
    if (tag === 'INPUT' || tag === 'TEXTAREA') {
      const v = node.type === 'checkbox' ? String(node.checked) : (node.value || '');
      parts.push(`[输入框:${node.placeholder || ''} 值=${v}]`);
      return;
    }
    for (const c of node.childNodes) walk(c);
    if (['DIV', 'P', 'TR', 'LI', 'H1', 'H2', 'H3', 'SECTION'].includes(tag)) parts.push('\\n');
  };
  walk(scopeEl);

  // Discover ALL clickable elements: buttons, SVG pointer groups (nodes/edges), clickable cards/rows/pills
  const clickables = [];
  const taggedEls = [];
  const addClickable = (el, kind, label, active) => {
    const cleanLabel = (label || '').replace(/\\s+/g, ' ').trim().slice(0, 64);
    if (!cleanLabel) return;
    if (clickables.length >= 52) return;
    const eid = `e${clickables.length}`;
    el.setAttribute('data-oo-judge-id', eid);
    taggedEls.push(el);
    clickables.push({
      elem_id: eid,
      kind,
      label: cleanLabel,
      ...(active ? { active: true } : {}),
    });
  };

  for (const b of Array.from(scopeEl.querySelectorAll('button')).filter((x) => isVisible(x) && !x.disabled)) {
    const txt = (b.innerText || b.textContent || '').replace(/\\s+/g, ' ').trim();
    addClickable(b, 'button', txt, b.getAttribute('data-active') === 'true');
  }

  for (const g of Array.from(scopeEl.querySelectorAll('svg g')).filter(isVisible)) {
    const st = window.getComputedStyle(g);
    if (st.cursor !== 'pointer') continue;
    // Skip if ancestor <g> is already tagged
    if (g.parentElement && g.parentElement.closest('g[data-oo-judge-id]')) continue;
    // Read ONLY visible <text> children (never invisible <title> hover tooltips!)
    const txt = Array.from(g.querySelectorAll('text')).map((t) => (t.textContent || '').trim()).filter(Boolean).join(' ').replace(/\\s+/g, ' ').trim();
    addClickable(g, 'svg_node', txt, false);
  }

  for (const el of Array.from(scopeEl.querySelectorAll('tr, div, a, span, [role="button"]')).filter(isVisible)) {
    if (el.hasAttribute('data-oo-judge-id')) continue;
    if (el.tagName === 'BUTTON' || el.closest('button') || el.closest('svg')) continue;
    const st = window.getComputedStyle(el);
    if (st.cursor !== 'pointer') continue;
    // Avoid tagging large wrapper divs that contain interactive children
    if (el.querySelector('[data-oo-judge-id], button, select, input, textarea')) continue;
    if (el.parentElement && el.parentElement.closest('[data-oo-judge-id]')) continue;
    const r = el.getBoundingClientRect();
    if (r.width > 950 && r.height > 260) continue;
    const txt = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
    addClickable(el, 'card_or_row', txt, false);
  }

  const readLabelInfo = (node) => {
    if (!node) return { text: '', hasStar: false };
    const hasStar = Boolean(node.querySelector && node.querySelector('.oo-req-star'));
    const outParts = [];
    const walkLbl = (n) => {
      if (!n) return;
      if (n.nodeType === 3) {
        const t = (n.nodeValue || '').trim();
        if (t) outParts.push(t);
        return;
      }
      if (n.nodeType !== 1) return;
      const tg = (n.tagName || '').toUpperCase();
      if (['SCRIPT', 'STYLE', 'TITLE', 'INPUT', 'SELECT', 'TEXTAREA', 'BUTTON'].includes(tg)) return;
      if (n.classList && n.classList.contains('oo-badge')) return;
      const st = window.getComputedStyle(n);
      if (st && (st.display === 'none' || st.visibility === 'hidden')) return;
      for (const ch of n.childNodes) walkLbl(ch);
    };
    walkLbl(node);
    return {
      text: outParts.join(' ').replace(/\\s+/g, ' ').trim(),
      hasStar,
    };
  };

  const isPlausibleCaptionEl = (cand) => {
    if (!isVisible(cand)) return false;
    const tg = (cand.tagName || '').toUpperCase();
    if (!['LABEL', 'SPAN', 'DIV', 'P', 'SMALL', 'STRONG', 'H4', 'H5', 'H6'].includes(tg)) return false;
    if (cand.classList && cand.classList.contains('oo-badge')) return false;
    if (cand.querySelector('input, select, textarea, table, svg')) return false;
    const r = cand.getBoundingClientRect();
    if (r.height > 64) return false;
    const info = readLabelInfo(cand);
    return info.text.length >= 1 && info.text.length <= 80;
  };

  const extractFieldMeta = (el) => {
    let rawText = '';
    let hasStar = false;

    const lbIds = (el.getAttribute('aria-labelledby') || '').trim().split(/\\s+/).filter(Boolean);
    if (lbIds.length > 0) {
      const lbParts = [];
      for (const id of lbIds) {
        const refEl = document.getElementById(id);
        if (refEl) {
          const info = readLabelInfo(refEl);
          if (info.hasStar) hasStar = true;
          if (info.text) lbParts.push(info.text);
        }
      }
      rawText = lbParts.join(' ').trim();
    }

    if (!rawText) {
      const al = (el.getAttribute('aria-label') || '').trim();
      if (al) rawText = al;
    }

    if (!rawText) {
      const lblEls = [];
      if (el.labels && el.labels.length > 0) {
        for (const lb of Array.from(el.labels)) lblEls.push(lb);
      }
      const closestLbl = el.closest('label');
      if (closestLbl && !lblEls.includes(closestLbl)) lblEls.push(closestLbl);
      if (lblEls.length > 0) {
        const lbParts = [];
        for (const lb of lblEls) {
          const info = readLabelInfo(lb);
          if (info.hasStar) hasStar = true;
          if (info.text) lbParts.push(info.text);
        }
        rawText = lbParts.join(' ').trim();
      }
    }

    if (!rawText) {
      const box = el.closest('.oo-field-box');
      if (box) {
        const cap = box.querySelector('label, .oo-field-label');
        if (cap && !cap.querySelector('input, select, textarea')) {
          const info = readLabelInfo(cap);
          if (info.hasStar) hasStar = true;
          if (info.text) rawText = info.text;
        }
      }
    }

    if (!rawText) {
      const prev = el.previousElementSibling;
      if (isPlausibleCaptionEl(prev)) {
        const info = readLabelInfo(prev);
        if (info.hasStar) hasStar = true;
        if (info.text) rawText = info.text;
      }
    }

    if (!rawText && el.parentElement) {
      const ctrlCount = Array.from(el.parentElement.querySelectorAll('input, select, textarea')).filter(isVisible).length;
      if (ctrlCount === 1) {
        const prevWrap = el.parentElement.previousElementSibling;
        if (isPlausibleCaptionEl(prevWrap)) {
          const info = readLabelInfo(prevWrap);
          if (info.hasStar) hasStar = true;
          if (info.text) rawText = info.text;
        }
      }
    }

    const starInText = /\\*/.test(rawText);
    const required = Boolean(el.required || el.getAttribute('aria-required') === 'true' || hasStar || starInText);
    const label = rawText
      .replace(/\\s*\\*\\s*/g, ' ')
      .replace(/\\s+([（(])/g, '$1')
      .replace(/[：:]\\s*$/, '')
      .replace(/\\s+/g, ' ')
      .trim()
      .slice(0, 64);
    return { label, required };
  };

  const selectIdxMap = new WeakMap();
  const selectObjMap = new WeakMap();
  const selects = Array.from(scopeEl.querySelectorAll('select'))
    .filter(isVisible)
    .map((s, i) => {
      const meta = extractFieldMeta(s);
      const obj = {
        idx: i,
        label: meta.label,
        required: meta.required,
        current: s.options[s.selectedIndex] ? s.options[s.selectedIndex].text.trim() : '',
        options: Array.from(s.options)
          .map((o) => (o.disabled ? `${o.text.trim()} [已禁用]` : o.text.trim()))
          .slice(0, 16),
      };
      selectIdxMap.set(s, i);
      selectObjMap.set(s, obj);
      return obj;
    });

  const inputIdxMap = new WeakMap();
  const inputObjMap = new WeakMap();
  const allVisibleInputs = Array.from(scopeEl.querySelectorAll('input, textarea')).filter(isVisible);
  const inputsFull = allVisibleInputs.map((inp, i) => {
    const meta = extractFieldMeta(inp);
    const obj = {
      idx: i,
      label: meta.label,
      required: meta.required,
      tag: inp.tagName.toLowerCase(),
      type: inp.type || 'text',
      placeholder: inp.placeholder || '',
      value: inp.type === 'checkbox' ? String(inp.checked) : String(inp.value || ''),
    };
    inputIdxMap.set(inp, i);
    inputObjMap.set(inp, obj);
    return obj;
  });
  const inputs = inputsFull.slice(0, 14);

  const getElemId = (el) => (el && el.getAttribute && el.getAttribute('data-oo-judge-id')) || '';
  const cleanText = (el, maxLen = 160) => {
    if (!el || !isVisible(el)) return '';
    return String(el.innerText || el.textContent || '')
      .replace(/\\s+/g, ' ')
      .trim()
      .slice(0, maxLen);
  };
  const toSelectCtrl = (selEl) => {
    if (!selEl || !isVisible(selEl) || !selectObjMap.has(selEl)) return null;
    const o = selectObjMap.get(selEl);
    return {
      sel: o.idx,
      label: o.label || '',
      req: Boolean(o.required),
      val: o.current || '',
      opts: o.options || [],
    };
  };
  const toFieldCtrl = (el, extraOpts = {}) => {
    if (!el || !isVisible(el)) return null;
    if (el.hasAttribute('data-oo-locked-param')) {
      const box = el.closest('.oo-field-box');
      const cap = box ? box.querySelector('label, .oo-field-label') : null;
      const lbl = cap ? readLabelInfo(cap).text.replace(/\\s*\\*\\s*/g, ' ').trim() : String(el.getAttribute('data-oo-locked-param') || '');
      return {
        label: lbl.slice(0, 64),
        val: cleanText(el, 120),
        locked: true,
      };
    }
    if (el.hasAttribute('data-oo-multi-link-picker')) {
      const box = el.closest('.oo-field-box');
      const cap = box ? box.querySelector('label, .oo-field-label') : null;
      const capInfo = cap ? readLabelInfo(cap) : { text: '', hasStar: false };
      const req = Boolean(capInfo.hasStar || /\\*/.test(capInfo.text));
      const lbl = (capInfo.text || String(el.getAttribute('data-oo-multi-link-picker') || ''))
        .replace(/\\s*\\*\\s*/g, ' ')
        .replace(/\\s+([（(])/g, '$1')
        .replace(/[：:]\\s*$/, '')
        .trim()
        .slice(0, 64);
      const chips = Array.from(el.querySelectorAll('[data-oo-multi-link-option]'))
        .filter(isVisible)
        .slice(0, 24)
        .map((b) => ({
          id: getElemId(b),
          label: cleanText(b, 64).replace(/^✓\\s*/, ''),
          on: b.getAttribute('data-selected') === 'true',
        }))
        .filter((c) => c.label);
      return {
        label: lbl,
        req,
        chips,
      };
    }
    if (el.tagName === 'SELECT' && selectObjMap.has(el)) {
      const o = selectObjMap.get(el);
      return {
        label: o.label || '',
        req: Boolean(o.required),
        sel: o.idx,
        val: o.current || '',
        opts: o.options || [],
        locked: Boolean(el.disabled),
        synced: Boolean(extraOpts.synced),
      };
    }
    if ((el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') && inputObjMap.has(el)) {
      const o = inputObjMap.get(el);
      return {
        label: o.label || '',
        req: Boolean(o.required),
        in: o.idx,
        val: o.value || '',
        locked: Boolean(el.disabled),
        synced: Boolean(extraOpts.synced),
        placeholder: o.label ? '' : (o.placeholder || ''),
      };
    }
    return null;
  };
  const extractFormBox = (rootEl) => {
    if (!rootEl || !isVisible(rootEl)) return null;
    const actionChoices = Array.from(rootEl.querySelectorAll('[data-oo-action-choice]'))
      .filter(isVisible)
      .slice(0, 16)
      .map((b) => ({
        id: getElemId(b),
        label: cleanText(b, 64),
        on: b.getAttribute('data-active') === 'true',
      }));
    const activeChoice = actionChoices.find((c) => c.on);
    const fields = [];
    const seenFieldEl = new Set();
    const rawCtrls = Array.from(
      rootEl.querySelectorAll('[data-oo-locked-param], [data-oo-multi-link-picker], input, textarea, select')
    ).filter(isVisible);
    for (const c of rawCtrls) {
      if (seenFieldEl.has(c)) continue;
      if (c.hasAttribute('data-oo-param-search')) continue;
      const inPicker = c.closest('[data-oo-multi-link-picker]');
      if (inPicker && c !== inPicker) continue;
      if (c.hasAttribute('data-oo-actor-ref-select') && c.closest('[data-oo-functions-runner]')) continue;
      seenFieldEl.add(c);
      const fc = toFieldCtrl(c);
      if (fc) fields.push(fc);
    }
    const submitBtn =
      rootEl.querySelector('[data-oo-submit-action="commit"]') ||
      rootEl.querySelector('[data-oo-submit-add-field]') ||
      rootEl.querySelector('[data-oo-submit-onboard]') ||
      rootEl.querySelector('[data-oo-submit-counter-form]');
    const blockedEl = rootEl.querySelector('[data-oo-preblocked-escalation="true"]');
    const receiptEl = rootEl.querySelector('[data-oo-receipt]');
    return {
      action: activeChoice ? activeChoice.label : '',
      action_choices: actionChoices,
      fields,
      submit: submitBtn && isVisible(submitBtn) ? getElemId(submitBtn) : '',
      blocked: cleanText(blockedEl, 200),
      receipt: cleanText(receiptEl, 240),
    };
  };

  const extractNotice = (cardEl) => {
    const noticeSelectors = [
      '[data-oo-card-error="true"]',
      '[data-oo-field-error="true"]',
      '[data-oo-field-notice="true"]',
      '[data-oo-inbox-notice="true"]',
      '[data-oo-staff-notice="true"]',
      '[data-oo-copilot-readonly-notice="true"]',
      '[data-oo-handoff-notice="true"]',
      '[data-oo-drift-notice="true"]',
      '[data-oo-actor-switched-notice]',
      '.oo-error',
    ];
    const msgs = [];
    for (const sel of noticeSelectors) {
      for (const el of Array.from(cardEl.querySelectorAll(sel)).filter(isVisible)) {
        const t = cleanText(el, 180);
        if (t && !msgs.includes(t)) msgs.push(t);
      }
    }
    return msgs.join(' | ').slice(0, 320);
  };

  const extractStructuredCardView = (rootEl) => {
    const findLayer = (selector) =>
      rootEl.matches(selector) ? rootEl : rootEl.querySelector(selector);

    const rcEl = findLayer('[data-oo-reception-counter="true"], [data-oo-card-layer="external-counter"]');
    if (rcEl && isVisible(rcEl)) {
      const instSel = rcEl.querySelector('[data-oo-instance-select="true"]');
      const instBadge = rcEl.querySelector('[data-oo-instance-badge]');
      const extSel = rcEl.querySelector('[data-oo-reception-external-role="true"]');
      const actions = Array.from(rcEl.querySelectorAll('[data-oo-counter-action-pill]'))
        .filter(isVisible)
        .slice(0, 12)
        .map((b) => ({
          id: getElemId(b),
          label: cleanText(b, 64),
          on: b.getAttribute('data-active') === 'true',
        }));
      const catalog = Array.from(rcEl.querySelectorAll('[data-oo-disclosure-record-id]'))
        .filter(isVisible)
        .slice(0, 20)
        .map((el) => ({
          id: getElemId(el),
          label: cleanText(el, 100),
          on: el.getAttribute('data-selected') === 'true',
        }))
        .filter((x) => x.label);
      const leftFields = Array.from(rcEl.querySelectorAll('[data-oo-counter-param]'))
        .filter(isVisible)
        .slice(0, 20)
        .map((el) => toFieldCtrl(el, { synced: Boolean(el.closest('[data-oo-synced-by-chat="true"]')) }))
        .filter(Boolean);
      const expandOptBtn = rcEl.querySelector('[data-oo-toggle-reception-optional="true"]');
      const submitFormBtn = rcEl.querySelector('[data-oo-submit-counter-form="true"]');
      const leftForm =
        leftFields.length > 0 || (submitFormBtn && isVisible(submitFormBtn)) || (expandOptBtn && isVisible(expandOptBtn))
          ? {
              fields: leftFields,
              expand_optional: expandOptBtn && isVisible(expandOptBtn) ? getElemId(expandOptBtn) : '',
              submit: submitFormBtn && isVisible(submitFormBtn) ? getElemId(submitFormBtn) : '',
            }
          : null;
      const turns = Array.from(rcEl.querySelectorAll('[data-oo-counter-user-msg="true"], [data-oo-turn-phase]'))
        .filter(isVisible)
        .slice(-16)
        .map((el) => ({
          who: el.hasAttribute('data-oo-counter-user-msg') ? 'user' : 'counter',
          phase: String(el.getAttribute('data-oo-turn-phase') || ''),
          text: cleanText(el, 240),
        }))
        .filter((t) => t.text);
      const chatInputEl = rcEl.querySelector('[data-oo-reception-input="true"]');
      const sendChatBtn = rcEl.querySelector('[data-oo-send-negotiation-turn="true"]');
      const confirmBtn = rcEl.querySelector('[data-oo-confirm-proposal="true"]');
      const reviseBtn = rcEl.querySelector('[data-oo-revise-proposal="true"]');
      const receiptEl = rcEl.querySelector('[data-oo-materialized-receipt="true"]');
      const rightChat =
        turns.length > 0 || (chatInputEl && isVisible(chatInputEl)) || (confirmBtn && isVisible(confirmBtn)) || (receiptEl && isVisible(receiptEl))
          ? {
              turns,
              in: chatInputEl && isVisible(chatInputEl) && inputIdxMap.has(chatInputEl) ? inputIdxMap.get(chatInputEl) : null,
              send: sendChatBtn && isVisible(sendChatBtn) ? getElemId(sendChatBtn) : '',
              confirm: confirmBtn && isVisible(confirmBtn) ? getElemId(confirmBtn) : '',
              revise: reviseBtn && isVisible(reviseBtn) ? getElemId(reviseBtn) : '',
              receipt: cleanText(receiptEl, 240),
            }
          : null;
      return {
        card_kind: 'external-counter',
        card_notice: extractNotice(rcEl),
        card_view: {
          kind: 'external-counter',
          ledger: toSelectCtrl(instSel),
          ledger_text: instSel && isVisible(instSel) ? '' : cleanText(instBadge, 64),
          ext_role: toSelectCtrl(extSel),
          counter_role: cleanText(rcEl.querySelector('[data-oo-reception-counter-role="true"]'), 80),
          banner: cleanText(rcEl.querySelector('[data-oo-reception-isolation-banner="true"]'), 160),
          actions,
          catalog,
          left_form: leftForm,
          right_chat: rightChat,
        },
      };
    }

    const stEl = findLayer('[data-oo-simtest-card]');
    if (stEl && isVisible(stEl)) {
      const scenariosEl = stEl.querySelector('[data-oo-simtest-scenarios="true"]');
      const scenarioLines = [];
      if (scenariosEl && isVisible(scenariosEl)) {
        for (const ch of Array.from(scenariosEl.children).slice(1, 25)) {
          const t = cleanText(ch, 200);
          if (t) scenarioLines.push(t);
        }
        if (scenarioLines.length === 0) {
          const fallbackSc = cleanText(scenariosEl, 1000);
          if (fallbackSc) scenarioLines.push(fallbackSc);
        }
      }
      const cexEl = stEl.querySelector('[data-oo-simtest-counterexamples="true"]');
      const cexLines = [];
      if (cexEl && isVisible(cexEl)) {
        for (const ch of Array.from(cexEl.children).slice(0, 12)) {
          const t = cleanText(ch, 220);
          if (t) cexLines.push(t);
        }
      }
      return {
        card_kind: 'simtest-report',
        card_notice: extractNotice(stEl),
        card_view: {
          kind: 'simtest-report',
          verdict: String(stEl.getAttribute('data-oo-simtest-card') || ''),
          mode: cleanText(stEl.querySelector('[data-oo-simtest-mode]'), 80),
          ledger: cleanText(stEl.querySelector('[data-oo-simtest-ledger]'), 80),
          db_stats: cleanText(stEl.querySelector('[data-oo-simtest-dbstats="true"]'), 240),
          warnings: Array.from(stEl.querySelectorAll('[data-oo-simtest-warning="true"]')).filter(isVisible).map((w) => cleanText(w, 220)).filter(Boolean),
          scenarios: scenarioLines,
          counterexamples: cexLines,
        },
      };
    }

    const bpEl = findLayer('[data-oo-card-layer="m1-blueprint"]');
    if (bpEl && isVisible(bpEl)) {
      const topTabBar = bpEl.querySelector('.oo-seg');
      const tabs = topTabBar
        ? Array.from(topTabBar.querySelectorAll('.oo-seg-btn'))
            .filter(isVisible)
            .map((b) => ({ id: getElemId(b), label: cleanText(b, 48), on: b.getAttribute('data-active') === 'true' }))
        : [];
      const nodes = Array.from(bpEl.querySelectorAll('[data-oo-domain-node]'))
        .filter(isVisible)
        .slice(0, 30)
        .map((el) => ({
          id: getElemId(el),
          label: cleanText(el, 64) || String(el.getAttribute('data-oo-domain-node') || ''),
        }));
      const edges = Array.from(bpEl.querySelectorAll('[data-oo-fsm-action]'))
        .filter(isVisible)
        .slice(0, 30)
        .map((el) => ({
          id: getElemId(el),
          label: cleanText(el, 64) || String(el.getAttribute('data-oo-fsm-action') || ''),
        }));
      const inspEl = bpEl.querySelector('[data-oo-domain-inspector]');
      let inspector = null;
      if (inspEl && isVisible(inspEl)) {
        const fldRows = [];
        for (const tr of Array.from(inspEl.querySelectorAll('table tbody tr')).filter(isVisible).slice(0, 24)) {
          const t = cleanText(tr, 100);
          if (t) fldRows.push(t);
        }
        const childLinks = Array.from(inspEl.querySelectorAll('[data-oo-child-detail-row]'))
          .filter(isVisible)
          .slice(0, 12)
          .map((row) => {
            const gotoBtn = row.querySelector('[data-oo-goto-child-ot]');
            return {
              label: cleanText(row, 80) || String(row.getAttribute('data-oo-child-detail-row') || ''),
              goto: gotoBtn && isVisible(gotoBtn) ? getElemId(gotoBtn) : '',
            };
          });
        const addBtn = inspEl.querySelector('[data-oo-open-add-field="true"]');
        const addFormEl = inspEl.querySelector('[data-oo-add-field-form="true"]');
        const inspTitle = cleanText(inspEl.querySelector('.oo-card-title'), 64)
          .replace(/^业务对象详情\\s*·\\s*/, '')
          .trim();
        inspector = {
          obj: inspTitle || String(inspEl.getAttribute('data-oo-domain-inspector') || ''),
          fields: fldRows,
          children: childLinks,
          add_btn: addBtn && isVisible(addBtn) ? getElemId(addBtn) : '',
          add_form: extractFormBox(addFormEl),
        };
      }
      const rolesPanel = bpEl.querySelector('[data-oo-roles-panel="true"]');
      const roles = [];
      let sopEditor = null;
      if (rolesPanel && isVisible(rolesPanel)) {
        const roleRows = Array.from(rolesPanel.querySelectorAll('table tbody tr')).filter(isVisible);
        if (roleRows.length > 0) {
          for (const tr of roleRows.slice(0, 20)) {
            const nameCell = tr.querySelector('td strong') || tr.querySelector('td');
            const dispName = cleanText(nameCell, 64);
            const prevEl = tr.querySelector('[data-oo-role-sop-preview]');
            const editBtn = tr.querySelector('[data-oo-edit-role-sop]');
            if (dispName) {
              roles.push({
                name: dispName,
                sop: prevEl && isVisible(prevEl) ? cleanText(prevEl, 120) : '',
                edit: editBtn && isVisible(editBtn) ? getElemId(editBtn) : '',
              });
            }
          }
        } else {
          for (const btn of Array.from(rolesPanel.querySelectorAll('[data-oo-edit-role-sop]')).filter(isVisible).slice(0, 16)) {
            const tr = btn.closest('tr');
            const nameCell = tr ? (tr.querySelector('td strong') || tr.querySelector('td')) : null;
            const rAttr = String(btn.getAttribute('data-oo-edit-role-sop') || '');
            const prevEl = rAttr ? rolesPanel.querySelector(`[data-oo-role-sop-preview="${rAttr}"]`) : null;
            roles.push({
              name: cleanText(nameCell, 64) || rAttr,
              sop: cleanText(prevEl, 120),
              edit: getElemId(btn),
            });
          }
        }
        const edEl = rolesPanel.querySelector('[data-oo-role-sop-editor="true"]');
        if (edEl && isVisible(edEl)) {
          const sopIn = edEl.querySelector('[data-oo-role-sop-input="true"]');
          const sopSave = edEl.querySelector('[data-oo-save-role-sop="true"]');
          sopEditor = {
            in: sopIn && isVisible(sopIn) && inputIdxMap.has(sopIn) ? inputIdxMap.get(sopIn) : null,
            val: sopIn ? String(sopIn.value || '') : '',
            save: sopSave && isVisible(sopSave) ? getElemId(sopSave) : '',
          };
        }
      }
      const logicPanel = bpEl.querySelector('[data-oo-logic-panel="true"]');
      let subtabs = [];
      let logicItems = [];
      if (logicPanel && isVisible(logicPanel)) {
        subtabs = Array.from(logicPanel.querySelectorAll('[data-oo-logic-tab]'))
          .filter(isVisible)
          .map((b) => ({ id: getElemId(b), label: cleanText(b, 48), on: b.getAttribute('data-active') === 'true' }));
        for (const tr of Array.from(logicPanel.querySelectorAll('table tbody tr')).filter(isVisible).slice(0, 20)) {
          const t = cleanText(tr, 140);
          if (t) logicItems.push(t);
        }
      }
      return {
        card_kind: 'm1-blueprint',
        card_notice: extractNotice(bpEl),
        card_view: {
          kind: 'm1-blueprint',
          tabs,
          stale: Boolean(bpEl.matches('[data-oo-stale-blueprint="true"]') || bpEl.querySelector('[data-oo-stale-blueprint="true"]')),
          nodes,
          edges,
          inspector,
          roles,
          sop_editor: sopEditor,
          subtabs,
          items: logicItems,
        },
      };
    }

    const lgEl = findLayer('[data-oo-card-layer="m0-ledger"]');
    if (lgEl && isVisible(lgEl)) {
      const instSel = lgEl.querySelector('[data-oo-instance-select="true"]');
      const instBadge = lgEl.querySelector('[data-oo-instance-badge]');
      const actorSel = lgEl.querySelector('[data-oo-objectview-actor="true"]');
      const tabBtns = Array.from(
        lgEl.querySelectorAll('[data-oo-objectview-data-tab], [data-oo-objectview-actions-tab], [data-oo-objectview-functions-tab], [data-oo-objectview-inbox-tab], [data-oo-objectview-actors-tab]')
      )
        .filter(isVisible)
        .map((b) => ({
          id: getElemId(b),
          label: cleanText(b, 48),
          on: b.getAttribute('data-active') === 'true',
          attr:
            b.hasAttribute('data-oo-objectview-actions-tab')
              ? 'actions'
              : b.hasAttribute('data-oo-objectview-functions-tab')
                ? 'functions'
                : b.hasAttribute('data-oo-objectview-inbox-tab')
                  ? 'inbox'
                  : b.hasAttribute('data-oo-objectview-actors-tab')
                    ? 'actors'
                    : 'data',
        }));
      const activeTab = tabBtns.find((t) => t.on);
      const tabs = tabBtns.map(({ id, label, on }) => ({ id, label, on }));
      const objects = Array.from(lgEl.querySelectorAll('[data-oo-objectview-ot]'))
        .filter(isVisible)
        .slice(0, 20)
        .map((b) => ({
          id: getElemId(b),
          label: cleanText(b, 48),
          on: b.getAttribute('data-active') === 'true',
        }));

      let panel = null;
      const extPanel = lgEl.querySelector('[data-oo-external-ledger-panel]');
      const actPanel = lgEl.querySelector('[data-oo-ledger-actions-panel="true"]');
      const fnPanel = lgEl.querySelector('[data-oo-ledger-functions-panel="true"]');
      const inbPanel = lgEl.querySelector('[data-oo-ledger-inbox-panel="true"]');
      const acsPanel = lgEl.querySelector('[data-oo-actors-panel="true"]');

      if (extPanel && isVisible(extPanel)) {
        const tgtSel = extPanel.querySelector('[data-oo-external-target-select="true"]');
        const msgIn = extPanel.querySelector('[data-oo-external-message="true"]');
        const sendBtn = extPanel.querySelector('[data-oo-send-external-btn="true"]');
        panel = {
          section: 'external',
          target: toSelectCtrl(tgtSel),
          msg_in: msgIn && isVisible(msgIn) && inputIdxMap.has(msgIn) ? inputIdxMap.get(msgIn) : null,
          send: sendBtn && isVisible(sendBtn) ? getElemId(sendBtn) : '',
          summary: cleanText(extPanel, 240),
        };
      } else if ((activeTab && activeTab.attr === 'actions') || (actPanel && isVisible(actPanel))) {
        const wb = (actPanel || lgEl).querySelector('[data-oo-counter-workbench="true"]') || actPanel || lgEl;
        panel = {
          section: 'actions',
          form: extractFormBox(wb),
        };
      } else if ((activeTab && activeTab.attr === 'functions') || (fnPanel && isVisible(fnPanel))) {
        const fr = lgEl.querySelector('[data-oo-functions-runner]') || fnPanel;
        const fnSel = fr ? fr.querySelector('[data-oo-function-select="true"]') : null;
        const fnRun = fr ? fr.querySelector('[data-oo-run-function-btn="true"]') : null;
        const fnRes = fr ? fr.querySelector('[data-oo-function-result]') : null;
        const fnFields = fr
          ? Array.from(fr.querySelectorAll('input, textarea, select'))
              .filter((c) => isVisible(c) && c !== fnSel)
              .map((c) => toFieldCtrl(c))
              .filter(Boolean)
          : [];
        panel = {
          section: 'functions',
          fn_select: toSelectCtrl(fnSel),
          fields: fnFields,
          run: fnRun && isVisible(fnRun) ? getElemId(fnRun) : '',
          result_status: fnRes && isVisible(fnRes) ? String(fnRes.getAttribute('data-oo-function-result') || '') : '',
          result: cleanText(fnRes, 300),
        };
      } else if ((activeTab && activeTab.attr === 'inbox') || (inbPanel && isVisible(inbPanel))) {
        const rootInb = inbPanel || lgEl;
        const pendingDomain = Array.from(rootInb.querySelectorAll('[data-oo-pending-domain-open]'))
          .filter(isVisible)
          .slice(0, 15)
          .map((btn) => ({
            id: getElemId(btn),
            label: cleanText(btn.closest('div, li, tr') || btn, 120),
          }));
        const items = Array.from(rootInb.querySelectorAll('[data-oo-inbox-card]'))
          .filter(isVisible)
          .slice(0, 20)
          .map((c) => {
            const btns = [];
            for (const selBtn of ['[data-oo-inbox-claim]', '[data-oo-inbox-complete]', '[data-oo-inbox-reject]', '[data-oo-inbox-reject-confirm]']) {
              const b = c.querySelector(selBtn);
              if (b && isVisible(b)) btns.push({ id: getElemId(b), label: cleanText(b, 48) });
            }
            return {
              item_id: String(c.getAttribute('data-oo-inbox-card') || ''),
              summary: cleanText(c, 220),
              advice: cleanText(c.querySelector('[data-oo-copilot-advice="true"]'), 160),
              btns,
            };
          });
        panel = {
          section: 'inbox',
          pending_domain: pendingDomain,
          items,
        };
      } else if ((activeTab && activeTab.attr === 'actors') || (acsPanel && isVisible(acsPanel))) {
        const rootAcs = acsPanel || lgEl;
        const onbBtn = rootAcs.querySelector('[data-oo-toggle-onboard="true"]');
        const onbForm = rootAcs.querySelector('[data-oo-actor-onboard-form="true"]');
        const actorTableRows = Array.from(rootAcs.querySelectorAll('[data-oo-actors-table="true"] tbody tr')).filter(isVisible);
        const actorRows = actorTableRows.length > 0
          ? actorTableRows
          : Array.from(rootAcs.querySelectorAll('[data-oo-mounted-actor-row], [data-oo-human-actor-row]')).filter(isVisible);
        const staff = actorRows
          .slice(0, 30)
          .map((r) => {
            const chatBtn = r.querySelector('[data-oo-actor-chat-btn]');
            const stBtn = r.querySelector('[data-oo-actor-status-btn]');
            return {
              actor_id: '',
              summary: cleanText(r, 140),
              chat: chatBtn && isVisible(chatBtn) ? getElemId(chatBtn) : '',
              toggle: stBtn && isVisible(stBtn) ? getElemId(stBtn) : '',
            };
          });
        const drawer = rootAcs.querySelector('[data-oo-actor-chat-drawer="true"]');
        let chatDrawer = null;
        if (drawer && isVisible(drawer)) {
          const msgBox = drawer.querySelector('[data-oo-actor-chat-messages="true"]');
          const msgs = msgBox
            ? Array.from(msgBox.children).filter(isVisible).slice(-12).map((m) => cleanText(m, 220)).filter(Boolean)
            : [];
          const dIn = drawer.querySelector('[data-oo-actor-chat-input="true"]');
          const dSend = drawer.querySelector('[data-oo-actor-chat-send="true"]');
          chatDrawer = {
            msgs,
            in: dIn && isVisible(dIn) && inputIdxMap.has(dIn) ? inputIdxMap.get(dIn) : null,
            send: dSend && isVisible(dSend) ? getElemId(dSend) : '',
            pending: Boolean(drawer.querySelector('[data-oo-actor-chat-pending="true"]')),
          };
        }
        panel = {
          section: 'actors',
          onboard_btn: onbBtn && isVisible(onbBtn) ? getElemId(onbBtn) : '',
          onboard_form: extractFormBox(onbForm),
          staff,
          chat: chatDrawer,
        };
      } else {
        const searchIn = lgEl.querySelector('[data-oo-objectview-search="true"]');
        const dossierEl = lgEl.querySelector('[data-oo-objectview-dossier="true"]');
        const embEl = lgEl.querySelector('[data-oo-embedded-workbench="true"]');
        const newBtns = Array.from(lgEl.querySelectorAll('[data-oo-launch-governed-action]'))
          .filter((b) => isVisible(b) && (!dossierEl || !dossierEl.contains(b)))
          .slice(0, 8)
          .map((b) => ({ id: getElemId(b), label: cleanText(b, 64) }));
        const rows = Array.from(lgEl.querySelectorAll('[data-oo-catalog-item]'))
          .filter(isVisible)
          .slice(0, 25)
          .map((item) => ({
            id: getElemId(item),
            summary: cleanText(item, 140),
          }));
        let detail = null;
        if (dossierEl && isVisible(dossierEl)) {
          const fields = {};
          for (const rf of Array.from(dossierEl.querySelectorAll('[data-oo-readonly-field]')).filter(isVisible).slice(0, 30)) {
            const kName = String(rf.getAttribute('data-oo-readonly-field') || '');
            const children = Array.from(rf.children);
            const kLbl = children[0] ? cleanText(children[0], 48) : kName;
            const vTxt = children[1] ? cleanText(children[1], 140) : cleanText(rf, 140);
            if (kLbl) fields[kLbl] = vTxt;
          }
          const mdSections = Array.from(dossierEl.querySelectorAll('[data-oo-master-detail-section]'))
            .filter(isVisible)
            .slice(0, 12)
            .map((sec) => {
              const addChildBtn = sec.querySelector('[data-oo-add-child-row], [data-oo-enable-add-child-row]');
              const childRows = Array.from(sec.querySelectorAll('[data-oo-open-child-row]'))
                .filter(isVisible)
                .slice(0, 20)
                .map((btn) => ({
                  pk: String(btn.getAttribute('data-oo-open-child-row') || ''),
                  summary: cleanText(btn.closest('tr') || btn.parentElement, 160),
                  open: getElemId(btn),
                }));
              const secHdr = cleanText(sec.firstElementChild || sec, 64) || String(sec.getAttribute('data-oo-master-detail-section') || '');
              return {
                label: secHdr,
                add: addChildBtn && isVisible(addChildBtn) ? getElemId(addChildBtn) : '',
                rows: childRows,
              };
            });
          const actBox = dossierEl.querySelector('[data-oo-objectview-actions="true"]');
          const detailActs = actBox
            ? Array.from(actBox.querySelectorAll('[data-oo-launch-governed-action]'))
                .filter(isVisible)
                .slice(0, 12)
                .map((b) => ({ id: getElemId(b), label: cleanText(b, 64) }))
            : [];
          for (const lk of Array.from(dossierEl.querySelectorAll('[data-oo-status-locked="true"]')).filter(isVisible).slice(0, 10)) {
            detailActs.push({
              id: '',
              label: cleanText(lk, 80),
              locked: '当前状态不可用',
            });
          }
          const backBtn = dossierEl.querySelector('[data-oo-back-to-parent]');
          detail = {
            fields,
            children: mdSections,
            actions: detailActs,
            back_parent: backBtn && isVisible(backBtn) ? getElemId(backBtn) : '',
          };
        }
        panel = {
          section: 'data',
          search_in: searchIn && isVisible(searchIn) && inputIdxMap.has(searchIn) ? inputIdxMap.get(searchIn) : null,
          new_btns: newBtns,
          rows,
          detail,
          embedded_form: embEl && isVisible(embEl) ? extractFormBox(embEl) : null,
        };
      }

      return {
        card_kind: 'm0-ledger',
        card_notice: extractNotice(lgEl),
        card_view: {
          kind: 'm0-ledger',
          ledger: toSelectCtrl(instSel),
          ledger_text: instSel && isVisible(instSel) ? '' : cleanText(instBadge, 64),
          actor: toSelectCtrl(actorSel),
          tabs,
          objects,
          panel,
        },
      };
    }

    return {
      card_kind: 'unknown',
      card_notice: extractNotice(rootEl),
      card_view: null,
    };
  };

  const structured = extractStructuredCardView(scopeEl);

  const visualNotes = [];
  const scrollableDirs = new Set();
  const scopeRect = scopeEl.getBoundingClientRect();
  for (const box of Array.from(scopeEl.querySelectorAll('div')).filter(isVisible)) {
    if (box.scrollWidth > box.clientWidth + 24) {
      if (box.scrollLeft + box.clientWidth < box.scrollWidth - 8) scrollableDirs.add('right');
      if (box.scrollLeft > 8) scrollableDirs.add('left');
    }
    if (box.scrollHeight > box.clientHeight + 40) {
      const ovY = window.getComputedStyle(box).overflowY;
      if (ovY === 'auto' || ovY === 'scroll') {
        if (box.scrollTop + box.clientHeight < box.scrollHeight - 8) scrollableDirs.add('down');
        if (box.scrollTop > 8) scrollableDirs.add('up');
      }
    }
  }
  for (const svg of Array.from(scopeEl.querySelectorAll('svg')).filter(isVisible)) {
    const r = svg.getBoundingClientRect();
    const parent = svg.parentElement;
    const pRect = parent ? parent.getBoundingClientRect() : scopeRect;
    const vb = svg.getAttribute('viewBox') || '';
    if (r.width > 120 && r.height > 80) {
      let clipped = false;
      if (parent && parent.scrollWidth > parent.clientWidth + 24) clipped = true;
      if (r.right > Math.min(pRect.right, scopeRect.right) + 24) clipped = true;
      try {
        const bbox = svg.getBBox();
        if (bbox && bbox.width > r.width * 1.15 && !vb) clipped = true;
        if (vb) {
          const vbp = vb.trim().split(/[\\s,]+/).map(Number);
          if (vbp.length === 4 && vbp[2] > 0 && bbox && (bbox.x + bbox.width) > (vbp[0] + vbp[2] + 20)) clipped = true;
        }
      } catch (_e) {}
      if (clipped) {
        visualNotes.push(`当前图表宽约 ${Math.round(r.width)}px，超出容器边缘被裁切`);
      }
    }
  }

  return {
    card_count: cardEls.length,
    active_card_index: idx,
    is_modal_open: isModalOpen,
    all_cards: allCards,
    visual_notes: visualNotes,
    scrollable_dirs: Array.from(scrollableDirs),
    screen_text: parts.join(' ').replace(/ *\\n+ */g, '\\n').replace(/[ \\t]{2,}/g, ' ').trim().slice(0, 2200),
    clickables,
    selects,
    inputs,
    card_kind: structured.card_kind,
    card_notice: structured.card_notice,
    card_view: structured.card_view,
  };
}"""


def _react_script_tags() -> str:
    react_umd = REPO_ROOT / "web" / "node_modules" / "react" / "umd" / "react.production.min.js"
    rdom_umd = REPO_ROOT / "web" / "node_modules" / "react-dom" / "umd" / "react-dom.production.min.js"
    if react_umd.exists() and rdom_umd.exists():
        return (
            f'<script src="{react_umd.as_uri()}"></script>\n'
            f'  <script src="{rdom_umd.as_uri()}"></script>'
        )
    return (
        '<script crossorigin src="https://cdn.jsdelivr.net/npm/react@18/umd/react.production.min.js"></script>\n'
        '  <script crossorigin src="https://cdn.jsdelivr.net/npm/react-dom@18/umd/react-dom.production.min.js"></script>'
    )


def _build_interactive_shell_html(client_js: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8"/>
  <title>OpenOntology Interactive Human Judge Browser</title>
  {_react_script_tags()}
</head>
<body style="margin:20px;background:#f1f5f9;font-family:-apple-system,BlinkMacSystemFont,'PingFang SC',sans-serif">
  <div id="root" style="max-width:1120px;margin:0 auto"></div>
  <script>
    const jsxRuntime = {{
      Fragment: React.Fragment,
      jsx: (type, props, key) => React.createElement(type, key !== undefined ? {{ ...props, key }} : props),
      jsxs: (type, props, key) => React.createElement(type, key !== undefined ? {{ ...props, key }} : props),
    }};
    let ChatNodeComp = null;
    window.__ModuleLoader__ = {{
      load(def) {{
        const mod = def.factory((name) => {{
          if (name === "react") return React;
          if (name === "react/jsx-runtime") return jsxRuntime;
          return {{}};
        }});
        window.__ooPlugin = mod.default || mod;
      }}
    }};
  </script>
  <script>{client_js}</script>
  <script>
    const fakeCtx = {{
      effect(fn) {{ fn(); }},
      uiConversation: {{ events: {{ register() {{}} }} }},
      slots: {{
        inject(slotName, fn) {{
          const res = fn();
          if (res && typeof res.next === "function") {{ for (const _ of res) {{}} }}
        }},
        register(spec, Comp) {{
          if (spec.key === "oo-counter-card") ChatNodeComp = Comp;
        }}
      }}
    }};
    window.__ooPlugin.apply(fakeCtx);

    let setCardsExternal = null;
    function LiveChatFeed() {{
      const [cards, setCards] = React.useState([]);
      setCardsExternal = setCards;
      return React.createElement(
        "div",
        {{ id: "chat-cards", style: {{ display: "flex", flexDirection: "column", gap: "16px" }} }},
        ...cards.map((c, idx) =>
          React.createElement(
            "div",
            {{ key: "live-card-" + idx, "data-card-seq": String(idx) }},
            React.createElement(ChatNodeComp, {{
              node: {{ data: {{ toolName: c.toolName, result: c.result }} }}
            }})
          )
        )
      );
    }}
    window.__appendOoCard = (cardObj) => {{
      if (setCardsExternal) {{
        setCardsExternal((prev) => [...prev, cardObj]);
      }}
    }};
    ReactDOM.createRoot(document.getElementById("root")).render(React.createElement(LiveChatFeed));
  </script>
</body>
</html>"""


class _MCPCardCaptureMiddleware(BaseHTTPMiddleware):
    """Capture full untruncated JSON-RPC tool results emitted by Builder MCP for live UI mounting."""

    def __init__(self, app: Any, sink: list[dict[str, Any]], base_url_box: dict[str, str]) -> None:
        super().__init__(app)
        self._sink = sink
        self._base_url_box = base_url_box

    async def dispatch(self, request: Any, call_next: Any) -> Response:
        if request.method != "POST" or request.url.path != "/mcp/builder":
            return await call_next(request)
        raw_req = await request.body()
        req_tool_name = ""
        try:
            rpc_in = json.loads(raw_req.decode("utf-8") or "{}")
            if rpc_in.get("method") == "tools/call":
                req_tool_name = str((rpc_in.get("params") or {}).get("name") or "")
        except Exception:
            req_tool_name = ""

        async def _receive() -> dict[str, Any]:
            return {"type": "http.request", "body": raw_req, "more_body": False}

        request._receive = _receive  # type: ignore[attr-defined]
        resp = await call_next(request)

        if any(req_tool_name.endswith(sfx) for sfx in CARD_TOOL_SUFFIXES):
            chunks: list[bytes] = []
            async for chunk in resp.body_iterator:
                chunks.append(chunk)
            full_body = b"".join(chunks)
            try:
                rpc_out = json.loads(full_body.decode("utf-8"))
                content = (rpc_out.get("result") or {}).get("content") or []
                if content and isinstance(content[0], dict) and isinstance(content[0].get("text"), str):
                    parsed = json.loads(content[0]["text"])
                    if isinstance(parsed, dict) and parsed.get("ok") is True:
                        if req_tool_name.endswith("builder_roleplay") and parsed.get("mode") != "open_form":
                            return Response(
                                content=full_body,
                                status_code=resp.status_code,
                                headers=dict(resp.headers),
                                media_type=resp.media_type,
                            )
                        if req_tool_name.endswith("builder_simtest_run") and (
                            (parsed.get("status") and parsed.get("status") != "completed")
                            or (
                                not parsed.get("verdict")
                                and not parsed.get("overall_verdict")
                                and not parsed.get("coverage")
                            )
                        ):
                            return Response(
                                content=full_body,
                                status_code=resp.status_code,
                                headers=dict(resp.headers),
                                media_type=resp.media_type,
                            )
                        burl = self._base_url_box.get("url") or ""
                        if burl:
                            parsed["base_url"] = burl
                            if isinstance(parsed.get("studio_snapshot"), dict):
                                parsed["studio_snapshot"]["base_url"] = burl
                        full_name = (
                            req_tool_name
                            if req_tool_name.startswith("mcp__openontology-builder__")
                            else f"mcp__openontology-builder__{req_tool_name}"
                        )
                        self._sink.append({"toolName": full_name, "result": parsed})
            except Exception:
                pass
            return Response(
                content=full_body,
                status_code=resp.status_code,
                headers=dict(resp.headers),
                media_type=resp.media_type,
            )
        return resp


def _write_patch(patch_path: Path, mcp_url: str) -> None:
    patch_path.write_text(
        "\n".join(
            [
                "- insert:",
                "    - id: mcp-openontology-builder",
                "      name: '@deepseek-ai/dsh-mcp-client'",
                "      config:",
                "        serverName: openontology-builder",
                "        transport: streamable-http",
                f"        url: {mcp_url}",
                "        toolCallTimeoutMs: 240000",
                "- id: skill-filesystem",
                "  name: '@deepseek-ai/dsh-skill-filesystem'",
                "  disabled: false",
                "  config:",
                "    customSkillDirs:",
                f"      - {REPO_ROOT / 'skills'}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )


def _send_builder_chat(
    patch_path: Path,
    prompt: str,
    *,
    session_id: str | None,
    timeout_s: int = 360,
) -> tuple[str | None, str]:
    env = {**os.environ, "DSH_PERMISSION_MODE": "danger-full-access"}
    cmd = ["dsh", "--profile", "headless", "--patch", str(patch_path), "--json"]
    if session_id:
        cmd.extend(["--session-id", session_id])
    cmd.append(prompt)
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(REPO_ROOT),
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
    except subprocess.TimeoutExpired:
        return session_id, f"（助手在 {timeout_s} 秒内未完成回复，已超时中断）"
    resolved_sid = session_id
    texts: list[str] = []
    for raw in proc.stdout.splitlines():
        s = raw.strip()
        if not s.startswith("{"):
            continue
        try:
            ev = json.loads(s)
        except Exception:
            continue
        et = str(ev.get("type") or "")
        if et == "session" and isinstance(ev.get("sessionId"), str) and ev["sessionId"]:
            resolved_sid = ev["sessionId"]
        elif et in ("text", "final") and str(ev.get("text") or "").strip():
            texts.append(str(ev["text"]).strip())
    reply = texts[-1] if texts else f"（助手未返回文本，退出码={proc.returncode}）"
    return resolved_sid, reply


def run_interactive_human_judge(
    *,
    max_steps: int = 18,
    judge_model: str | None = "deepseek-flash",
    out_dir: Path | None = None,
) -> dict[str, Any]:
    from playwright.sync_api import sync_playwright

    with tempfile.TemporaryDirectory(prefix="oo-human-judge-") as td:
        work = Path(td)
        ont_root = work / "ontologies"
        patch_path = work / "builder.patch.yml"
        captured_cards: list[dict[str, Any]] = []
        base_url_box: dict[str, str] = {}

        svc = build_console_service(mode="builder", ontologies_root=ont_root)
        ok_j, cfg_j, model_j, _ = _resolve_judge_llm_config(svc, requested_model=judge_model)
        if not (ok_j and cfg_j is not None and model_j):
            svc.close()
            svc.runtime.close()
            raise RuntimeError(f"No live LLM configured for autonomous Human Judge (requested={judge_model!r})")
        if getattr(cfg_j, "provider", "") == "agy":
            auth_ok, auth_msg = check_agy_cli_auth(getattr(cfg_j, "base_url", None) or None)
            if not auth_ok:
                svc.close()
                svc.runtime.close()
                raise RuntimeError(auth_msg)

        app = create_console_app(svc, enabled_surfaces=("builder", "app"))
        app.add_middleware(_MCPCardCaptureMiddleware, sink=captured_cards, base_url_box=base_url_box)

        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        base_url = f"http://127.0.0.1:{port}"
        base_url_box["url"] = base_url
        _write_patch(patch_path, f"{base_url}/mcp/builder")

        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
        threading.Thread(target=server.run, daemon=True).start()

        try:
            for _ in range(40):
                try:
                    urllib.request.urlopen(f"{base_url}/api/builder/studio/state", timeout=1)
                    break
                except Exception:
                    time.sleep(0.1)

            agy_conv_id: str | None = None
            agy_vision_dir = work / "agy_vision_box"
            agy_vision_dir.mkdir(parents=True, exist_ok=True)

            def _ask_judge(
                msgs: list[dict[str, str]],
                *,
                image_path: Path | None = None,
            ) -> dict[str, Any] | None:
                nonlocal agy_conv_id
                if getattr(cfg_j, "provider", "") == "agy":
                    parsed, new_cid, err = _call_agy_cli_json(
                        svc,
                        model_j,
                        msgs,
                        agy_bin=getattr(cfg_j, "base_url", None) or None,
                        conversation_id=agy_conv_id,
                        image_path=image_path,
                        work_dir=agy_vision_dir,
                        timeout_s=135.0,
                    )
                    if new_cid:
                        agy_conv_id = new_cid
                    if err and ("尚未登录" in err or "please sign in" in err.lower()):
                        raise RuntimeError(err)
                    return parsed

                # Attach live step screenshot as OpenAI-compatible multimodal image_url on the current step!
                req_msgs: list[dict[str, Any]] = [dict(m) for m in msgs]
                if image_path is not None and image_path.exists() and req_msgs and req_msgs[-1].get("role") == "user":
                    img_b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
                    req_msgs[-1] = {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": str(req_msgs[-1].get("content") or "")},
                            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{img_b64}"}},
                        ],
                    }

                # Direct official DeepSeek API (domestic China endpoint, zero proxy, full multimodal vision + thinking)
                base_url_j = str(getattr(cfg_j, "base_url", "") or "").rstrip("/")
                if getattr(cfg_j, "provider", "") == "deepseek" or "api.deepseek.com" in base_url_j.lower():
                    endpoint = f"{base_url_j}/chat/completions"
                    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                    payload = {
                        "model": model_j,
                        "messages": req_msgs,
                        "temperature": 0.1,
                        "max_tokens": 4096,
                    }
                    raw_body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                    for attempt in range(3):
                        if attempt > 0:
                            time.sleep(1.5 * attempt)
                        req = urllib.request.Request(
                            endpoint,
                            data=raw_body,
                            headers={
                                "Content-Type": "application/json",
                                "Authorization": f"Bearer {getattr(cfg_j, 'api_key', '')}",
                            },
                            method="POST",
                        )
                        try:
                            with opener.open(req, timeout=90.0) as resp:
                                data = json.loads(resp.read().decode("utf-8"))
                            choices = data.get("choices") or []
                            content = (
                                str(((choices[0] or {}).get("message") or {}).get("content") or "").strip()
                                if choices
                                else ""
                            )
                            parsed = _extract_json_dict(content)
                            if parsed is not None:
                                return parsed
                        except Exception:
                            continue
                    return None

                return _call_llm_json(
                    svc,
                    cfg_j,
                    model_j,
                    req_msgs,
                    max_tokens=4096,
                    timeout_s=75.0,
                )

            client_js = (REPO_ROOT / "dsh_plugin" / "lib" / "client.js").read_text(encoding="utf-8")
            html_path = work / "live_browser.html"
            html_path.write_text(_build_interactive_shell_html(client_js), encoding="utf-8")

            ss_dir = None
            if out_dir is not None:
                out_dir.mkdir(parents=True, exist_ok=True)
                ss_dir = out_dir

            session_id: str | None = None
            mounted_count = 0
            active_card_idx = -1
            last_turn_new_card_start = -1
            action_history: list[dict[str, Any]] = []
            messages: list[dict[str, str]] = [
                {"role": "system", "content": HUMAN_JUDGE_SYSTEM_PROMPT}
            ]
            final_verdict: dict[str, Any] | None = None

            page_errors: list[str] = []
            card_error_hits: list[str] = []
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page(viewport={"width": 1180, "height": 960})
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                page.goto(f"file://{html_path}", wait_until="load", timeout=25000)
                page.wait_for_function("() => typeof window.__appendOoCard === 'function'", timeout=15000)
                page.wait_for_timeout(400)

                def _sync_new_cards() -> int:
                    nonlocal mounted_count, active_card_idx, last_turn_new_card_start
                    start_idx = mounted_count
                    added = 0
                    while mounted_count < len(captured_cards):
                        card = captured_cards[mounted_count]
                        page.evaluate("(c) => window.__appendOoCard(c)", card)
                        mounted_count += 1
                        added += 1
                    if added > 0:
                        last_turn_new_card_start = start_idx
                        active_card_idx = mounted_count - 1
                        page.wait_for_timeout(700)
                    else:
                        last_turn_new_card_start = -1
                    return added

                def _read_screen() -> dict[str, Any]:
                    info = page.evaluate(_SCREEN_INSPECT_JS, [active_card_idx, last_turn_new_card_start])
                    err_texts = page.locator('[data-oo-card-error="true"]').all_inner_texts()
                    for et in err_texts:
                        clean = et.strip()[:200]
                        if clean and clean not in card_error_hits:
                            card_error_hits.append(clean)
                            info.setdefault("visual_notes", []).append(f"卡片发生渲染错误：{clean}")
                    if int(info.get("card_count") or 0) > 0 and not str(info.get("screen_text") or "").strip():
                        miss_msg = f"第 {info.get('active_card_index')} 张卡片内容为空或意外崩溃消失"
                        if miss_msg not in card_error_hits:
                            card_error_hits.append(miss_msg)
                        info.setdefault("visual_notes", []).append(miss_msg)
                    return info

                def _capture_step_image(step_no: int, screen_info: dict[str, Any]) -> Path | None:
                    if int(screen_info.get("card_count") or 0) <= 0:
                        return None
                    target_dir = ss_dir if ss_dir is not None else (work / "step_shots")
                    target_dir.mkdir(parents=True, exist_ok=True)
                    img_path = target_dir / f"step_{step_no:02d}_view.png"
                    try:
                        if screen_info.get("is_modal_open"):
                            page.screenshot(path=str(img_path), full_page=False)
                        else:
                            c_idx = int(screen_info.get("active_card_index") or 0)
                            loc = page.locator(f"#chat-cards > div:nth-child({c_idx + 1})")
                            loc.scroll_into_view_if_needed(timeout=3000)
                            page.wait_for_timeout(120)
                            loc.screenshot(path=str(img_path), timeout=6000)
                        return img_path
                    except Exception:
                        try:
                            page.screenshot(path=str(img_path), full_page=False)
                            return img_path
                        except Exception:
                            return None

                last_event_note = "你刚打开系统，对话流还是空白的。请开始你的第一步体验。"
                for step in range(1, max_steps + 1):
                    screen = _read_screen()
                    step_img = _capture_step_image(step, screen)
                    visual_block = (
                        "\n【视觉排版提示】：\n" + "\n".join(f"- {n}" for n in screen.get("visual_notes") or [])
                        if screen.get("visual_notes")
                        else ""
                    )
                    scroll_block = (
                        f"\n【当前可滚动查看方向】：{json.dumps(screen.get('scrollable_dirs') or [], ensure_ascii=False)}"
                        if screen.get("scrollable_dirs")
                        else ""
                    )
                    cards_overview = (
                        "\n【对话流中全部已弹出卡片清单（共 "
                        + str(screen["card_count"])
                        + " 张，当前聚焦第 "
                        + str(screen["active_card_index"])
                        + " 张"
                        + (" · 正在全屏放大视图中" if screen.get("is_modal_open") else "")
                        + "）】：\n"
                        + json.dumps(screen.get("all_cards") or [], ensure_ascii=False)
                        if screen.get("all_cards")
                        else ""
                    )
                    step_prompt = (
                        f"=== 第 {step}/{max_steps} 步 ===\n"
                        f"【刚刚发生的事】：\n{last_event_note}"
                        f"{cards_overview}"
                        f"{visual_block}"
                        f"{scroll_block}\n\n"
                        f"【当前聚焦画面文本】：\n{screen['screen_text']}\n\n"
                        f"【当前画面所有可点击元素（按钮 / 图表节点与连线 / 列表卡片与行）】：\n"
                        + json.dumps(screen.get("clickables") or [], ensure_ascii=False)
                        + "\n【当前画面上的下拉框】：\n"
                        + json.dumps(screen["selects"], ensure_ascii=False)
                        + "\n【当前画面上的输入框】：\n"
                        + json.dumps(screen["inputs"], ensure_ascii=False)
                        + (
                            "\n（注意：步数即将用完，请在本步给出 finish 最终评审。）"
                            if step == max_steps
                            else "\n请决定你的下一步动作，严格只输出一个 JSON 对象。"
                        )
                    )
                    messages.append({"role": "user", "content": step_prompt})
                    decision = _ask_judge(messages, image_path=step_img)
                    if not isinstance(decision, dict) or not decision.get("op"):
                        last_event_note = "（动作解析失败，请重新输出合法 JSON 动作或调用 finish。）"
                        continue

                    messages.append(
                        {"role": "assistant", "content": json.dumps(decision, ensure_ascii=False)}
                    )
                    op = str(decision.get("op") or "").strip().lower()
                    thought = str(decision.get("thought") or "")
                    print(f"[HumanJudge Step {step}] op={op} | {thought[:100]}", file=sys.stderr, flush=True)

                    if op == "finish":
                        final_verdict = {
                            **decision,
                            "judge_model": model_j,
                            "steps_taken": step,
                            "cards_seen_count": mounted_count,
                        }
                        break

                    if op == "chat":
                        msg = str(decision.get("message") or "").strip()
                        if not msg:
                            last_event_note = "消息为空，未发送。"
                            continue
                        prev_cards = len(captured_cards)
                        session_id, reply = _send_builder_chat(
                            patch_path, msg, session_id=session_id
                        )
                        new_cnt = _sync_new_cards()
                        action_history.append(
                            {
                                "step": step,
                                "op": "chat",
                                "thought": thought,
                                "message": msg,
                                "reply": reply,
                                "new_cards_emitted": len(captured_cards) - prev_cards,
                            }
                        )
                        if ss_dir is not None and new_cnt > 0:
                            page.screenshot(path=str(ss_dir / f"step_{step:02d}_chat_full.png"), full_page=True)
                        last_event_note = (
                            f"我发给助手：「{msg}」\n"
                            f"助手回复：\n{reply}\n"
                            f"（本轮助手共在屏幕上新弹出了 {new_cnt} 张卡片。）"
                        )

                    elif op == "focus_card":
                        req_idx = int(decision.get("card_index") or 0)
                        if 0 <= req_idx < mounted_count:
                            active_card_idx = req_idx
                            last_event_note = f"我把视线切换到第 {req_idx} 张卡片。"
                        else:
                            last_event_note = f"不存在第 {req_idx} 张卡片（当前共 {mounted_count} 张）。"
                        action_history.append(
                            {"step": step, "op": "focus_card", "thought": thought, "card_index": req_idx, "active_card_idx": active_card_idx}
                        )

                    elif op == "click":
                        tgt = str(decision.get("target") or "").strip()
                        # Resolve exact elem_id first, then fallback to label match across ALL tagged clickables
                        resolved = page.evaluate(
                            """(needle) => {
                              const tagged = Array.from(document.querySelectorAll('[data-oo-judge-id]'));
                              let el = tagged.find((x) => x.getAttribute('data-oo-judge-id') === needle);
                              if (!el) {
                                el = tagged.find((x) => ((x.innerText || x.textContent || '').replace(/\\s+/g, ' ').trim()) === needle);
                              }
                              if (!el) {
                                el = tagged.find((x) => ((x.innerText || x.textContent || '').replace(/\\s+/g, ' ').trim()).includes(needle));
                              }
                              if (!el) return null;
                              const eid = el.getAttribute('data-oo-judge-id');
                              const label = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 64);
                              const isSvg = el instanceof SVGElement;
                              return { eid, label, isSvg };
                            }""",
                            tgt,
                        )
                        clicked_ok = None
                        if isinstance(resolved, dict) and resolved.get("eid"):
                            eid = str(resolved["eid"])
                            label = str(resolved.get("label") or eid)
                            loc = page.locator(f'[data-oo-judge-id="{eid}"]').first
                            try:
                                loc.scroll_into_view_if_needed(timeout=2000)
                                loc.click(timeout=3000, force=bool(resolved.get("isSvg")))
                                clicked_ok = label
                            except Exception:
                                ok_js = page.evaluate(
                                    """(eid) => {
                                      const el = document.querySelector(`[data-oo-judge-id="${eid}"]`);
                                      if (!el) return false;
                                      if (typeof el.click === 'function') {
                                        el.click();
                                      } else {
                                        el.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, view: window }));
                                      }
                                      return true;
                                    }""",
                                    eid,
                                )
                                if ok_js:
                                    clicked_ok = label
                        page.wait_for_timeout(650)
                        action_history.append(
                            {
                                "step": step,
                                "op": "click",
                                "thought": thought,
                                "card_index": active_card_idx,
                                "target": tgt,
                                "matched": clicked_ok,
                                "is_svg": bool((resolved or {}).get("isSvg")) if isinstance(resolved, dict) else False,
                            }
                        )
                        last_event_note = (
                            f"我点击了「{clicked_ok}」。"
                            if clicked_ok
                            else f"我试图点击「{tgt}」，但当前画面上没有找到对应的可点击元素。"
                        )

                    elif op == "scroll":
                        direction = str(decision.get("direction") or "right").strip().lower()
                        scrolled = page.evaluate(
                            """([cardIdx, dir]) => {
                              const isVisible = (el) => {
                                if (!el || el.nodeType !== 1) return false;
                                const st = window.getComputedStyle(el);
                                const r = el.getBoundingClientRect();
                                return st.display !== 'none' && st.visibility !== 'hidden' && r.width > 0 && r.height > 0;
                              };
                              const overlays = Array.from(document.querySelectorAll('div')).filter((d) => {
                                if (!isVisible(d)) return false;
                                const st = window.getComputedStyle(d);
                                const r = d.getBoundingClientRect();
                                return st.position === 'fixed' && r.width >= 400 && r.height >= 300;
                              });
                              const root = document.getElementById('chat-cards');
                              const scope = overlays.length ? overlays[overlays.length - 1] : (root && (root.children[cardIdx] || root.lastElementChild));
                              if (!scope) return null;
                              const boxes = Array.from(scope.querySelectorAll('div')).filter(isVisible);
                              if (dir === 'right' || dir === 'left') {
                                const target = boxes.find((b) => b.scrollWidth > b.clientWidth + 24);
                                if (!target) return null;
                                const prev = target.scrollLeft;
                                target.scrollLeft = dir === 'right' ? prev + 380 : Math.max(0, prev - 380);
                                return { prev, now: target.scrollLeft, max: target.scrollWidth - target.clientWidth };
                              }
                              const target = boxes.find((b) => b.scrollHeight > b.clientHeight + 40 && ['auto', 'scroll'].includes(window.getComputedStyle(b).overflowY));
                              if (!target) return null;
                              const prev = target.scrollTop;
                              target.scrollTop = dir === 'down' ? prev + 320 : Math.max(0, prev - 320);
                              return { prev, now: target.scrollTop, max: target.scrollHeight - target.clientHeight };
                            }""",
                            [active_card_idx, direction],
                        )
                        page.wait_for_timeout(350)
                        action_history.append(
                            {"step": step, "op": "scroll", "thought": thought, "direction": direction, "result": scrolled}
                        )
                        last_event_note = (
                            f"我向 {direction} 方向滚动了画面（位置 {scrolled['prev']} → {scrolled['now']} / 最大 {scrolled['max']}）。"
                            if isinstance(scrolled, dict)
                            else f"我尝试向 {direction} 方向滚动，但当前画面没有可滚动的溢出区域。"
                        )

                    elif op == "select":
                        s_idx = int(decision.get("select_index") or 0)
                        opt_needle = str(decision.get("option") or "").strip()
                        chosen = page.evaluate(
                            """([cardIdx, sIdx, needle]) => {
                              const isVisible = (el) => {
                                if (!el || el.nodeType !== 1) return false;
                                const st = window.getComputedStyle(el);
                                const r = el.getBoundingClientRect();
                                return st.display !== 'none' && st.visibility !== 'hidden' && r.width > 0 && r.height > 0;
                              };
                              const overlays = Array.from(document.querySelectorAll('div')).filter((d) => {
                                if (!isVisible(d)) return false;
                                const st = window.getComputedStyle(d);
                                const r = d.getBoundingClientRect();
                                return st.position === 'fixed' && r.width >= 400 && r.height >= 300;
                              });
                              const root = document.getElementById('chat-cards');
                              const scope = overlays.length ? overlays[overlays.length - 1] : (root && (root.children[cardIdx] || root.lastElementChild));
                              if (!scope) return null;
                              const sels = Array.from(scope.querySelectorAll('select')).filter(isVisible);
                              const sel = sels[sIdx];
                              if (!sel) return null;
                              const opts = Array.from(sel.options);
                              const hit = opts.find((o) => o.text.trim() === needle) || opts.find((o) => o.text.trim().includes(needle));
                              if (!hit) return null;
                              if (hit.disabled) return { disabled: true, label: hit.text.trim() };
                              const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLSelectElement.prototype, 'value').set;
                              nativeSetter.call(sel, hit.value);
                              sel.dispatchEvent(new Event('change', { bubbles: true }));
                              return { disabled: false, label: hit.text.trim() };
                            }""",
                            [active_card_idx, s_idx, opt_needle],
                        )
                        page.wait_for_timeout(700)
                        is_dis = isinstance(chosen, dict) and bool(chosen.get("disabled"))
                        chosen_lbl = chosen.get("label") if isinstance(chosen, dict) else chosen
                        action_history.append(
                            {"step": step, "op": "select", "thought": thought, "card_index": active_card_idx, "select_index": s_idx, "option": opt_needle, "matched": chosen_lbl, "disabled": is_dis}
                        )
                        last_event_note = (
                            f"我试图选择「{chosen_lbl}」，但该选项在下拉框里已置灰禁用，无法选中。"
                            if is_dis
                            else (
                                f"我将第 {s_idx} 个下拉框切换为「{chosen_lbl}」。"
                                if chosen_lbl
                                else f"我试图将第 {s_idx} 个下拉框切为「{opt_needle}」，但没找到匹配选项。"
                            )
                        )

                    elif op in ("fill", "fill_form"):
                        raw_fields = (
                            decision.get("fields")
                            if op == "fill_form" and isinstance(decision.get("fields"), list)
                            else [{"input_index": decision.get("input_index", 0), "value": decision.get("value", "")}]
                        )
                        pairs = [
                            [int(f.get("input_index") or 0), str(f.get("value") or "")]
                            for f in raw_fields
                            if isinstance(f, dict)
                        ]
                        results = page.evaluate(
                            """([cardIdx, pairs]) => {
                              const isVisible = (el) => {
                                if (!el || el.nodeType !== 1) return false;
                                const st = window.getComputedStyle(el);
                                const r = el.getBoundingClientRect();
                                return st.display !== 'none' && st.visibility !== 'hidden' && r.width > 0 && r.height > 0;
                              };
                              const overlays = Array.from(document.querySelectorAll('div')).filter((d) => {
                                if (!isVisible(d)) return false;
                                const st = window.getComputedStyle(d);
                                const r = d.getBoundingClientRect();
                                return st.position === 'fixed' && r.width >= 400 && r.height >= 300;
                              });
                              const root = document.getElementById('chat-cards');
                              const scope = overlays.length ? overlays[overlays.length - 1] : (root && (root.children[cardIdx] || root.lastElementChild));
                              if (!scope) return [];
                              const inps = Array.from(scope.querySelectorAll('input, textarea')).filter(isVisible);
                              return pairs.map(([iIdx, val]) => {
                                const el = inps[iIdx];
                                if (!el) return { idx: iIdx, ok: false };
                                const proto = el.tagName === 'TEXTAREA' ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
                                const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
                                setter.call(el, val);
                                el.dispatchEvent(new Event('input', { bubbles: true }));
                                el.dispatchEvent(new Event('change', { bubbles: true }));
                                return { idx: iIdx, ok: true, value: val };
                              });
                            }""",
                            [active_card_idx, pairs],
                        )
                        page.wait_for_timeout(300)
                        action_history.append(
                            {"step": step, "op": op, "thought": thought, "card_index": active_card_idx, "results": results}
                        )
                        ok_parts = [f"输入框#{r['idx']}=「{r.get('value', '')}」" for r in results if r.get("ok")]
                        last_event_note = (
                            "我在表单中填写了：" + "、".join(ok_parts)
                            if ok_parts
                            else "未能找到可填写的输入框。"
                        )
                    else:
                        last_event_note = f"未知动作 {op!r}，请使用 chat/focus_card/click/scroll/select/fill_form/finish。"

                # Force final summary if loop ended without explicit finish
                if final_verdict is None:
                    final_screen = _read_screen()
                    final_img = _capture_step_image(max_steps + 1, final_screen)
                    messages.append(
                        {
                            "role": "user",
                            "content": "体验步数已到，请立刻输出 op=\"finish\" 的最终人类主观评审 JSON。",
                        }
                    )
                    fin = _ask_judge(messages, image_path=final_img)
                    final_verdict = (
                        {**(fin or {}), "judge_model": model_j, "steps_taken": max_steps, "cards_seen_count": mounted_count}
                        if isinstance(fin, dict)
                        else {"verdict": "WARN", "score": 0, "rationale_zh": "裁判未输出合法 JSON 终评。"}
                    )
                browser.close()

            report = {
                "ok": True,
                "judge_model": model_j,
                "steps_executed": len(action_history),
                "cards_rendered_in_browser": mounted_count,
                "hard_oracles": {
                    "zero_js_pageerrors": len(page_errors) == 0,
                    "zero_card_render_errors": len(card_error_hits) == 0,
                    "page_errors": page_errors,
                    "card_error_hits": card_error_hits,
                },
                "action_history": action_history,
                "human_judgment": final_verdict,
            }
            if out_dir is not None:
                (out_dir / "interactive_human_judge_report.json").write_text(
                    json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
            return report
        finally:
            server.should_exit = True
            svc.close()
            svc.runtime.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run autonomous human-like interactive Subjective Judge driving Builder chat & live UI cards"
    )
    parser.add_argument("--max-steps", type=int, default=18, help="Max interactive steps (default: 18)")
    parser.add_argument(
        "--judge-model",
        default="deepseek-flash",
        help="Judge model alias (default: deepseek-flash via direct official DeepSeek API without proxy; also gemini-4-neon-high / kimi)",
    )
    parser.add_argument("--out-dir", default=None, help="Optional directory for screenshots and JSON report")
    args = parser.parse_args()
    report = run_interactive_human_judge(
        max_steps=args.max_steps,
        judge_model=args.judge_model,
        out_dir=Path(args.out_dir).resolve() if args.out_dir else None,
    )
    print(json.dumps({"hard_oracles": report.get("hard_oracles"), "human_judgment": report["human_judgment"]}, ensure_ascii=False, indent=2))
    verdict = str((report.get("human_judgment") or {}).get("verdict") or "").upper()
    oracles = report.get("hard_oracles") or {}
    return (
        0
        if verdict == "PASS"
        and bool(oracles.get("zero_js_pageerrors"))
        and bool(oracles.get("zero_card_render_errors"))
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
