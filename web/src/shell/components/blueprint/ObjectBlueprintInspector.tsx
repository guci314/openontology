import React, { useEffect, useState } from 'react';
import {
  Cpu,
  Database,
  KeyRound,
  Layers,
  Lock,
  Plus,
  ShieldCheck,
  Sparkles,
  Zap,
} from 'lucide-react';
import type {
  BlueprintActionMeta,
  BlueprintEntityMeta,
  BlueprintFieldOwnership,
  DisplayDictionary,
} from '../../../api/client';
import { FsmDiagram } from './FsmDiagram';

interface AddFieldFormPayload {
  object_type: string;
  label_zh: string;
  field_name?: string;
  field_type: 'str' | 'int' | 'float' | 'bool';
  default?: string;
}

interface ObjectBlueprintInspectorProps {
  entity: BlueprintEntityMeta | null;
  actions: BlueprintActionMeta[];
  display?: DisplayDictionary;
  canLiveEdit?: boolean;
  onAddField?: (payload: AddFieldFormPayload) => Promise<void>;
  onSelectActionFilter: (entityTypeName: string) => void;
}

const OWNERSHIP_BADGE: Record<BlueprintFieldOwnership, { label: string; cls: string }> = {
  external_synced: {
    label: '外设同步',
    cls: 'bg-sky-50 text-sky-700 ring-1 ring-sky-200',
  },
  overlay_extension: {
    label: '扩展字段',
    cls: 'bg-violet-50 text-violet-700 ring-1 ring-violet-200',
  },
  ontology_owned: {
    label: '本体自有',
    cls: 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200',
  },
};

export const ObjectBlueprintInspector: React.FC<ObjectBlueprintInspectorProps> = ({
  entity,
  actions,
  display,
  canLiveEdit = false,
  onAddField,
  onSelectActionFilter,
}) => {
  const [addOpen, setAddOpen] = useState(false);
  const [labelZh, setLabelZh] = useState('');
  const [fieldName, setFieldName] = useState('');
  const [fieldType, setFieldType] = useState<'str' | 'int' | 'float' | 'bool'>('str');
  const [defaultVal, setDefaultVal] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  useEffect(() => {
    setAddOpen(false);
    setFormError(null);
  }, [entity?.name]);

  if (!entity) {
    return (
      <div className="flex h-full items-center justify-center rounded-xl border border-slate-200/80 bg-white p-8 text-xs text-slate-400">
        请在左侧模型拓扑图中选择一个节点以查看其契约细节
      </div>
    );
  }

  const submitAddField = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!onAddField || submitting) return;
    const cleanLabel = labelZh.trim();
    if (!cleanLabel) {
      setFormError('请输入字段中文名称');
      return;
    }
    setSubmitting(true);
    setFormError(null);
    try {
      await onAddField({
        object_type: entity.name,
        label_zh: cleanLabel,
        ...(fieldName.trim() ? { field_name: fieldName.trim() } : {}),
        field_type: fieldType,
        ...(defaultVal !== '' ? { default: defaultVal } : {}),
      });
      setLabelZh('');
      setFieldName('');
      setFieldType('str');
      setDefaultVal('');
      setAddOpen(false);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : '新增字段失败');
    } finally {
      setSubmitting(false);
    }
  };

  const actionByName = new Map(actions.map((a) => [a.name, a]));

  return (
    <div
      data-testid="blueprint-object-inspector"
      className="flex flex-col rounded-xl border border-slate-200/80 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.04)]"
    >
      {/* Header */}
      <div className="border-b border-slate-100 px-5 py-4">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-base font-bold text-slate-900">{entity.display_label}</h3>
              <code className="rounded-md bg-slate-100 px-2 py-0.5 font-mono text-xs font-semibold text-slate-700">
                {entity.name}
              </code>
              {entity.extends && (
                <span
                  data-testid="blueprint-extends-badge"
                  className="inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[11px] font-medium text-indigo-800"
                >
                  继承自 {display?.objects?.[entity.extends] || entity.extends}
                </span>
              )}
            </div>
            {entity.description && (
              <p className="mt-1 text-xs text-slate-500">{entity.description}</p>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
            <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2.5 py-0.5 font-mono font-medium text-slate-700">
              <KeyRound className="h-3 w-3 text-slate-500" />
              {entity.primary_key}
            </span>
            <span
              className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 font-medium ${
                entity.in_role_scope
                  ? 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200'
                  : 'bg-slate-100 text-slate-500'
              }`}
            >
              <Lock className="h-3 w-3" />
              当前视角可见 {entity.visible_count} 条（零实例暴露）
            </span>
          </div>
        </div>

        {entity.attached_devices.length > 0 && (
          <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
            {entity.attached_devices.map((dev) => (
              <span
                key={`${dev.device_id}:${dev.binding}`}
                className="inline-flex items-center gap-1 rounded-lg border border-sky-200 bg-sky-50/70 px-2 py-0.5 text-[11px] font-medium text-sky-800"
              >
                <Cpu className="h-3 w-3" />
                <span>{dev.name}</span>
                <span className="text-[10px] text-sky-600">
                  ({dev.binding === 'owned' ? '主控' : '共享'})
                </span>
              </span>
            ))}
          </div>
        )}
      </div>

      {/* Inspector Body */}
      <div className="max-h-[452px] space-y-5 overflow-y-auto px-5 py-4">
        {/* FSM Section */}
        <div>
          <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-slate-800">
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
            <span>状态机契约与合法跃迁路径</span>
          </div>
          <FsmDiagram
            statusField={
              Object.keys(entity.transitions || {}).length > 0 ? entity.status_field : null
            }
            initialStatuses={entity.initial_statuses}
            transitions={entity.transitions}
            terminalStatuses={entity.terminal_statuses}
            display={display}
          />
        </div>

        {/* Field Ownership Contract Table */}
        <div>
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-800">
              <Layers className="h-3.5 w-3.5 text-slate-600" />
              <span>字段契约清单 ({entity.fields.length})</span>
            </div>
            <div className="flex items-center gap-2 text-[10px] text-slate-500">
              <span className="inline-flex items-center gap-0.5">
                <Database className="h-2.5 w-2.5 text-sky-600" /> 外设同步
              </span>
              <span className="inline-flex items-center gap-0.5">
                <Sparkles className="h-2.5 w-2.5 text-violet-600" /> 扩展字段
              </span>
              {canLiveEdit && onAddField && (
                <button
                  type="button"
                  data-testid="inspector-add-field-btn"
                  onClick={() => {
                    setFormError(null);
                    setAddOpen((v) => !v);
                  }}
                  className="inline-flex items-center gap-1 rounded-lg border border-violet-300 bg-violet-50 px-2 py-0.5 text-[11px] font-semibold text-violet-800 transition hover:bg-violet-100"
                >
                  <Plus className="h-3 w-3" />
                  <span>{addOpen ? '收起表单' : '添加字段'}</span>
                </button>
              )}
            </div>
          </div>

          {addOpen && canLiveEdit && (
            <form
              onSubmit={submitAddField}
              data-testid="inspector-add-field-form"
              className="mb-3 space-y-2.5 rounded-xl border border-violet-200 bg-violet-50/50 p-3 text-xs"
            >
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <input
                  type="text"
                  data-testid="inspector-field-label-input"
                  value={labelZh}
                  onChange={(e) => setLabelZh(e.target.value)}
                  placeholder="中文名称（例如：供应商）"
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-violet-400 focus:outline-none"
                />
                <input
                  type="text"
                  data-testid="inspector-field-name-input"
                  value={fieldName}
                  onChange={(e) => setFieldName(e.target.value)}
                  placeholder="英文标识（选填，留空自动生成）"
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-800 focus:border-violet-400 focus:outline-none"
                />
                <select
                  aria-label="字段数据类型"
                  data-testid="inspector-field-type-select"
                  value={fieldType}
                  onChange={(e) =>
                    setFieldType(e.target.value as 'str' | 'int' | 'float' | 'bool')
                  }
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-violet-400 focus:outline-none"
                >
                  <option value="str">文本 (str)</option>
                  <option value="int">整数 (int)</option>
                  <option value="float">小数 (float)</option>
                  <option value="bool">布尔开关 (bool)</option>
                </select>
                <input
                  type="text"
                  data-testid="inspector-field-default-input"
                  value={defaultVal}
                  onChange={(e) => setDefaultVal(e.target.value)}
                  placeholder="兼容默认值（选填）"
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-violet-400 focus:outline-none"
                />
              </div>
              {formError && (
                <div
                  data-testid="inspector-add-field-error"
                  className="rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-[11px] text-rose-700"
                >
                  {formError}
                </div>
              )}
              <div className="flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setAddOpen(false)}
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] text-slate-600 hover:bg-slate-50"
                >
                  取消
                </button>
                <button
                  type="submit"
                  data-testid="inspector-field-submit-btn"
                  disabled={submitting}
                  className="rounded-lg bg-violet-700 px-3 py-1 text-[11px] font-semibold text-white shadow-sm hover:bg-violet-800 disabled:opacity-50"
                >
                  {submitting ? '生效中...' : '确认添加并生效'}
                </button>
              </div>
            </form>
          )}

          <div className="overflow-hidden rounded-xl border border-slate-200">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-100 bg-slate-50 text-[11px] font-medium text-slate-500">
                <tr>
                  <th className="px-3 py-2">字段标识</th>
                  <th className="px-2.5 py-2">声明类型</th>
                  <th className="px-2.5 py-2 text-right">主权归属</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {entity.fields.map((fld) => {
                  const ownMeta = OWNERSHIP_BADGE[fld.ownership] || OWNERSHIP_BADGE.ontology_owned;
                  return (
                    <tr key={fld.name} className="hover:bg-slate-50/70">
                      <td className="px-3 py-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="font-medium text-slate-800">{fld.display_label}</span>
                          {fld.is_primary_key && (
                            <span className="rounded bg-slate-800 px-1 py-0.2 font-mono text-[9px] font-semibold text-white">
                              PK
                            </span>
                          )}
                          {fld.is_status_field && (
                            <span className="rounded bg-emerald-100 px-1 py-0.2 text-[9px] font-semibold text-emerald-800">
                              状态
                            </span>
                          )}
                          {fld.required && (
                            <span className="text-[10px] text-rose-500" title="必填">
                              *
                            </span>
                          )}
                        </div>
                        <div className="font-mono text-[10px] text-slate-400">{fld.name}</div>
                      </td>
                      <td className="px-2.5 py-2 font-mono text-[11px] text-slate-600">
                        <span className="block max-w-[145px] truncate" title={fld.type}>
                          {fld.type}
                        </span>
                      </td>
                      <td className="whitespace-nowrap px-2.5 py-2 text-right">
                        <span
                          className={`inline-block rounded-full px-2 py-0.5 text-[10px] font-medium ${ownMeta.cls}`}
                        >
                          {ownMeta.label}
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>

        {/* Touched Actions */}
        <div>
          <div className="mb-2 flex items-center justify-between">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-800">
              <Zap className="h-3.5 w-3.5 text-blue-700" />
              <span>触及该实体的治理动作 ({entity.touched_by_actions.length})</span>
            </div>
            {entity.touched_by_actions.length > 0 && (
              <button
                type="button"
                onClick={() => onSelectActionFilter(entity.name)}
                className="text-[11px] font-semibold text-blue-700 hover:underline"
              >
                在下方契约筛选
              </button>
            )}
          </div>
          {entity.touched_by_actions.length === 0 ? (
            <div className="rounded-lg border border-dashed border-slate-200 px-3 py-2.5 text-[11px] text-slate-400">
              暂无直接绑定写动作（主要作为结构关联目标存在）
            </div>
          ) : (
            <div className="flex flex-wrap gap-1.5">
              {entity.touched_by_actions.map((actName) => {
                const act = actionByName.get(actName);
                const isRule = act?.implementation_kind === 'rule';
                return (
                  <button
                    key={actName}
                    type="button"
                    onClick={() => onSelectActionFilter(entity.name)}
                    className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-medium transition ${
                      isRule
                        ? 'border-sky-200 bg-sky-50 text-sky-800 hover:bg-sky-100'
                        : 'border-violet-200 bg-violet-50 text-violet-800 hover:bg-violet-100'
                    }`}
                  >
                    <span>{act?.display_label || actName}</span>
                    <span className="font-mono text-[9px] opacity-75">
                      {isRule ? 'Rule' : 'EditFn'}
                    </span>
                  </button>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
