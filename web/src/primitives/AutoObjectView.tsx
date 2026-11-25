import React, { useEffect, useState } from 'react';
import { ArrowLeft, ArrowRight, EyeOff, GitBranch, Layers, Shield, X } from 'lucide-react';
import type {
  ConsoleMeta,
  LineageNode,
  LineageResponse,
  RecordInstance,
  SchemaCatalog,
  SchemaEntityMeta,
} from '../api/client';
import { consoleApi } from '../api/client';
import {
  displayEntityName,
  displayEnumValue,
  displayFieldName,
  displayYuanFieldLabel,
  formatScopeTag,
  formatSmartFieldValue,
  getStatusBadgeMeta,
} from '../shell/i18nErrorMap';

export interface AutoObjectViewProps {
  meta: ConsoleMeta;
  schema: SchemaCatalog;
  entityType: string;
  recordId: string;
  initialRecord?: RecordInstance | null;
  variant?: 'card' | 'drawer';
  canGoBack?: boolean;
  onBack?: () => void;
  onClose?: () => void;
  onSelectObject?: (entityType: string, recordId: string) => void;
}

const BADGE_CLS: Record<string, string> = {
  emerald: 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200',
  amber: 'bg-amber-50 text-amber-800 ring-1 ring-amber-200',
  rose: 'bg-rose-50 text-rose-700 ring-1 ring-rose-200',
  sky: 'bg-sky-50 text-sky-700 ring-1 ring-sky-200',
  slate: 'bg-slate-100 text-slate-700 ring-1 ring-slate-200',
};

function renderFieldValue(val: unknown, fieldName: string, meta: ConsoleMeta): string {
  if (val === '***') return '***';
  if (val === null || val === undefined || val === '') return '—';
  if (typeof val === 'boolean') return val ? '是' : '否';
  if (fieldName === 'status' || fieldName === 'stage' || fieldName === 'payment_state') {
    return getStatusBadgeMeta(val, meta.display).label;
  }
  if (typeof val === 'number') {
    return formatSmartFieldValue(fieldName, val, meta, {
      decimals: fieldName.endsWith('_cents') ? 2 : 0,
    });
  }
  if (Array.isArray(val)) {
    return val.map((v) => displayEnumValue(String(v), meta.display)).join(', ');
  }
  if (typeof val === 'string') return displayEnumValue(val, meta.display);
  return String(val);
}

const RelatedRecordChip: React.FC<{
  node: LineageNode;
  meta: ConsoleMeta;
  onSelect?: (et: string, rid: string) => void;
}> = ({ node, meta, onSelect }) => {
  const statusVal = node.properties['status'] ?? node.properties['stage'];
  const badge = statusVal ? getStatusBadgeMeta(statusVal, meta.display) : null;
  return (
    <button
      type="button"
      onClick={() => onSelect?.(node.object_type, node.object_id)}
      className="flex w-full items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-left text-xs transition hover:border-blue-300 hover:bg-blue-50/40"
    >
      <div className="min-w-0">
        <div className="text-[11px] font-medium text-slate-500">
          {displayEntityName(node.object_type, meta.display)}
        </div>
        <div className="mt-0.5 truncate font-mono font-semibold text-slate-900">
          {node.object_id}
        </div>
      </div>
      {badge && (
        <span
          className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium ${
            BADGE_CLS[badge.tone] || BADGE_CLS.slate
          }`}
        >
          {badge.label}
        </span>
      )}
    </button>
  );
};

export const AutoObjectView: React.FC<AutoObjectViewProps> = ({
  meta,
  schema,
  entityType,
  recordId,
  initialRecord = null,
  variant = 'card',
  canGoBack = false,
  onBack,
  onClose,
  onSelectObject,
}) => {
  const [relationData, setRelationData] = useState<LineageResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!entityType || !recordId) return;
    let active = true;
    setLoading(true);
    setErrorMsg(null);
    consoleApi
      .getObjectLineage(entityType, recordId)
      .then((res) => {
        if (active) setRelationData(res);
      })
      .catch((err) => {
        if (active) {
          setRelationData(null);
          setErrorMsg(err instanceof Error ? err.message : '当前权限下无法读取该单据详情');
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [entityType, recordId, meta.actor.actor_id]);

  useEffect(() => {
    if (variant !== 'drawer' || !onClose) return;
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [variant, onClose]);

  const entityDef: SchemaEntityMeta | undefined = schema.object_types.find(
    (item) => item.name === entityType
  );
  const record = relationData?.root || initialRecord || null;
  const props = record?.properties || {};
  const statusVal = props['status'] ?? props['stage'];
  const statusBadge = statusVal ? getStatusBadgeMeta(statusVal, meta.display) : null;

  const fieldsList = entityDef
    ? entityDef.fields
    : Object.keys(props).map((fname) => ({
        name: fname,
        display_label: displayFieldName(entityType, fname, meta.display),
        type: 'str',
        property_kind: 'datatype' as const,
        masked: props[fname] === '***',
        owned: false,
      }));

  const upstream = relationData?.hops?.upstream || [];
  const downstream = relationData?.hops?.downstream || [];

  const innerContent = (
    <div data-testid="auto-object-view" className="flex h-full flex-col bg-white">
      <div className="flex items-start justify-between border-b border-slate-200 px-5 py-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            {canGoBack && onBack && (
              <button
                type="button"
                onClick={onBack}
                data-testid="auto-object-back-btn"
                className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-0.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <ArrowLeft className="h-3 w-3" />
                返回上一单据
              </button>
            )}
            <span className="rounded-md bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">
              {displayEntityName(entityType, meta.display)}
            </span>
            {statusBadge && (
              <span
                className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
                  BADGE_CLS[statusBadge.tone] || BADGE_CLS.slate
                }`}
              >
                {statusBadge.label}
              </span>
            )}
          </div>
          <h3 className="mt-1.5 font-mono text-base font-bold text-slate-900">{recordId}</h3>
          {record?.title && record.title !== recordId && (
            <p className="truncate text-xs text-slate-500">{record.title}</p>
          )}
        </div>
        {variant === 'drawer' && onClose && (
          <button
            type="button"
            onClick={onClose}
            data-testid="close-auto-object-drawer"
            className="rounded-lg border border-slate-200 p-2 text-slate-500 transition hover:bg-slate-50 hover:text-slate-800"
          >
            <X className="h-4 w-4" />
          </button>
        )}
      </div>

      <div className="flex-1 space-y-4 overflow-y-auto p-5">
        {errorMsg ? (
          <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-xs text-rose-700">
            {errorMsg}
          </div>
        ) : (
          <>
            <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
              <div className="mb-2.5 flex items-center justify-between">
                <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-800">
                  <GitBranch className="h-3.5 w-3.5 text-blue-700" />
                  上下游关联单据时间线
                </span>
                {loading && <span className="text-[11px] text-slate-400">加载关联中...</span>}
              </div>
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                <div className="space-y-1.5">
                  <div className="text-[11px] font-medium text-slate-500">
                    前置依据单据 ({upstream.length})
                  </div>
                  {upstream.length === 0 ? (
                    <div className="rounded-lg border border-dashed border-slate-200 px-3 py-2 text-center text-[11px] text-slate-400">
                      无前置单据
                    </div>
                  ) : (
                    upstream.slice(0, 6).map((node) => (
                      <RelatedRecordChip
                        key={`up:${node.object_type}:${node.object_id}`}
                        node={node}
                        meta={meta}
                        onSelect={onSelectObject}
                      />
                    ))
                  )}
                </div>
                <div className="space-y-1.5">
                  <div className="flex items-center gap-1 text-[11px] font-medium text-slate-500">
                    <ArrowRight className="h-3 w-3 text-slate-400" />
                    后续关联单据 ({downstream.length})
                  </div>
                  {downstream.length === 0 ? (
                    <div className="rounded-lg border border-dashed border-slate-200 px-3 py-2 text-center text-[11px] text-slate-400">
                      无后续单据
                    </div>
                  ) : (
                    downstream.slice(0, 6).map((node) => (
                      <RelatedRecordChip
                        key={`down:${node.object_type}:${node.object_id}`}
                        node={node}
                        meta={meta}
                        onSelect={onSelectObject}
                      />
                    ))
                  )}
                </div>
              </div>
            </div>

            <div>
              <div className="mb-2 flex items-center justify-between">
                <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-800">
                  <Layers className="h-3.5 w-3.5 text-slate-500" />
                  单据明细属性
                </span>
                {record && record.security_tags.length > 0 && (
                  <span className="inline-flex items-center gap-1 text-[11px] text-slate-500">
                    <Shield className="h-3 w-3 text-emerald-600" />
                    数据范围：{record.security_tags.map((t) => formatScopeTag(t, meta.display)).join('、')}
                  </span>
                )}
              </div>

              <div className="overflow-hidden rounded-xl border border-slate-200">
                <dl className="divide-y divide-slate-100">
                  {fieldsList.map((fld) => {
                    const val = props[fld.name];
                    const rawLabel =
                      'display_label' in fld && fld.display_label
                        ? String(fld.display_label)
                        : displayFieldName(entityType, fld.name, meta.display);
                    const label = displayYuanFieldLabel(rawLabel, fld.name);
                    const isMasked = Boolean(fld.masked || val === '***');
                    const isRel =
                      fld.property_kind === 'object' &&
                      'range' in fld &&
                      fld.range &&
                      val &&
                      val !== '***';

                    return (
                      <div
                        key={fld.name}
                        className="grid grid-cols-12 items-center gap-2 bg-white px-4 py-2 text-xs"
                      >
                        <dt className="col-span-5 flex items-center gap-1.5 font-medium text-slate-600">
                          <span className="truncate">{label}</span>
                          {isMasked && (
                            <span
                              data-testid={`masked-badge-${fld.name}`}
                              className="inline-flex shrink-0 items-center gap-0.5 rounded bg-amber-50 px-1.5 py-0.5 text-[10px] font-medium text-amber-800 ring-1 ring-amber-200"
                            >
                              <EyeOff className="h-2.5 w-2.5" />
                              脱敏保护
                            </span>
                          )}
                        </dt>
                        <dd className="col-span-7 text-right font-mono tabular-nums text-slate-900">
                          {isRel && onSelectObject ? (
                            <button
                              type="button"
                              onClick={() => onSelectObject(String(fld.range), String(val))}
                              className="font-semibold text-blue-700 underline decoration-blue-200 underline-offset-2 hover:text-blue-900"
                            >
                              {String(val)}
                            </button>
                          ) : (
                            renderFieldValue(val, fld.name, meta)
                          )}
                        </dd>
                      </div>
                    );
                  })}
                </dl>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );

  if (variant === 'drawer') {
    return (
      <div className="fixed inset-0 z-40 flex justify-end bg-slate-900/30 backdrop-blur-[1px]">
        <div className="h-full w-full max-w-2xl shadow-2xl">{innerContent}</div>
      </div>
    );
  }

  return (
    <div className="overflow-hidden rounded-xl border border-slate-200/80 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      {innerContent}
    </div>
  );
};
