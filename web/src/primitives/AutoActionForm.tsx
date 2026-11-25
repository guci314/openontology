import React, { useEffect, useMemo, useState } from 'react';
import { AlertCircle, CheckCircle2, Eye, Play, Send } from 'lucide-react';
import type {
  ActionSubmitResponse,
  ConsoleMeta,
  ObjectDeltaSummary,
  RecordInstance,
  SandboxDiffResponse,
  SchemaCatalog,
  SchemaEntityMeta,
} from '../api/client';
import { consoleApi } from '../api/client';
import {
  displayActionName,
  displayEnumValue,
  displayFieldName,
  translateError,
} from '../shell/i18nErrorMap';
import { ObjectRefCombobox } from '../shell/components/ObjectRefCombobox';
import { AutoDiffCard } from './AutoDiffCard';

export interface AutoActionFormProps {
  meta: ConsoleMeta;
  schema: SchemaCatalog;
  actionName?: string;
  allowActionSwitch?: boolean;
  prefillParams?: Record<string, unknown>;
  mode?: 'live' | 'sandbox';
  sandboxId?: string | null;
  onSandboxCreated?: (sid: string) => void;
  onExecuted?: (result: ActionSubmitResponse | Record<string, unknown>) => void;
  onInspectObject?: (entityType: string, recordId: string) => void;
}

export const AutoActionForm: React.FC<AutoActionFormProps> = ({
  meta,
  schema,
  actionName,
  allowActionSwitch = false,
  prefillParams,
  mode = 'live',
  sandboxId = null,
  onSandboxCreated,
  onExecuted,
  onInspectObject,
}) => {
  const [selectedAction, setSelectedAction] = useState<string>(
    actionName || schema.actions[0]?.name || ''
  );
  const [formValues, setFormValues] = useState<Record<string, string>>({});
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [objectsByType, setObjectsByType] = useState<Record<string, RecordInstance[]>>({});
  const [loadingTargets, setLoadingTargets] = useState(false);

  const [busy, setBusy] = useState(false);
  const [previewReady, setPreviewReady] = useState(false);
  const [previewChanges, setPreviewChanges] = useState<ObjectDeltaSummary[] | null>(null);
  const [previewSandboxDiff, setPreviewSandboxDiff] = useState<SandboxDiffResponse | null>(null);
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null);
  const [localSandboxId, setLocalSandboxId] = useState<string | null>(sandboxId);

  useEffect(() => {
    setLocalSandboxId(sandboxId);
  }, [sandboxId]);

  useEffect(() => {
    if (actionName && schema.actions.some((a) => a.name === actionName)) {
      setSelectedAction(actionName);
    } else if (!schema.actions.some((a) => a.name === selectedAction) && schema.actions.length) {
      setSelectedAction(schema.actions[0].name);
    }
  }, [actionName, schema.actions, selectedAction]);

  useEffect(() => {
    const next: Record<string, string> = {};
    if (prefillParams) {
      for (const [k, v] of Object.entries(prefillParams)) {
        if (v !== undefined && v !== null) next[k] = String(v);
      }
    }
    setFormValues(next);
    setFieldErrors({});
    setPreviewReady(false);
    setPreviewChanges(null);
    setPreviewSandboxDiff(null);
    setFeedback(null);
  }, [selectedAction, prefillParams]);

  const activeAction = useMemo(
    () => schema.actions.find((a) => a.name === selectedAction),
    [schema.actions, selectedAction]
  );

  const entityByName = useMemo(
    () => new Map<string, SchemaEntityMeta>(schema.object_types.map((et) => [et.name, et])),
    [schema.object_types]
  );

  const paramTargetTypes = useMemo(() => {
    const resolved: Record<string, string> = {};
    const props = activeAction?.params?.properties || {};
    const touched = new Set(activeAction?.touched_object_types || []);
    const toSnake = (s: string) => s.replace(/([a-z0-9])([A-Z])/g, '$1_$2').toLowerCase();

    for (const [pname, pschema] of Object.entries(props)) {
      if (Array.isArray(pschema.enum) && pschema.enum.length > 0) continue;
      if (pschema.type === 'integer' || pschema.type === 'number' || pschema.type === 'boolean') {
        continue;
      }
      const lowerP = pname.toLowerCase();
      const pkHits = schema.object_types.filter((ot) => ot.primary_key.toLowerCase() === lowerP);
      if (pkHits.length > 0) {
        const hit = pkHits.find((ot) => touched.has(ot.name)) || (pkHits.length === 1 ? pkHits[0] : null);
        if (hit) {
          resolved[pname] = hit.name;
          continue;
        }
      }
      const relHits = schema.object_properties.filter(
        (prop) =>
          (touched.size === 0 || touched.has(prop.domain)) &&
          prop.field &&
          (prop.field.toLowerCase() === lowerP || `${prop.field.toLowerCase()}_id` === lowerP)
      );
      if (relHits.length === 1) {
        resolved[pname] = relHits[0].range;
        continue;
      }
      const nameHits = schema.object_types.filter(
        (ot) => `${ot.name.toLowerCase()}_id` === lowerP || `${toSnake(ot.name)}_id` === lowerP
      );
      if (nameHits.length > 0) {
        const hit = nameHits.find((ot) => touched.has(ot.name)) || nameHits[0];
        resolved[pname] = hit.name;
      }
    }
    return resolved;
  }, [activeAction, schema]);

  useEffect(() => {
    setObjectsByType({});
  }, [meta.actor.actor_id]);

  useEffect(() => {
    const needed = Array.from(new Set(Object.values(paramTargetTypes))).filter(
      (et) => objectsByType[et] === undefined
    );
    if (!needed.length) return;
    let active = true;
    setLoadingTargets(true);
    Promise.all(
      needed.map(
        (et): Promise<[string, RecordInstance[]]> =>
          consoleApi
            .listObjects(et)
            .then((r): [string, RecordInstance[]] => [et, r.items || []])
            .catch((): [string, RecordInstance[]] => [et, []])
      )
    )
      .then((pairs) => {
        if (!active) return;
        setObjectsByType((prev) => {
          const next = { ...prev };
          for (const [et, list] of pairs) next[et] = list;
          return next;
        });
      })
      .finally(() => {
        if (active) setLoadingTargets(false);
      });
    return () => {
      active = false;
    };
  }, [paramTargetTypes, objectsByType]);

  const buildValidatedParams = (): Record<string, unknown> | null => {
    if (!activeAction) return null;
    const props = activeAction.params?.properties || {};
    const reqSet = new Set(activeAction.params?.required || []);
    const built: Record<string, unknown> = {};
    const nextErrs: Record<string, string> = {};

    for (const [pname, pschema] of Object.entries(props)) {
      const label = displayFieldName('', pname, meta.display) || pschema.title || pname;
      const raw = (formValues[pname] ?? '').trim();
      const hasDefault = pschema.default !== undefined && pschema.default !== null;
      if (!raw) {
        if (reqSet.has(pname) && !hasDefault) {
          nextErrs[pname] = `请填写「${label}」`;
        }
        continue;
      }
      if (pschema.type === 'integer') {
        const n = Number(raw);
        if (!Number.isInteger(n)) {
          nextErrs[pname] = `「${label}」须为整数`;
          continue;
        }
        built[pname] = n;
      } else if (pschema.type === 'number') {
        const n = Number(raw);
        if (Number.isNaN(n)) {
          nextErrs[pname] = `「${label}」须为有效数字`;
          continue;
        }
        built[pname] = n;
      } else if (pschema.type === 'boolean') {
        built[pname] = raw === 'true';
      } else {
        built[pname] = raw;
      }
    }

    if (Object.keys(nextErrs).length > 0) {
      setFieldErrors(nextErrs);
      setFeedback({ ok: false, text: Object.values(nextErrs).join('；') });
      return null;
    }
    setFieldErrors({});
    return built;
  };

  const ensureSandboxSession = async (): Promise<string> => {
    if (localSandboxId) return localSandboxId;
    const created = await consoleApi.createSandbox();
    setLocalSandboxId(created.sandbox_id);
    onSandboxCreated?.(created.sandbox_id);
    return created.sandbox_id;
  };

  const handlePreview = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedAction) return;
    const params = buildValidatedParams();
    if (!params) return;

    setBusy(true);
    setFeedback(null);
    try {
      if (mode === 'sandbox') {
        const sid = await ensureSandboxSession();
        const res = await consoleApi.submitSandbox(sid, { action: selectedAction, params });
        const diff = await consoleApi.diffSandbox(sid);
        setPreviewSandboxDiff(diff);
        setPreviewChanges(null);
        const ok = Boolean(res.ok);
        setPreviewReady(ok);
        setFeedback({
          ok,
          text: ok
            ? `推演预演通过「${displayActionName(selectedAction, meta.display)}」，请核对下方变动明细后确认应用。`
            : translateError(
                res.error_code as string,
                res.error as string,
                res.hint_zh as string,
                meta.display
              ),
        });
      } else {
        const sim = await consoleApi.simulateAction(selectedAction, params);
        setPreviewChanges(sim.changes || []);
        setPreviewSandboxDiff(null);
        const ok = Boolean(sim.ok && sim.valid);
        setPreviewReady(ok);
        setFeedback({
          ok,
          text: ok
            ? `影响预演通过「${displayActionName(selectedAction, meta.display)}」，确认无误后可点击正式提交。`
            : translateError(sim.error_code, sim.error, sim.hint_zh, meta.display),
        });
      }
    } catch (err) {
      setPreviewReady(false);
      setFeedback({
        ok: false,
        text: err instanceof Error ? err.message : '影响预演未通过校验',
      });
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmSubmit = async () => {
    if (!selectedAction || !previewReady) return;
    const params = buildValidatedParams();
    if (!params) return;

    setBusy(true);
    try {
      if (mode === 'sandbox') {
        const sid = await ensureSandboxSession();
        const promoted = await consoleApi.promoteSandbox(sid);
        setPreviewReady(false);
        setFeedback({
          ok: true,
          text: '沙盘推演方案已正式应用生效，业务账本已同步更新。',
        });
        onExecuted?.(promoted);
      } else {
        const res = await consoleApi.submitAction(selectedAction, params);
        const ok = Boolean(res.ok);
        if (res.changes) setPreviewChanges(res.changes);
        setPreviewReady(false);
        setFeedback({
          ok,
          text: ok
            ? res.committed
              ? `「${displayActionName(selectedAction, meta.display)}」已正式提交生效。`
              : `「${displayActionName(selectedAction, meta.display)}」已提交进入协同待办审核。`
            : translateError(res.error_code, res.error, res.hint_zh, meta.display),
        });
        if (ok) onExecuted?.(res);
      }
    } catch (err) {
      setFeedback({
        ok: false,
        text: err instanceof Error ? err.message : '正式提交失败，系统数据保持零改动',
      });
    } finally {
      setBusy(false);
    }
  };

  const paramProps = activeAction?.params?.properties || {};
  const requiredSet = new Set(activeAction?.params?.required || []);

  return (
    <div
      data-testid="auto-action-form"
      className="space-y-4 rounded-xl border border-slate-200/80 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]"
    >
      <div className="flex items-center justify-between border-b border-slate-100 pb-3">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">
            {mode === 'sandbox' ? '业务操作推演与预演表单' : '受控业务办理与写前预演'}
          </h3>
          <p className="text-xs text-slate-500">
            {mode === 'sandbox'
              ? '先在隔离空间推演影响明细，再按需一键生效'
              : '先预演受影响记录变动，确认无误后再正式落库'}
          </p>
        </div>
        {!allowActionSwitch && activeAction && (
          <span className="rounded-lg bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700">
            {displayActionName(activeAction.name, meta.display)}
          </span>
        )}
      </div>

      <form onSubmit={handlePreview} className="space-y-3">
        {allowActionSwitch && (
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">选择业务操作</label>
            <select
              data-testid="auto-action-select"
              value={selectedAction}
              onChange={(e) => setSelectedAction(e.target.value)}
              className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-900 focus:border-blue-500 focus:bg-white focus:outline-none"
            >
              {schema.actions.map((act) => (
                <option key={act.name} value={act.name}>
                  {displayActionName(act.name, meta.display)}
                </option>
              ))}
            </select>
          </div>
        )}

        {Object.entries(paramProps).map(([pname, pschema]) => {
          const isReq = requiredSet.has(pname);
          const label = displayFieldName('', pname, meta.display) || pschema.title || pname;
          const enumVals = Array.isArray(pschema.enum) ? pschema.enum : [];
          const targetTypeName = paramTargetTypes[pname];
          const targetMeta = targetTypeName ? entityByName.get(targetTypeName) : undefined;
          const lowerP = pname.toLowerCase();
          const inputType =
            pschema.type === 'integer' || pschema.type === 'number'
              ? 'number'
              : lowerP.includes('date')
              ? 'date'
              : 'text';

          return (
            <div key={pname}>
              <label className="mb-1 flex items-center justify-between text-xs font-medium text-slate-700">
                <span>
                  {label}
                  {isReq && <span className="ml-0.5 text-rose-500">*</span>}
                </span>
              </label>

              {enumVals.length > 0 ? (
                <select
                  data-testid={`auto-param-${pname}`}
                  value={formValues[pname] ?? ''}
                  onChange={(e) => {
                    setFormValues((prev) => ({ ...prev, [pname]: e.target.value }));
                    setPreviewReady(false);
                  }}
                  className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-900 focus:border-blue-500 focus:bg-white focus:outline-none"
                >
                  <option value="">请选择{label}...</option>
                  {enumVals.map((v) => (
                    <option key={String(v)} value={String(v)}>
                      {displayEnumValue(String(v), meta.display)}
                    </option>
                  ))}
                </select>
              ) : pschema.type === 'boolean' ? (
                <select
                  data-testid={`auto-param-${pname}`}
                  value={formValues[pname] ?? ''}
                  onChange={(e) => {
                    setFormValues((prev) => ({ ...prev, [pname]: e.target.value }));
                    setPreviewReady(false);
                  }}
                  className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-900 focus:border-blue-500 focus:bg-white focus:outline-none"
                >
                  <option value="">默认</option>
                  <option value="true">是</option>
                  <option value="false">否</option>
                </select>
              ) : targetMeta ? (
                <ObjectRefCombobox
                  paramName={pname}
                  testId={`auto-param-${pname}`}
                  value={formValues[pname] ?? ''}
                  onChange={(nextVal) => {
                    setFormValues((prev) => ({ ...prev, [pname]: nextVal }));
                    setPreviewReady(false);
                  }}
                  targetEntity={targetMeta}
                  options={objectsByType[targetMeta.name] || []}
                  loading={loadingTargets && objectsByType[targetMeta.name] === undefined}
                  meta={meta}
                  hasError={Boolean(fieldErrors[pname])}
                />
              ) : (
                <input
                  type={inputType}
                  step="any"
                  data-testid={`auto-param-${pname}`}
                  value={formValues[pname] ?? ''}
                  onChange={(e) => {
                    setFormValues((prev) => ({ ...prev, [pname]: e.target.value }));
                    setPreviewReady(false);
                  }}
                  placeholder={
                    pschema.default !== undefined &&
                    pschema.default !== null &&
                    String(pschema.default) !== ''
                      ? `默认：${String(pschema.default)}`
                      : `请输入${label}...`
                  }
                  className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-900 focus:border-blue-500 focus:bg-white focus:outline-none"
                />
              )}

              {fieldErrors[pname] && (
                <p className="mt-1 text-[11px] text-rose-600">{fieldErrors[pname]}</p>
              )}
            </div>
          );
        })}

        <div className="flex flex-wrap items-center gap-2 pt-1">
          <button
            type="submit"
            data-testid="auto-action-simulate-btn"
            disabled={busy || !selectedAction}
            className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-800 transition hover:bg-slate-50 disabled:opacity-50"
          >
            {mode === 'sandbox' ? <Play className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
            <span>{mode === 'sandbox' ? '推演并预览变更' : '预演影响明细'}</span>
          </button>

          <button
            type="button"
            data-testid="auto-action-submit-btn"
            disabled={busy || !previewReady}
            onClick={handleConfirmSubmit}
            className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-[#0F172A] px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <Send className="h-3.5 w-3.5" />
            <span>{mode === 'sandbox' ? '应用至正式系统' : '确认正式提交'}</span>
          </button>
        </div>
      </form>

      {feedback && (
        <div
          data-testid="auto-action-feedback"
          className={`flex items-start gap-2 rounded-lg border px-3 py-2.5 text-xs ${
            feedback.ok
              ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
              : 'border-rose-200 bg-rose-50 text-rose-800'
          }`}
        >
          {feedback.ok ? (
            <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          ) : (
            <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          )}
          <span>{feedback.text}</span>
        </div>
      )}

      {(previewChanges !== null || previewSandboxDiff !== null) && (
        <AutoDiffCard
          meta={meta}
          changes={previewChanges}
          sandboxDiff={previewSandboxDiff}
          title={mode === 'sandbox' ? '隔离沙盘变动预览' : '预演影响明细'}
          compact
          onInspectObject={onInspectObject}
        />
      )}
    </div>
  );
};
