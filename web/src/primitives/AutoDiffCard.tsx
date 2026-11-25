import React, { useMemo } from 'react';
import { ArrowRight, EyeOff, FileDiff, PlusCircle, Trash2 } from 'lucide-react';
import type {
  ConsoleMeta,
  FieldDelta,
  ObjectDeltaSummary,
  SandboxDiffResponse,
} from '../api/client';
import {
  displayEntityName,
  displayFieldName,
  displayYuanFieldLabel,
  formatSmartFieldValue,
} from '../shell/i18nErrorMap';

interface RawChangeItem {
  kind?: string;
  object_type?: string;
  object_id?: string;
  object_title?: string;
  before?: Record<string, unknown> | null;
  after?: Record<string, unknown> | null;
  field_deltas?: FieldDelta[];
}

export interface AutoDiffCardProps {
  meta: ConsoleMeta;
  changes?: ObjectDeltaSummary[] | null;
  sandboxDiff?: SandboxDiffResponse | null;
  rawDiff?: { object_changes?: Array<Record<string, unknown>> } | null;
  title?: string;
  emptyText?: string;
  compact?: boolean;
  onInspectObject?: (entityType: string, recordId: string) => void;
}

interface NormalizedRecordDiff {
  kind: 'create' | 'modify' | 'delete';
  entityType: string;
  recordId: string;
  recordTitle?: string;
  deltas: Array<{ field: string; beforeVal: unknown; afterVal: unknown }>;
}

function buildFieldDeltas(
  before: Record<string, unknown> | null | undefined,
  after: Record<string, unknown> | null | undefined,
  explicit?: FieldDelta[]
): Array<{ field: string; beforeVal: unknown; afterVal: unknown }> {
  if (explicit && explicit.length > 0) {
    return explicit.map((d) => ({
      field: d.field,
      beforeVal: d.before !== undefined ? d.before : d.primary,
      afterVal: d.after !== undefined ? d.after : d.sandbox,
    }));
  }
  const b = before || {};
  const a = after || {};
  const keys = Array.from(new Set([...Object.keys(b), ...Object.keys(a)])).sort();
  return keys
    .filter((k) => JSON.stringify(b[k]) !== JSON.stringify(a[k]))
    .map((k) => ({ field: k, beforeVal: b[k], afterVal: a[k] }));
}

export const AutoDiffCard: React.FC<AutoDiffCardProps> = ({
  meta,
  changes,
  sandboxDiff,
  rawDiff,
  title = '受影响业务记录变更明细',
  emptyText = '本次操作未产生业务记录字段变更。',
  compact = false,
  onInspectObject,
}) => {
  const items = useMemo<NormalizedRecordDiff[]>(() => {
    const normalized: NormalizedRecordDiff[] = [];

    if (changes && changes.length > 0) {
      for (const ch of changes) {
        const hasBefore = Boolean(ch.before && Object.keys(ch.before).length > 0);
        const hasAfter = Boolean(ch.after && Object.keys(ch.after).length > 0);
        const kind: NormalizedRecordDiff['kind'] =
          ch.kind === 'create' || (!hasBefore && hasAfter)
            ? 'create'
            : ch.kind === 'delete' || (hasBefore && !hasAfter)
            ? 'delete'
            : 'modify';
        normalized.push({
          kind,
          entityType: ch.object_type,
          recordId: ch.object_id,
          recordTitle: ch.object_title,
          deltas: buildFieldDeltas(ch.before, ch.after, ch.field_deltas),
        });
      }
      return normalized;
    }

    if (sandboxDiff) {
      for (const u of sandboxDiff.updated || []) {
        normalized.push({
          kind: 'modify',
          entityType: u.object_type,
          recordId: u.object_id,
          recordTitle: u.object_title,
          deltas: buildFieldDeltas(u.before, u.after, u.field_deltas),
        });
      }
      for (const c of sandboxDiff.created || []) {
        normalized.push({
          kind: 'create',
          entityType: c.object_type,
          recordId: c.object_id,
          recordTitle: c.object_title,
          deltas: buildFieldDeltas(null, c.after),
        });
      }
      for (const d of sandboxDiff.deleted || []) {
        normalized.push({
          kind: 'delete',
          entityType: d.object_type,
          recordId: d.object_id,
          recordTitle: d.object_title,
          deltas: buildFieldDeltas(d.before, null),
        });
      }
      return normalized;
    }

    if (rawDiff?.object_changes && rawDiff.object_changes.length > 0) {
      for (const raw of rawDiff.object_changes) {
        const ch = raw as unknown as RawChangeItem;
        const et = String(ch.object_type || '');
        const rid = String(ch.object_id || '');
        if (!et || !rid) continue;
        const hasBefore = Boolean(ch.before && Object.keys(ch.before).length > 0);
        const hasAfter = Boolean(ch.after && Object.keys(ch.after).length > 0);
        const kind: NormalizedRecordDiff['kind'] = !hasBefore && hasAfter ? 'create' : !hasAfter && hasBefore ? 'delete' : 'modify';
        normalized.push({
          kind,
          entityType: et,
          recordId: rid,
          recordTitle: ch.object_title,
          deltas: buildFieldDeltas(ch.before, ch.after, ch.field_deltas),
        });
      }
    }
    return normalized;
  }, [changes, sandboxDiff, rawDiff]);

  return (
    <div
      data-testid="auto-diff-card"
      className="rounded-xl border border-slate-200/80 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.04)]"
    >
      <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
        <div className="flex items-center gap-2">
          <FileDiff className="h-4 w-4 text-blue-700" />
          <h3 className="text-xs font-semibold text-slate-900">{title}</h3>
        </div>
        <span className="rounded-full bg-slate-100 px-2 py-0.5 font-mono text-[11px] font-medium tabular-nums text-slate-600">
          {items.length} 条记录
        </span>
      </div>

      {items.length === 0 ? (
        <div className="px-4 py-6 text-center text-xs text-slate-400">{emptyText}</div>
      ) : (
        <div className={compact ? 'space-y-2 p-3' : 'space-y-3 p-4'}>
          {items.map((item) => {
            const catLabel = displayEntityName(item.entityType, meta.display);
            const badgeMeta =
              item.kind === 'create'
                ? {
                    text: '新增记录',
                    cls: 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200',
                    Icon: PlusCircle,
                  }
                : item.kind === 'delete'
                ? {
                    text: '移除记录',
                    cls: 'bg-rose-50 text-rose-700 ring-1 ring-rose-200',
                    Icon: Trash2,
                  }
                : {
                    text: `字段更新 (${item.deltas.length})`,
                    cls: 'bg-blue-50 text-blue-700 ring-1 ring-blue-200',
                    Icon: FileDiff,
                  };
            const BadgeIcon = badgeMeta.Icon;

            return (
              <div
                key={`${item.kind}:${item.entityType}:${item.recordId}`}
                data-testid={`diff-record-${item.recordId}`}
                className="rounded-xl border border-slate-200/80 bg-slate-50/50 p-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-2 text-xs">
                    <span className="rounded bg-white px-2 py-0.5 font-medium text-slate-700 ring-1 ring-slate-200">
                      {catLabel}
                    </span>
                    {onInspectObject ? (
                      <button
                        type="button"
                        onClick={() => onInspectObject(item.entityType, item.recordId)}
                        className="font-mono font-semibold text-blue-700 underline decoration-blue-200 underline-offset-2 hover:text-blue-900"
                      >
                        {item.recordId}
                      </button>
                    ) : (
                      <span className="font-mono font-semibold text-slate-900">{item.recordId}</span>
                    )}
                    {item.recordTitle && item.recordTitle !== item.recordId && (
                      <span className="truncate text-slate-500">{item.recordTitle}</span>
                    )}
                  </div>
                  <span
                    className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold ${badgeMeta.cls}`}
                  >
                    <BadgeIcon className="h-3 w-3" />
                    {badgeMeta.text}
                  </span>
                </div>

                {item.deltas.length > 0 && (
                  <div className="mt-2.5 divide-y divide-slate-200/60 overflow-hidden rounded-lg border border-slate-200 bg-white">
                    {item.deltas.map((delta) => {
                      const rawLabel = displayFieldName(item.entityType, delta.field, meta.display);
                      const fieldLabel = displayYuanFieldLabel(rawLabel, delta.field);
                      const isMasked =
                        delta.beforeVal === '***' || delta.afterVal === '***';
                      const beforeStr =
                        delta.beforeVal === '***'
                          ? '***'
                          : formatSmartFieldValue(delta.field, delta.beforeVal, meta, {
                              decimals: delta.field.endsWith('_cents') ? 2 : 0,
                            });
                      const afterStr =
                        delta.afterVal === '***'
                          ? '***'
                          : formatSmartFieldValue(delta.field, delta.afterVal, meta, {
                              decimals: delta.field.endsWith('_cents') ? 2 : 0,
                            });

                      return (
                        <div
                          key={delta.field}
                          className="grid grid-cols-12 items-center gap-2 px-3 py-1.5 text-xs"
                        >
                          <span className="col-span-4 flex items-center gap-1.5 font-medium text-slate-600">
                            <span className="truncate">{fieldLabel}</span>
                            {isMasked && (
                              <span className="inline-flex shrink-0 items-center gap-0.5 rounded bg-amber-50 px-1 py-0.5 text-[10px] text-amber-700 ring-1 ring-amber-200">
                                <EyeOff className="h-2.5 w-2.5" />
                                脱敏
                              </span>
                            )}
                          </span>
                          <span className="col-span-4 truncate font-mono tabular-nums text-slate-400">
                            {beforeStr}
                          </span>
                          <span className="col-span-4 flex items-center justify-end gap-1 truncate font-mono font-semibold tabular-nums text-blue-700">
                            <ArrowRight className="h-3 w-3 shrink-0 text-slate-400" />
                            <span className="truncate">{afterStr}</span>
                          </span>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
