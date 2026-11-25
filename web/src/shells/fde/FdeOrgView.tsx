import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  AlertTriangle,
  Bot,
  Building2,
  CheckCircle2,
  FolderTree,
  MessageSquare,
  Plus,
  RefreshCw,
  ShieldAlert,
  User,
  UserCheck,
  UserX,
  Users,
} from 'lucide-react';
import type {
  ConsoleMeta,
  FdeOrgMember,
  FdeOrgResponse,
  FdeOrgUnit,
  SchemaCatalog,
} from '../../api/client';
import { consoleApi } from '../../api/client';
import { formatLocalTime, formatScopeTag } from '../../shell/i18nErrorMap';

interface TreeNode {
  unit: FdeOrgUnit;
  depth: number;
}

function buildOrgTreeOrder(units: FdeOrgUnit[]): TreeNode[] {
  const byParent = new Map<string | null, FdeOrgUnit[]>();
  const ids = new Set(units.map((u) => u.unit_id));
  for (const u of units) {
    const pid = u.parent_id && ids.has(u.parent_id) ? u.parent_id : null;
    const list = byParent.get(pid) || [];
    list.push(u);
    byParent.set(pid, list);
  }
  const ordered: TreeNode[] = [];
  const visit = (pid: string | null, depth: number) => {
    for (const u of byParent.get(pid) || []) {
      ordered.push({ unit: u, depth });
      visit(u.unit_id, depth + 1);
    }
  };
  visit(null, 0);
  return ordered;
}

export interface FdeOrgViewProps {
  meta: ConsoleMeta;
  schema: SchemaCatalog;
  refreshTick: number;
  onChanged: () => void;
}

export const FdeOrgView: React.FC<FdeOrgViewProps> = ({
  meta,
  schema,
  refreshTick,
  onChanged,
}) => {
  const navigate = useNavigate();
  const [orgData, setOrgData] = useState<FdeOrgResponse | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);
  const [showAddForm, setShowAddForm] = useState(false);

  const [newUserId, setNewUserId] = useState('');
  const [newDisplayName, setNewDisplayName] = useState('');
  const [newRole, setNewRole] = useState(
    schema.roles.find((r) => r.name !== 'system')?.name || 'admin'
  );
  const [newUnitId, setNewUnitId] = useState('');

  const loadOrg = useCallback(async () => {
    if (!meta.capabilities.is_admin_ops) return;
    try {
      const res = await consoleApi.getFdeOrg();
      setOrgData(res);
      setErrMsg(null);
      if (res.units.length > 0 && !newUnitId) {
        setNewUnitId(res.units[0].unit_id);
      }
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : '加载组织通讯录失败');
    }
  }, [meta.capabilities.is_admin_ops, newUnitId]);

  useEffect(() => {
    loadOrg();
  }, [loadOrg, meta.actor.actor_id, refreshTick]);

  const treeNodes = useMemo(
    () => buildOrgTreeOrder(orgData?.units || []),
    [orgData?.units]
  );

  if (!meta.capabilities.is_admin_ops) {
    return (
      <div
        data-testid="fde-org-page"
        className="rounded-xl border border-amber-200 bg-amber-50 p-6 text-sm text-amber-900"
      >
        当前角色「{meta.actor.title}」不具备 FDE 运维权限，请切换为管理员/财务总监账号。
      </div>
    );
  }

  const handleToggleMember = async (member: FdeOrgMember) => {
    setBusyId(member.user_id);
    setErrMsg(null);
    try {
      const res = await consoleApi.syncFdeOrgDelta(
        member.active
          ? { deactivate_member_ids: [member.user_id], source: 'fde_org_console' }
          : {
              upsert_members: [
                {
                  user_id: member.user_id,
                  display_name: member.display_name,
                  role: member.role,
                  unit_id: member.unit_id,
                  title: member.title,
                  extra_clearance_tags: member.clearance_tags.filter((t) => !t.startsWith('org:')),
                  active: true,
                },
              ],
              source: 'fde_org_console',
            }
      );
      setOrgData(res);
      onChanged();
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : '组织增量同步失败');
    } finally {
      setBusyId(null);
    }
  };

  const handleAddMember = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newUserId.trim() || !newDisplayName.trim() || !newUnitId) {
      setErrMsg('请填写成员 ID、显示姓名并选择所属组织单元。');
      return;
    }
    setBusyId('add-member');
    setErrMsg(null);
    try {
      const res = await consoleApi.syncFdeOrgDelta({
        upsert_members: [
          {
            user_id: newUserId.trim(),
            display_name: newDisplayName.trim(),
            role: newRole,
            unit_id: newUnitId,
            title: newDisplayName.trim(),
            active: true,
          },
        ],
        source: 'fde_quick_add',
      });
      setOrgData(res);
      setNewUserId('');
      setNewDisplayName('');
      setShowAddForm(false);
      onChanged();
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : '新增成员同步失败');
    } finally {
      setBusyId(null);
    }
  };

  const members = orgData?.members || [];
  const roleRoster = orgData?.role_roster || [];
  const activeCount = members.filter((m) => m.active).length;
  const inactiveCount = members.length - activeCount;
  const sod = orgData?.sod_diagnostics;

  return (
    <div className="space-y-5" data-testid="fde-org-page">
      {/* Top Status Strip */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200/80 bg-white px-5 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-sky-50 text-sky-700 ring-1 ring-sky-200">
            <Building2 className="h-5 w-5" />
          </div>
          <div>
            <h2 className="text-base font-bold text-slate-900">
              1 · 人类与组织架构装配台（OrgDirectory 热同步）
            </h2>
            <p className="text-xs text-slate-500">
              管理组织树层级、岗位映射与 RLS 数据域范围；任何增删/离职操作原子校验并即时失效凭据
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span
            data-testid="fde-org-version"
            className="rounded-lg bg-slate-100 px-2.5 py-1 font-mono font-semibold text-slate-800"
          >
            snapshot_version v{orgData?.snapshot_version ?? 0}
          </span>
          <span className="rounded-lg bg-blue-50 px-2.5 py-1 font-medium text-blue-700">
            组织单元 {orgData?.units.length ?? 0}
          </span>
          <span className="rounded-lg bg-emerald-50 px-2.5 py-1 font-medium text-emerald-700">
            在岗 {activeCount} · 离职/停用 {inactiveCount}
          </span>
          <span
            data-testid="fde-org-sod-badge"
            className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 font-semibold ${
              sod?.healthy
                ? 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200'
                : 'bg-amber-50 text-amber-800 ring-1 ring-amber-200'
            }`}
          >
            {sod?.healthy ? (
              <CheckCircle2 className="h-3.5 w-3.5" />
            ) : (
              <AlertTriangle className="h-3.5 w-3.5" />
            )}
            <span>{sod?.healthy ? 'SoD 体检正常' : '发现 SoD 风险项'}</span>
          </span>
        </div>
      </div>

      {errMsg && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-800">
          {errMsg}
        </div>
      )}

      {/* Role -> Humans + Agents Assignment Matrix */}
      {roleRoster.length > 0 && (
        <div
          data-testid="fde-org-role-roster"
          className="rounded-xl border border-indigo-200/80 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]"
        >
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
              <Users className="h-4 w-4 text-indigo-600" />
              <span>岗位上岗编组总览（Role → 人类成员 + 岗位 Agent）</span>
            </div>
            <span className="text-[11px] text-slate-500">
              同岗位人类成员与数字员工协同共享该岗位权限，点击「对话调试 →」即可直接测试对应 Agent
            </span>
          </div>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
            {roleRoster.map((rr) => {
              const isExternal = rr.kind === 'external';
              const isWindow = Boolean(rr.accepts_external);
              const noPersonnel = !isExternal && rr.humans.length === 0 && rr.agents.length === 0;
              return (
                <div
                  key={rr.role}
                  data-testid={`fde-roster-role-${rr.role}`}
                  className={`flex flex-col justify-between gap-2.5 rounded-xl border p-3.5 text-xs ${
                    isExternal
                      ? 'border-amber-200/90 bg-amber-50/25'
                      : noPersonnel
                        ? 'border-amber-200 bg-amber-50/40'
                        : 'border-slate-200/90 bg-slate-50/50'
                  }`}
                >
                  <div>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-bold text-slate-900">{rr.role_label}</span>
                        <span className="font-mono text-[10px] text-slate-400">
                          {rr.role}
                        </span>
                        {isExternal && (
                          <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-900 ring-1 ring-amber-200">
                            外部角色
                          </span>
                        )}
                        {isWindow && (
                          <span className="rounded-full bg-teal-100 px-2 py-0.5 text-[10px] font-semibold text-teal-900 ring-1 ring-teal-200">
                            对外窗口
                          </span>
                        )}
                      </div>
                      <span className="rounded-full bg-white px-2 py-0.5 font-mono text-[10px] font-semibold text-slate-600 ring-1 ring-slate-200">
                        {isExternal ? '边界协作方' : `${rr.humans.length} 人 · ${rr.agents.length} Agent`}
                      </span>
                    </div>
                    {rr.description && (
                      <p className="mt-1 line-clamp-2 text-[11px] text-slate-500">
                        {rr.description}
                      </p>
                    )}
                  </div>

                  <div className="space-y-1.5">
                    {rr.humans.map((hm) => (
                      <div
                        key={hm.user_id}
                        className="flex items-center justify-between gap-2 rounded-lg border border-slate-200/80 bg-white px-2.5 py-1.5"
                      >
                        <div className="flex min-w-0 items-center gap-1.5">
                          <User className="h-3.5 w-3.5 shrink-0 text-sky-600" />
                          <span className="truncate font-semibold text-slate-800">
                            {hm.display_name}
                          </span>
                          <span className="font-mono text-[10px] text-slate-400">
                            ({hm.user_id})
                          </span>
                        </div>
                        <span
                          className={`shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-medium ${
                            hm.active
                              ? 'bg-emerald-50 text-emerald-700'
                              : 'bg-rose-100 text-rose-700'
                          }`}
                        >
                          {hm.active ? '在岗' : '停用'}
                        </span>
                      </div>
                    ))}

                    {rr.agents.map((ag) => (
                      <div
                        key={ag.actor_id}
                        data-testid={`fde-roster-agent-${ag.actor_id}`}
                        className="flex flex-wrap items-center justify-between gap-1.5 rounded-lg border border-indigo-200/80 bg-indigo-50/40 px-2.5 py-1.5"
                      >
                        <div className="flex min-w-0 flex-1 items-center gap-1.5">
                          <Bot className="h-3.5 w-3.5 shrink-0 text-indigo-600" />
                          <span className="truncate font-semibold text-indigo-950">
                            {ag.display_name}
                          </span>
                          <span className="truncate font-mono text-[10px] text-indigo-600">
                            ({ag.actor_id})
                          </span>
                        </div>
                        <div className="flex shrink-0 items-center gap-1">
                          <span
                            className={`rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${
                              ag.status === 'ONLINE'
                                ? 'bg-emerald-100 text-emerald-800'
                                : ag.status === 'HALTED'
                                  ? 'bg-rose-100 text-rose-800'
                                  : 'bg-slate-200 text-slate-700'
                            }`}
                          >
                            {ag.status === 'ONLINE'
                              ? '在线'
                              : ag.status === 'HALTED'
                                ? '熔断'
                                : '暂停'}
                          </span>
                          <button
                            type="button"
                            data-testid={`fde-roster-chat-btn-${ag.actor_id}`}
                            onClick={() =>
                              navigate(`/fde/agents?chat=${encodeURIComponent(ag.actor_id)}`)
                            }
                            className="inline-flex items-center gap-1 rounded-md bg-indigo-600 px-2 py-0.5 text-[10px] font-semibold text-white transition hover:bg-indigo-700"
                          >
                            <MessageSquare className="h-2.5 w-2.5" />
                            <span>对话调试 →</span>
                          </button>
                        </div>
                      </div>
                    ))}

                    {isExternal ? (
                      <div className="rounded-lg border border-dashed border-amber-300 bg-amber-50/50 px-2.5 py-1.5 text-[11px] text-amber-900">
                        系统边界外部角色（仅通过对外窗口收件箱协同
                        {rr.allowed_target_roles && rr.allowed_target_roles.length > 0
                          ? `：${rr.allowed_target_roles.join(', ')}`
                          : ''}
                        ，无需内部定编）
                      </div>
                    ) : (
                      noPersonnel && (
                        <div className="rounded-lg border border-dashed border-amber-300 bg-white/70 px-2.5 py-1.5 text-[11px] text-amber-800">
                          暂无人类成员与岗位 Agent 上岗
                        </div>
                      )
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Left: Hierarchical Org Tree */}
        <div className="rounded-xl border border-slate-200/80 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)] lg:col-span-4">
          <div className="mb-3 flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
              <FolderTree className="h-4 w-4 text-sky-700" />
              <span>层级组织树</span>
            </div>
            <button
              type="button"
              onClick={loadOrg}
              className="rounded-lg border border-slate-200 p-1 text-slate-500 hover:bg-slate-50"
              title="刷新"
            >
              <RefreshCw className="h-3.5 w-3.5" />
            </button>
          </div>
          {treeNodes.length === 0 ? (
            <p className="py-8 text-center text-xs text-slate-400">尚未挂载组织节点</p>
          ) : (
            <div className="space-y-1.5">
              {treeNodes.map(({ unit, depth }) => (
                <div
                  key={unit.unit_id}
                  style={{ paddingLeft: `${depth * 16 + 10}px` }}
                  className="flex items-center justify-between gap-2 rounded-lg border border-slate-100 bg-slate-50/70 py-2 pr-3 text-xs"
                >
                  <div className="min-w-0">
                    <div className="truncate font-semibold text-slate-900">{unit.name}</div>
                    <div className="font-mono text-[10px] text-slate-400">{unit.unit_id}</div>
                  </div>
                  {unit.scope_tag && (
                    <span className="shrink-0 rounded bg-sky-50 px-1.5 py-0.5 text-[10px] font-medium text-sky-800 ring-1 ring-sky-200">
                      {formatScopeTag(unit.scope_tag, meta.display)}
                    </span>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Right: Members + Quick Add + Sync History */}
        <div className="space-y-5 lg:col-span-8">
          <div className="rounded-xl border border-slate-200/80 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-slate-900">成员与角色 / RLS 权限映射表</h3>
              <button
                type="button"
                data-testid="fde-org-quick-add-btn"
                onClick={() => setShowAddForm((v) => !v)}
                className="inline-flex items-center gap-1 rounded-lg border border-sky-200 bg-sky-50 px-2.5 py-1 text-xs font-semibold text-sky-800 hover:bg-sky-100"
              >
                <Plus className="h-3.5 w-3.5" />
                <span>{showAddForm ? '收起热同步表单' : '模拟新增成员热同步'}</span>
              </button>
            </div>

            {showAddForm && (
              <form
                onSubmit={handleAddMember}
                className="mb-4 grid grid-cols-1 gap-2 rounded-xl border border-sky-200 bg-sky-50/50 p-3 text-xs sm:grid-cols-5"
              >
                <input
                  type="text"
                  data-testid="fde-add-user-id"
                  value={newUserId}
                  onChange={(e) => setNewUserId(e.target.value)}
                  placeholder="用户 ID (如 act-new-1)"
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
                />
                <input
                  type="text"
                  data-testid="fde-add-user-name"
                  value={newDisplayName}
                  onChange={(e) => setNewDisplayName(e.target.value)}
                  placeholder="姓名 (如 王专员)"
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
                />
                <select
                  value={newRole}
                  onChange={(e) => setNewRole(e.target.value)}
                  className="rounded-lg border border-slate-200 bg-white px-2 py-1.5"
                >
                  {schema.roles
                    .filter((r) => r.name !== 'system' && r.kind !== 'external')
                    .map((r) => (
                      <option key={r.name} value={r.name}>
                        {r.name}
                      </option>
                    ))}
                </select>
                <select
                  value={newUnitId}
                  onChange={(e) => setNewUnitId(e.target.value)}
                  className="rounded-lg border border-slate-200 bg-white px-2 py-1.5"
                >
                  {(orgData?.units || []).map((u) => (
                    <option key={u.unit_id} value={u.unit_id}>
                      {u.name}
                    </option>
                  ))}
                </select>
                <button
                  type="submit"
                  data-testid="fde-add-user-submit"
                  disabled={busyId === 'add-member'}
                  className="rounded-lg bg-[#0F172A] px-3 py-1.5 font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
                >
                  写入增量同步
                </button>
              </form>
            )}

            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-xs">
                <thead className="bg-slate-50/80 text-[11px] font-semibold text-slate-500">
                  <tr>
                    <th className="px-3 py-2 text-left">成员</th>
                    <th className="px-3 py-2 text-left">部门 / 岗位</th>
                    <th className="px-3 py-2 text-left">RLS 数据范围</th>
                    <th className="px-3 py-2 text-center">状态</th>
                    <th className="px-3 py-2 text-right">热切换操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {members.map((m) => (
                    <tr
                      key={m.user_id}
                      data-testid={`fde-org-member-${m.user_id}`}
                      className={m.active ? '' : 'bg-rose-50/30'}
                    >
                      <td className="px-3 py-2.5">
                        <div className="flex items-center gap-1.5">
                          {m.participant_kind === 'agent' ? (
                            <Bot className="h-3.5 w-3.5 shrink-0 text-indigo-600" />
                          ) : (
                            <User className="h-3.5 w-3.5 shrink-0 text-sky-600" />
                          )}
                          <span className="font-semibold text-slate-900">{m.display_name}</span>
                          {m.participant_kind === 'agent' && (
                            <span className="rounded bg-indigo-50 px-1.5 py-0 text-[10px] font-semibold text-indigo-700">
                              Agent
                            </span>
                          )}
                        </div>
                        <div className="font-mono text-[10px] text-slate-400">{m.user_id}</div>
                      </td>
                      <td className="px-3 py-2.5">
                        <div className="text-slate-800">{m.unit_name}</div>
                        <div className="text-[11px] text-slate-500">
                          {m.role_label} ({m.role})
                        </div>
                      </td>
                      <td className="px-3 py-2.5">
                        <div className="flex flex-wrap gap-1">
                          {m.clearance_tags.slice(0, 4).map((tag) => (
                            <span
                              key={tag}
                              className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-700"
                            >
                              {formatScopeTag(tag, meta.display)}
                            </span>
                          ))}
                          {m.clearance_tags.length > 4 && (
                            <span
                              data-testid="fde-org-clearance-overflow"
                              className="rounded bg-slate-200/80 px-1.5 py-0.5 text-[10px] font-medium text-slate-600"
                            >
                              +{m.clearance_tags.length - 4}
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="px-3 py-2.5 text-center">
                        <span
                          data-testid={`fde-member-status-${m.user_id}`}
                          className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                            m.active
                              ? 'bg-emerald-50 text-emerald-700'
                              : 'bg-rose-100 text-rose-700'
                          }`}
                        >
                          {m.active ? '在岗激活' : '已离职停用'}
                        </span>
                      </td>
                      <td className="px-3 py-2.5 text-right">
                        <button
                          type="button"
                          data-testid={`fde-member-toggle-${m.user_id}`}
                          disabled={busyId === m.user_id}
                          onClick={() => handleToggleMember(m)}
                          className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition disabled:opacity-50 ${
                            m.active
                              ? 'border-rose-200 bg-rose-50 text-rose-700 hover:bg-rose-100'
                              : 'border-emerald-200 bg-emerald-50 text-emerald-700 hover:bg-emerald-100'
                          }`}
                        >
                          {m.active ? (
                            <>
                              <UserX className="h-3 w-3" />
                              <span>停用</span>
                            </>
                          ) : (
                            <>
                              <UserCheck className="h-3 w-3" />
                              <span>恢复</span>
                            </>
                          )}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {/* SoD Diagnostics & Sync History */}
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <div className="rounded-xl border border-slate-200/80 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] text-xs">
              <div className="mb-2 flex items-center gap-1.5 font-semibold text-slate-900">
                <ShieldAlert className="h-4 w-4 text-amber-600" />
                <span>SoD 与在岗风险体检</span>
              </div>
              {sod?.healthy ? (
                <p className="text-emerald-700">
                  全部在途审批事项发起人均为在岗有效状态，且声明业务岗位均有在岗负责人。
                </p>
              ) : (
                <div className="space-y-2 text-amber-900">
                  {(sod?.inactive_requester_items || []).map((it) => (
                    <div
                      key={it.item_id}
                      className="rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1.5"
                    >
                      待办 <span className="font-mono font-bold">{it.item_id}</span> 的发起人「
                      {it.requester_name} ({it.requester_actor_id})」已停用
                    </div>
                  ))}
                  {(sod?.unmanned_roles || []).length > 0 && (
                    <div className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-slate-700">
                      暂无在岗成员的声明岗位：
                      {(sod?.unmanned_roles || []).map((u) => u.display_label).join('、')}
                    </div>
                  )}
                </div>
              )}
            </div>

            <div className="rounded-xl border border-slate-200/80 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] text-xs">
              <div className="mb-2 font-semibold text-slate-900">最近组织增量同步记录</div>
              {(orgData?.sync_history || []).length === 0 ? (
                <p className="text-slate-400">暂无增量同步记录，点击「停用/恢复」或新增成员后实时记账。</p>
              ) : (
                <div className="space-y-1.5">
                  {(orgData?.sync_history || []).slice(0, 4).map((diff) => (
                    <div
                      key={`${diff.version}-${diff.synced_at}`}
                      className="flex items-center justify-between rounded-lg bg-slate-50 px-2.5 py-1.5 text-[11px]"
                    >
                      <span className="font-mono font-semibold text-slate-800">
                        v{diff.version} · {diff.source}
                      </span>
                      <span className="text-slate-500">
                        +{diff.added_members.length} / 改{diff.updated_members.length} / 停
                        {diff.deactivated_members.length} · {formatLocalTime(diff.synced_at)}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
