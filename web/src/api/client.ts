export type ParticipantKind = 'human' | 'agent' | 'service';

export interface ActorProfile {
  actor_id: string;
  role: string;
  display_name: string;
  actor_kind?: ParticipantKind;
  unit_id: string;
  unit_name: string;
  title: string;
  badge: string;
  clearance_tags: string[];
  is_admin_ops: boolean;
}

export interface MemberDirectoryEntry {
  actor_id: string;
  display_name: string;
  actor_kind: ParticipantKind;
  role: string;
  role_label: string;
  title: string;
  worker_id?: string | null;
  enabled: boolean;
  status: string;
}

export interface AutopilotStatus {
  running: boolean;
  poll_interval_seconds: number;
  last_tick_at: string | null;
  total_auto_rounds: number;
  fault_note: string | null;
}

export interface RoleQueueEntrySummary {
  item_id: string;
  object_type: string;
  title: string;
  card_kind: string;
  status: string;
  status_label: string;
  assignee_role: string;
  assignee_role_label: string;
  requester_actor_id: string;
  claimed_by_actor_id: string;
  resolved_by_actor_id: string;
  parent_order_id: string;
  target_object_type: string;
  target_object_id: string;
  intent_action: string;
  intent_action_label: string;
  resolution_note: string;
  relation: 'assigned' | 'claimed' | 'delegated_by_me' | 'completed_by_me';
  is_active: boolean;
}

export interface DisplayDictionary {
  ontologies?: Record<string, string>;
  categories?: Record<string, string>;
  objects?: Record<string, string>;
  object_properties?: Record<string, string>;
  links?: Record<string, string>;
  fields?: Record<string, string>;
  field_overrides?: Record<string, string>;
  actions?: Record<string, string>;
  edit_functions?: Record<string, string>;
  functions?: Record<string, string>;
  automations?: Record<string, string>;
  interfaces?: Record<string, string>;
  roles?: Record<string, string>;
  statuses?: Record<string, string>;
  values?: Record<string, string>;
  cardinalities?: Record<string, string>;
  kinds?: Record<string, string>;
  invariants?: Record<string, string>;
  errors?: Record<string, string>;
}

export interface WorkQueueDescriptor {
  object_type: string;
  id_field: string;
  kind_field: string;
  status_field: string;
  active_statuses: string[];
  target_type_field: string;
  target_id_field: string;
  intent_action_field: string;
  intent_params_field: string;
  requester_field: string;
  assignee_role_field: string;
  accept_op: string;
  decline_op: string;
  claim_op?: string | null;
  id_param: string;
  note_param: string;
  settled_run_param: string;
}

export interface SandboxPresetStep {
  action: string;
  params: Record<string, unknown>;
  actor_id?: string;
}

export interface SandboxPreset {
  preset_id: string;
  title: string;
  subtitle: string;
  badge?: string;
  steps: SandboxPresetStep[];
}

export type SurfaceId = 'app' | 'builder' | 'fde';

export interface ConsoleMeta {
  ok: boolean;
  world_mode: string;
  enabled_surfaces?: SurfaceId[];
  default_surface?: SurfaceId;
  app_title: string;
  app_subtitle: string;
  pack_hint: string;
  actor: ActorProfile;
  actor_directory?: Record<string, MemberDirectoryEntry>;
  autopilot?: AutopilotStatus | null;
  demo_actor_switch: boolean;
  demo_actors: ActorProfile[];
  display: DisplayDictionary;
  work_queue: WorkQueueDescriptor | null;
  sandbox_presets: SandboxPreset[];
  quick_prompts?: string[];
  assistant_welcome?: string;
  assistant_mode?: 'llm_sandbox' | 'offline_fallback';
  assistant_model?: string | null;
  value_unit_label?: string;
  autonomy_mode: string;
  state_fingerprint: Record<string, unknown>;
  capabilities: {
    is_admin_ops: boolean;
    has_org_directory: boolean;
    device_count: number;
  };
}

export interface SchemaFieldMeta {
  name: string;
  display_label: string;
  type: string;
  property_kind: 'datatype' | 'object';
  range?: string;
  multiple?: boolean;
  masked?: boolean;
  masked_roles?: string[];
  owned: boolean;
  required?: boolean;
  choices?: unknown[];
  default?: unknown;
}

export interface SchemaEntityMeta {
  name: string;
  display_label: string;
  primary_key: string;
  title?: string | null;
  fields: SchemaFieldMeta[];
  interfaces: string[];
  owned: boolean;
  owned_fields: string[];
  security_tag_fields: string[];
  aggregate_root: boolean;
  append_only: boolean;
  superclasses: string[];
  read_only_source: boolean;
  status_field?: string | null;
  initial_statuses?: string[];
  transitions?: Record<string, string[]>;
  in_role_scope: boolean;
  visible_count: number;
}

export interface SchemaActionMeta {
  name: string;
  display_label: string;
  description: string;
  allowed_roles: string[];
  revert_roles: string[];
  touched_object_types?: string[];
  affects_source: boolean;
  visibility: string;
  params: {
    type?: string;
    properties?: Record<
      string,
      {
        type?: string;
        title?: string;
        default?: unknown;
        description?: string;
        enum?: unknown[];
      }
    >;
    required?: string[];
  };
}

export interface SchemaFunctionMeta {
  name: string;
  display_label: string;
  description: string;
  params_schema?: Record<string, unknown>;
}

export interface SchemaInvariantMeta {
  kind: 'state' | 'transition';
  name: string;
  code: string;
  description: string;
}

export interface SchemaCatalog {
  ok: boolean;
  object_types: SchemaEntityMeta[];
  interfaces: Array<{ name: string; required_fields: string[]; description: string; implementations: string[] }>;
  object_properties: Array<{
    name: string;
    domain: string;
    range: string;
    cardinality: string;
    owned: boolean;
    field?: string;
    description?: string;
  }>;
  actions: SchemaActionMeta[];
  functions: SchemaFunctionMeta[];
  automations: Array<{ name: string; watch_object_type: string; description: string }>;
  roles: Array<{
    name: string;
    description: string;
    declared: boolean;
    kind?: 'internal' | 'external';
    accepts_external?: boolean;
    allowed_target_roles?: string[];
    allowed_actions: string[];
    revert_actions: string[];
    masked_fields: string[];
  }>;
  invariants: SchemaInvariantMeta[];
}

export interface RecordInstance {
  object_type: string;
  object_id: string;
  primary_key: string;
  title: string;
  version: number;
  security_tags: string[];
  owned: boolean;
  read_only_source: boolean;
  properties: Record<string, unknown>;
}

export interface LineageNode extends RecordInstance {
  display_label: string;
  hop: number;
  relation: 'root' | 'upstream' | 'downstream';
}

export interface LineageEdge {
  direction: 'upstream' | 'downstream';
  link_type: string;
  source_type: string;
  source_id: string;
  target_type: string;
  target_id: string;
  peer_type: string;
  peer_id: string;
}

export interface LineageResponse {
  ok: boolean;
  root: LineageNode;
  nodes: LineageNode[];
  edges: LineageEdge[];
  hops: {
    upstream: LineageNode[];
    downstream: LineageNode[];
  };
}

export interface FieldDelta {
  field: string;
  before?: unknown;
  after?: unknown;
  primary?: unknown;
  sandbox?: unknown;
}

export interface ObjectDeltaSummary {
  kind?: string;
  object_type: string;
  object_id: string;
  object_title?: string;
  before?: Record<string, unknown> | null;
  after?: Record<string, unknown> | null;
  field_deltas: FieldDelta[];
}

export interface ActionSubmitResponse {
  ok: boolean;
  valid?: boolean;
  committed?: boolean;
  mode?: string;
  effective_mode?: string;
  status: string;
  outcome?: string;
  action: string;
  run_id?: string;
  changes?: ObjectDeltaSummary[];
  error_code?: string | null;
  error?: string | null;
  hint_zh?: string;
  zero_external_dirty_write?: boolean;
}

export interface SandboxCreateResponse {
  ok: boolean;
  sandbox_id: string;
  world_mode: string;
  base_fingerprint: Record<string, unknown>;
  steps: Array<Record<string, unknown>>;
}

export interface SandboxDiffResponse {
  ok: boolean;
  sandbox_id: string;
  created: Array<{ object_type: string; object_id: string; object_title?: string; after: Record<string, unknown> }>;
  updated: Array<{
    object_type: string;
    object_id: string;
    object_title?: string;
    before: Record<string, unknown>;
    after: Record<string, unknown>;
    field_deltas: FieldDelta[];
  }>;
  deleted: Array<{ object_type: string; object_id: string; object_title?: string; before: Record<string, unknown> }>;
  total_changes: number;
  step_count: number;
  steps: Array<Record<string, unknown>>;
  primary_fingerprint_unchanged: boolean;
  zero_external_dirty_write: boolean;
}

export interface AuditRunEntry {
  run_id: string;
  action_type: string;
  action_label: string;
  actor_id: string;
  actor_display_name?: string;
  actor_role: string;
  params: Record<string, unknown>;
  status: 'COMMITTED' | 'REJECTED' | 'REVERTED';
  status_label: string;
  governance_channel: 'auto' | 'human' | 'escalated' | 'shadow';
  executed_at: string;
  approved_by?: string | null;
  reverted_by_run_id?: string | null;
  error_code?: string | null;
  error_message?: string | null;
  hint_zh?: string;
  changes: ObjectDeltaSummary[];
  external_dirty_writes: number;
}

export interface AuditResponse {
  ok: boolean;
  runs: AuditRunEntry[];
  shadow_entries: Array<Record<string, unknown>>;
  shadow_report: {
    total: number;
    shadow_total: number;
    shadow_would_approve: number;
    shadow_would_reject: number;
    shadow_would_approve_rate: number;
    auto_committed: number;
    escalated: number;
    error_code_distribution: Record<string, number>;
    outcome_distribution: Record<string, number>;
  };
  summary: {
    total_runs: number;
    committed: number;
    rejected: number;
    reverted: number;
    external_dirty_writes: number;
  };
}

export interface AssistantCard {
  kind: 'object' | 'sandbox' | 'sandbox_preset' | 'sandbox_session' | 'audit';
  title: string;
  subtitle: string;
  object_type?: string;
  object_id?: string;
  preset_id?: string;
  sandbox_id?: string;
  route?: string;
}

export interface AssistantToolTraceItem {
  tool: string;
  summary: string;
  ok: boolean;
}

export interface AssistantChatResponse {
  ok: boolean;
  reply: string;
  highlights: Array<{ label: string; value: string }>;
  cards: AssistantCard[];
  assistant_mode?: 'llm_sandbox' | 'offline_fallback';
  assistant_model?: string | null;
  sandbox_id?: string | null;
  tool_trace?: AssistantToolTraceItem[];
  rls_scope: string[];
}

export interface AdminDevicesResponse {
  ok: boolean;
  world_mode: string;
  devices: Array<{
    device_id: string;
    name: string;
    kind: string;
    endpoint: string;
    status: string;
    status_label?: string;
    domain_mode: 'coupled' | 'standalone';
    owned_object_types: string[];
    shared_object_types: string[];
    handled_actions: string[];
  }>;
  standalone_object_types: Array<{
    object_type: string;
    display_label: string;
    domain_mode: 'standalone';
    owned: boolean;
  }>;
  coupled_object_types: string[];
}

export interface AdminAutonomyResponse {
  ok: boolean;
  policy: {
    default_mode: 'SHADOW' | 'COPILOT_ESCALATE' | 'AUTO_UNDER_CEILING';
    default_escalation_action?: string | null;
    default_escalation_assignee_role?: string | null;
    rules: Array<{
      action: string;
      roles: string[];
      mode: 'SHADOW' | 'COPILOT_ESCALATE' | 'AUTO_UNDER_CEILING';
      ceiling_field?: string | null;
      max_value?: number | null;
      escalation_action?: string | null;
      escalation_assignee_role?: string | null;
    }>;
  };
  shadow_report: AuditResponse['shadow_report'];
  recent_ledger: Array<Record<string, unknown>>;
  external_dirty_writes: number;
}

export interface AdminOrgResponse {
  ok: boolean;
  units: Array<{
    unit_id: string;
    name: string;
    parent_id: string | null;
    unit_kind: string;
    scope_tag: string;
  }>;
  members: Array<{
    user_id: string;
    display_name: string;
    role: string;
    unit_id: string;
    title: string;
    active: boolean;
    clearance_tags: string[];
  }>;
  roles: SchemaCatalog['roles'];
}

export type BlueprintFieldOwnership = 'external_synced' | 'overlay_extension' | 'ontology_owned';

export interface BlueprintFieldMeta {
  name: string;
  display_label: string;
  type: string;
  required: boolean;
  is_primary_key: boolean;
  is_status_field: boolean;
  ownership: BlueprintFieldOwnership;
}

export interface BlueprintAttachedDevice {
  device_id: string;
  name: string;
  kind: string;
  status: string;
  binding: 'owned' | 'shared';
}

export interface BlueprintEntityMeta {
  name: string;
  display_label: string;
  description: string;
  extends?: string | null;
  primary_key: string;
  status_field: string | null;
  initial_statuses: string[];
  transitions: Record<string, string[]>;
  terminal_statuses: string[];
  fields: BlueprintFieldMeta[];
  attached_devices: BlueprintAttachedDevice[];
  touched_by_actions: string[];
  in_role_scope: boolean;
  visible_count: number;
  draft_status?: 'base' | 'draft_added' | 'draft_modified';
}

export interface BlueprintLinkMeta {
  name: string;
  field: string;
  display_label: string;
  source: string;
  target: string;
  cardinality: string;
  cardinality_label: string;
  min_cardinality?: number;
  max_cardinality?: number | null;
  inverse_name?: string | null;
  description: string;
  draft_status?: 'base' | 'draft_added' | 'draft_modified';
}

export interface BlueprintRuleSummary {
  precondition_count: number;
  preconditions: Array<{
    name: string;
    code: string;
    description: string;
  }>;
  mutation_count: number;
  mutations: Array<{
    op: string;
    object_type: string;
    set_fields: string[];
  }>;
}

export interface BlueprintActionMeta {
  name: string;
  display_label: string;
  description: string;
  implementation_kind: 'rule' | 'edit_function';
  edit_function_name: string | null;
  allowed_roles: string[];
  in_role_scope: boolean;
  touched_object_types: string[];
  params_schema: Record<string, unknown>;
  rule_summary: BlueprintRuleSummary | null;
  contract?: {
    modifies: string[];
    creates: string[];
    deletes: string[];
    ensures: Array<Record<string, unknown>>;
  } | null;
  autonomy_mode: string;
  draft_status?: 'base' | 'draft_added' | 'draft_modified';
}

export interface BlueprintEditFunctionMeta {
  name: string;
  display_label: string;
  description: string;
  touched_object_types: string[];
  bound_actions: string[];
  params_schema: Record<string, unknown>;
}

export interface BlueprintFunctionMeta {
  name: string;
  display_label: string;
  description: string;
  read_only: boolean;
  params_schema: Record<string, unknown>;
}

export interface BlueprintInvariantMeta {
  kind: string;
  name: string;
  code: string | null;
  description: string;
  draft_status?: 'base' | 'draft_added' | 'draft_modified';
}

export interface BlueprintSummary {
  object_type_count: number;
  link_count: number;
  action_count: number;
  rule_action_count: number;
  edit_function_action_count: number;
  edit_function_count: number;
  function_count: number;
  invariant_count: number;
  fsm_object_count: number;
}

export interface BlueprintRoleMeta {
  name: string;
  display_label?: string;
  description?: string;
  kind?: 'internal' | 'external';
  accepts_external?: boolean;
  allowed_target_roles?: string[];
}

export interface BlueprintResponse {
  ok: boolean;
  spec_name: string;
  spec_version: string;
  blueprint_fingerprint: string;
  summary: BlueprintSummary;
  object_types: BlueprintEntityMeta[];
  disjoint_types?: Array<[string, string]>;
  links: BlueprintLinkMeta[];
  actions: BlueprintActionMeta[];
  edit_functions: BlueprintEditFunctionMeta[];
  functions: BlueprintFunctionMeta[];
  invariants: BlueprintInvariantMeta[];
  roles?: BlueprintRoleMeta[];
}

export interface StaticCheckIssue {
  target: string;
  display_label?: string;
  code: string;
  detail: string;
}

export interface StaticCheckItem {
  id: string;
  label: string;
  status: 'PASS' | 'FAIL';
  detail: string;
  issues: StaticCheckIssue[];
}

export interface StaticCheckFsmDetail {
  object_type: string;
  display_label: string;
  initial_statuses: string[];
  terminal_statuses: string[];
  state_count: number;
  status: 'PASS' | 'FAIL';
  detail: string;
}

export interface BlueprintStaticCheckResponse {
  ok: boolean;
  cached?: boolean;
  verdict: 'HEALTHY' | 'ISSUES_FOUND';
  elapsed_ms: number;
  blueprint_fingerprint: string;
  summary: {
    total_checks: number;
    passed_checks: number;
    failed_checks: number;
    total_classes: number;
    fsm_checked_count: number;
    fsm_live_count: number;
    total_actions: number;
    total_relations: number;
    total_invariants: number;
  };
  checks: StaticCheckItem[];
  fsm_details: StaticCheckFsmDetail[];
}

export interface BuilderOverlayAppliedOp {
  op_id?: string;
  op: string;
  summary?: string;
  object_type?: string;
  field_name?: string;
  label_zh?: string;
  generated_action?: string | null;
  generated_action_label_zh?: string | null;
  [k: string]: unknown;
}

export interface BuilderOverlayState {
  ok: boolean;
  allow_live_edit: boolean;
  op_count: number;
  can_undo: boolean;
  ops: BuilderOverlayAppliedOp[];
}

export interface BuilderOverlayOpPayload {
  op:
    | 'add_field'
    | 'add_object_type'
    | 'add_link'
    | 'add_role'
    | 'set_field_masking'
    | 'set_display_label';
  [k: string]: unknown;
}

export interface BuilderOverlayMutateResponse extends BuilderOverlayState {
  blueprint_fingerprint: string;
  applied?: BuilderOverlayAppliedOp;
  undone?: BuilderOverlayAppliedOp | null;
  cleared_count?: number;
}

export interface BuilderExportPythonResponse {
  ok: boolean;
  filename: string;
  op_count: number;
  code: string;
}

export interface M1ExpertChatResponse {
  ok: boolean;
  reply: string;
  assistant_mode: 'llm_sandbox' | 'offline_fallback';
  assistant_model?: string | null;
  tool_trace: AssistantToolTraceItem[];
  static_report: BlueprintStaticCheckResponse | null;
  applied_changes?: BuilderOverlayAppliedOp[];
  model_mutated?: boolean;
  cards: Array<Record<string, unknown>>;
}

export interface SseStreamCallbacks<TDone> {
  onMeta?: (payload: Record<string, unknown>) => void;
  onTool?: (trace: AssistantToolTraceItem) => void;
  onToolStart?: (trace: AgentChatToolTrace) => void;
  onToolResult?: (trace: AgentChatToolTrace) => void;
  onDelta?: (text: string) => void;
  onDone?: (payload: TDone) => void;
  onError?: (message: string) => void;
}

export type AutonomyModeName = 'SHADOW' | 'AUTO_UNDER_CEILING' | 'COPILOT_ESCALATE';
export type GradientTriageStatus = 'OPEN' | 'ADOPTED_FOR_M1' | 'KEPT_AS_OVERLAY' | 'DISMISSED';

export interface WorkforceRoleSnapshot {
  role: string;
  display_name: string;
  mode: AutonomyModeName;
  max_value: number | null;
  halted: boolean;
  allowed_action_count: number;
  allowed_actions: string[];
  masked_field_count: number;
  auto_committed_count: number;
  escalated_count: number;
  intercepted_count: number;
  halted_count: number;
}

export interface AppWorkforceResponse {
  ok: boolean;
  emergency_halt: boolean;
  halt_reason: string;
  halted_roles: string[];
  default_mode: AutonomyModeName;
  can_manage: boolean;
  roles: WorkforceRoleSnapshot[];
}

export interface WorkforcePolicyUpdatePayload {
  emergency_halt?: boolean;
  halt_reason?: string;
  role?: string;
  halted?: boolean;
  mode?: AutonomyModeName;
  max_value?: number | null;
}

export interface WorkQueuePreviewResponse {
  ok: boolean;
  valid: boolean;
  item_id: string;
  action: string;
  action_label: string;
  target_object_type: string;
  target_object_id: string;
  preview_actor_id?: string;
  preview_actor_name?: string;
  changes: ObjectDeltaSummary[];
  error_code?: string | null;
  hint_zh?: string;
  card_context?: Record<string, unknown>;
}

export interface WorkQueueCardPayloadResponse {
  ok: boolean;
  item_id: string;
  card: Record<string, unknown>;
}

export interface AppRoiObjectSummary {
  object_type: string;
  display_label: string;
  record_count: number;
  metric_field?: string | null;
  metric_total?: number | null;
}

export interface AppRoiSummaryResponse {
  ok: boolean;
  actor_id: string;
  actor_role: string;
  emergency_halt: boolean;
  sql_queries_executed: number;
  summary: {
    total_visible_records: number;
    visible_categories: number;
    committed_count: number;
    auto_committed_count: number;
    escalated_count: number;
    rejected_count: number;
    reverted_count: number;
    halted_count: number;
    external_dirty_writes: number;
  };
  object_summaries: AppRoiObjectSummary[];
}

export interface RoleWorkerSummary {
  worker_id: string;
  display_name: string;
  description: string;
  actor_id: string;
  actor_kind?: ParticipantKind;
  role: string;
  role_label: string;
  clearance_tags: string[];
  pending_count: number;
  total_inbox_count: number;
  active_item_count?: number;
  completed_item_count?: number;
  work_items?: RoleQueueEntrySummary[];
  autonomy_mode: AutonomyModeName;
  max_value: number | null;
  halted: boolean;
  emergency_halt: boolean;
  enabled?: boolean;
  status?: 'ONLINE' | 'PAUSED' | 'HALTED';
  custom_instructions?: string;
  execution_engine?: string;
  provisioned_by?: string;
  created_at?: string;
}

export interface WorkerStepReportItem {
  step_id: string;
  round_index: number;
  timestamp: string;
  worker_id: string;
  worker_name: string;
  actor_id: string;
  actor_role: string;
  role_label?: string;
  item_id?: string | null;
  item_title?: string;
  action?: string;
  action_label?: string;
  outcome:
    | 'COMPLETED'
    | 'DELEGATED_SUBTASK'
    | 'ESCALATED_TO_HUMAN'
    | 'WAITING_SUBTASK'
    | 'OCC_CONFLICT_RETRY'
    | 'EMERGENCY_HALTED'
    | 'SHADOW_RECORDED'
    | 'BLOCKED'
    | 'IDLE';
  committed: boolean;
  spawned_item_id?: string | null;
  target_assignee_role?: string | null;
  target_assignee_label?: string;
  simulated_error_code?: string | null;
  summary_zh: string;
  run_id?: string | null;
}

export interface QuickOrderPreset {
  preset_id: string;
  title: string;
  subtitle: string;
  badge?: string;
  actor_id?: string;
  action: string;
  params: Record<string, unknown>;
}

export interface AppWorkersResponse {
  ok: boolean;
  enabled: boolean;
  work_item_types?: string[];
  emergency_halt: boolean;
  halt_reason?: string;
  can_dispatch: boolean;
  workers: RoleWorkerSummary[];
  quick_orders: QuickOrderPreset[];
  recent_runs: WorkerStepReportItem[];
  autopilot?: AutopilotStatus;
}

export interface AppWorkersTickResponse extends AppWorkersResponse {
  rounds_executed: number;
  steps: WorkerStepReportItem[];
}

export interface AppQuickOrderDispatchResponse extends AppWorkersResponse {
  dispatched: boolean;
  preset_id?: string | null;
  order_id?: string | null;
  run_id?: string | null;
  message: string;
}

export interface GradientFeedbackItem {
  entry_id: string;
  created_at: string;
  source: 'rejection' | 'shadow_deviation' | 'manual_override';
  actor_id: string;
  actor_role: string;
  actor_role_label: string;
  item_id: string;
  action: string;
  action_label: string;
  target_object_type: string;
  target_object_id: string;
  target_object_label: string;
  reason: string;
  params: Record<string, unknown>;
  diff_summary: ObjectDeltaSummary[];
  triage_status: GradientTriageStatus;
  triage_note: string;
  triaged_by?: string | null;
  triaged_at?: string | null;
}

export interface BuilderFeedbackResponse {
  ok: boolean;
  items: GradientFeedbackItem[];
  summary: {
    total_count: number;
    open_count: number;
    adopted_count: number;
    overlay_count: number;
    dismissed_count: number;
  };
}

export interface FdeOrgUnit {
  unit_id: string;
  name: string;
  parent_id: string | null;
  unit_kind: string;
  scope_tag: string;
  metadata?: Record<string, unknown>;
}

export interface FdeOrgMember {
  user_id: string;
  display_name: string;
  participant_kind?: ParticipantKind;
  worker_id?: string | null;
  agent_status?: string | null;
  role: string;
  role_label: string;
  unit_id: string;
  unit_name: string;
  title: string;
  active: boolean;
  clearance_tags: string[];
}

export interface FdeRoleRosterAgent {
  worker_id: string;
  actor_id: string;
  display_name: string;
  status: string;
  enabled: boolean;
  autonomy_mode: AutonomyModeName;
  max_value: number | null;
  pending_count: number;
  clearance_tags: string[];
}

export interface FdeRoleRosterItem {
  role: string;
  role_label: string;
  description: string;
  kind?: 'internal' | 'external';
  accepts_external?: boolean;
  allowed_target_roles?: string[];
  humans: FdeOrgMember[];
  agents: FdeRoleRosterAgent[];
}

export interface AgentChatToolTrace {
  tool: string;
  args?: Record<string, unknown>;
  result?: unknown;
  ok?: boolean;
  summary: string;
}

export interface FdeAgentDebugChatDone {
  ok: boolean;
  reply: string;
  assistant_mode: 'llm_sandbox' | 'offline_fallback';
  assistant_model: string | null;
  tool_trace: AgentChatToolTrace[];
  mutated: boolean;
  allow_governed_write: boolean;
}

export interface AppWorkerActivityBasis {
  item_id: string;
  outcome: string;
  summary: string;
}

export interface AppWorkerChatDone {
  ok: boolean;
  reply: string;
  assistant_mode: 'llm_sandbox' | 'offline_fallback';
  assistant_model: string | null;
  tool_trace: AgentChatToolTrace[];
  activity_basis: AppWorkerActivityBasis[];
  focus_item_id?: string;
}

export interface FdeOrgSyncDiff {
  version: number;
  source: string;
  synced_at: string;
  added_units: string[];
  updated_units: string[];
  removed_units: string[];
  added_members: string[];
  updated_members: string[];
  deactivated_members: string[];
  moved_members: Record<string, { from: string; to: string }>;
  removed_members: string[];
  revoked_actor_ids: string[];
}

export interface FdeOrgResponse {
  ok: boolean;
  org_bound: boolean;
  snapshot_version: number;
  sync_history: FdeOrgSyncDiff[];
  units: FdeOrgUnit[];
  members: FdeOrgMember[];
  role_roster?: FdeRoleRosterItem[];
  sod_diagnostics: {
    healthy: boolean;
    inactive_requester_items: Array<{
      item_id: string;
      requester_actor_id: string;
      requester_name: string;
      status: string;
    }>;
    unmanned_roles: Array<{ role: string; display_label: string }>;
  };
  diff?: FdeOrgSyncDiff;
}

export interface FdeOrgSyncDeltaPayload {
  upsert_units?: Array<{
    unit_id: string;
    name: string;
    parent_id?: string | null;
    unit_kind?: string;
    scope_tag?: string;
  }>;
  upsert_members?: Array<{
    user_id: string;
    display_name: string;
    role: string;
    unit_id: string;
    title?: string;
    extra_clearance_tags?: string[];
    active?: boolean;
  }>;
  deactivate_member_ids?: string[];
  source?: string;
}

export interface FdeAgentRoleSummary {
  role: string;
  display_name: string;
  kind?: 'internal' | 'external';
  accepts_external?: boolean;
  autonomy_mode: AutonomyModeName;
  max_value: number | null;
  halted: boolean;
  emergency_halt: boolean;
  allowed_actions: Array<{ name: string; label: string }>;
  allowed_action_count: number;
  masked_fields: string[];
  masked_field_count: number;
  visible_table_count: number;
  visible_record_count: number;
  probe_actor: {
    actor_id: string;
    role: string;
    clearance_tags: string[];
  };
  mcp_tools: Array<{ name: string; mode: string; summary: string }>;
}

export interface FdeAgentSampleActor {
  actor_id: string;
  display_name: string;
  role: string;
  role_label: string;
  clearance_tags: string[];
}

export interface FdeAgentTableHint {
  table: string;
  display_label: string;
  row_count: number;
  masked_columns: string[];
  sample_columns: string[];
}

export interface FdeAgentsResponse {
  ok: boolean;
  emergency_halt: boolean;
  agents: FdeAgentRoleSummary[];
  sample_actors: FdeAgentSampleActor[];
  table_hints: FdeAgentTableHint[];
  role_workers?: {
    ok: boolean;
    enabled: boolean;
    active_worker_count?: number;
    work_item_types?: string[];
    emergency_halt: boolean;
    halt_reason?: string;
    workers: RoleWorkerSummary[];
    recent_runs: WorkerStepReportItem[];
    autopilot?: AutopilotStatus;
  };
  org_units?: FdeOrgUnit[];
}

export interface FdePromptPreviewPayload {
  role: string;
  actor_id?: string | null;
  display_name?: string;
  clearance_tags?: string[];
  initial_mode?: AutonomyModeName;
  max_value?: number | null;
  custom_instructions?: string;
}

export interface FdePromptPreviewResponse {
  ok: boolean;
  role: string;
  actor_id: string;
  initial_mode: AutonomyModeName;
  clearance_tags: string[];
  system_prompt: string;
}

export interface FdeProvisionAgentPayload extends FdePromptPreviewPayload {
  execution_engine?: 'deterministic' | 'llm_assisted';
  sync_to_org_directory?: boolean;
  unit_id?: string;
  worker_id?: string | null;
}

export interface FdeProvisionAgentResponse extends FdeAgentsResponse {
  created: RoleWorkerSummary & { system_prompt: string };
  system_prompt: string;
}

export interface FdeWorkerPromptResponse {
  ok: boolean;
  worker_id: string;
  display_name: string;
  actor_id: string;
  role: string;
  enabled: boolean;
  autonomy_mode: AutonomyModeName;
  max_value: number | null;
  clearance_tags: string[];
  custom_instructions: string;
  execution_engine: string;
  system_prompt: string;
}

export interface FdeDriverScaffoldPayload {
  device_id: string;
  system_name?: string;
  kind?: string;
  endpoint?: string;
  owned_object_types?: string[];
  shared_object_types?: string[];
  handled_actions?: string[];
  allow_source_revert?: boolean;
}

export interface FdeDriverScaffoldResponse {
  ok: boolean;
  device_id: string;
  system_name: string;
  kind: string;
  endpoint: string;
  filename: string;
  owned_object_types: string[];
  shared_object_types: string[];
  handled_actions: string[];
  code: string;
  handover_checklist: string[];
}

export interface FdeAssistantAppliedAction {
  kind: string;
  summary: string;
  snapshot_version?: number;
  worker_id?: string;
  actor_id?: string;
  role?: string;
  autonomy_mode?: AutonomyModeName;
  clearance_tags?: string[];
  enabled?: boolean;
  device_id?: string;
  status?: string;
  filename?: string;
  code?: string;
  handover_checklist?: string[];
}

export interface FdeAssistantChatResponse {
  ok: boolean;
  reply: string;
  assistant_mode: 'llm_sandbox' | 'offline_fallback';
  assistant_model: string | null;
  tool_trace: AssistantToolTraceItem[];
  applied_actions: FdeAssistantAppliedAction[];
  fde_mutated: boolean;
}

export interface FdeSightlineSqlResponse {
  ok: boolean;
  actor: {
    actor_id: string;
    role: string;
    clearance_tags: string[];
  };
  columns: string[];
  rows: Array<Record<string, unknown>>;
  row_count: number;
  masked_columns: string[];
  truncated: boolean;
  error_code?: string;
  message?: string;
}

export type FdeDeviceLifecycleStatus = 'MOUNTED' | 'DRAINING' | 'DETACHED';

export interface FdeSoftwareDevice {
  device_id: string;
  name: string;
  kind: string;
  endpoint: string;
  status: FdeDeviceLifecycleStatus;
  driver_status: string;
  owned_object_types: string[];
  shared_object_types: string[];
  handled_actions: string[];
  allow_source_revert: boolean;
}

export interface FdeSoftwareObjectRoute {
  object_type: string;
  display_label: string;
  owner_mode: 'native' | 'coupled';
  device_id: string | null;
  device_name: string;
}

export interface FdeSoftwareResponse {
  ok: boolean;
  world_mode: 'standalone' | 'coupled' | 'counterfactual';
  registry_bound: boolean;
  devices: FdeSoftwareDevice[];
  object_routing: FdeSoftwareObjectRoute[];
  unbound_coupled_actions: Array<{ action: string; label: string }>;
}

export interface FdeRuntimeDeviation {
  entry_id: string;
  run_id: string;
  source: string;
  recorded_at: string;
  action: string;
  action_label: string;
  actor_id: string;
  actor_role: string;
  actor_role_label: string;
  outcome: string;
  error_code: string | null;
  error: string;
  params: Record<string, unknown>;
  diff_summary: ObjectDeltaSummary[];
}

export interface FdeGradientsResponse {
  ok: boolean;
  feedback_entries: GradientFeedbackItem[];
  runtime_deviations: FdeRuntimeDeviation[];
  summary: {
    total_count: number;
    open_feedback_count: number;
    adopted_count: number;
    runtime_intercept_count: number;
  };
}

export interface FdePytestFixtureResponse {
  ok: boolean;
  entry_id: string;
  filename: string;
  code: string;
}

const ACTOR_STORAGE_KEY = 'oo_console_actor_id';

function readStoredActorId(): string | null {
  try {
    if (typeof window !== 'undefined' && window.sessionStorage) {
      const saved = window.sessionStorage.getItem(ACTOR_STORAGE_KEY);
      return saved && saved.trim() ? saved.trim() : null;
    }
  } catch {
    // ignore storage access failure
  }
  return null;
}

let activeActorHeader: string | null = readStoredActorId();

export function setActiveActorId(actorId: string | null): void {
  activeActorHeader = actorId && actorId.trim() ? actorId.trim() : null;
  try {
    if (typeof window !== 'undefined' && window.sessionStorage) {
      if (activeActorHeader) {
        window.sessionStorage.setItem(ACTOR_STORAGE_KEY, activeActorHeader);
      } else {
        window.sessionStorage.removeItem(ACTOR_STORAGE_KEY);
      }
    }
  } catch {
    // ignore storage write failure
  }
}

export function getActiveActorId(): string | null {
  return activeActorHeader;
}

function buildApiHeaders(initHeaders?: HeadersInit, hasBody = false): Headers {
  const headers = new Headers(initHeaders || {});
  if (!headers.has('Content-Type') && hasBody) {
    headers.set('Content-Type', 'application/json');
  }
  if (activeActorHeader) {
    headers.set('X-Actor-Id', activeActorHeader);
  }
  if (
    !headers.has('X-Surface') &&
    typeof window !== 'undefined' &&
    (window.location.pathname === '/app' || window.location.pathname.startsWith('/app/'))
  ) {
    headers.set('X-Surface', 'app');
  }
  return headers;
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = buildApiHeaders(init?.headers, Boolean(init?.body));
  const resp = await fetch(path, { ...init, headers });
  const text = await resp.text();
  let data: unknown = {};
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { ok: false, error: text || `HTTP ${resp.status}` };
  }
  if (!resp.ok) {
    const errObj = data as { error?: string; hint_zh?: string; message?: string };
    throw new Error(errObj.message || errObj.hint_zh || errObj.error || `请求失败 (${resp.status})`);
  }
  return data as T;
}

async function apiStreamSse<TDone>(
  path: string,
  body: unknown,
  callbacks: SseStreamCallbacks<TDone>,
  signal?: AbortSignal
): Promise<TDone | null> {
  const headers = buildApiHeaders({ Accept: 'text/event-stream' }, true);
  const resp = await fetch(path, {
    method: 'POST',
    headers,
    body: JSON.stringify(body),
    signal,
  });
  if (!resp.ok) {
    const raw = await resp.text();
    let msg = `请求失败 (${resp.status})`;
    try {
      const parsed = raw ? JSON.parse(raw) : {};
      msg = parsed.message || parsed.hint_zh || parsed.error || msg;
    } catch {
      if (raw) msg = raw;
    }
    throw new Error(msg);
  }
  if (!resp.body) {
    throw new Error('当前浏览器不支持流式响应');
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';
  let donePayload: TDone | null = null;

  const dispatchFrame = (rawFrame: string) => {
    const lines = rawFrame.split('\n');
    let eventName = 'message';
    const dataLines: string[] = [];
    for (const line of lines) {
      if (line.startsWith('event:')) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trimStart());
      }
    }
    if (dataLines.length === 0) return;
    let parsed: Record<string, unknown> = {};
    try {
      parsed = JSON.parse(dataLines.join('\n')) as Record<string, unknown>;
    } catch {
      return;
    }
    if (eventName === 'meta') {
      callbacks.onMeta?.(parsed);
    } else if (eventName === 'tool_start') {
      callbacks.onToolStart?.(parsed as unknown as AgentChatToolTrace);
    } else if (eventName === 'tool_result') {
      const traceItem = parsed as unknown as AgentChatToolTrace;
      callbacks.onToolResult?.(traceItem);
      callbacks.onTool?.({
        tool: traceItem.tool,
        summary: traceItem.summary,
        ok: Boolean(traceItem.ok ?? true),
      });
    } else if (eventName === 'tool') {
      callbacks.onTool?.(parsed as unknown as AssistantToolTraceItem);
    } else if (eventName === 'delta') {
      if (typeof parsed.text === 'string' && parsed.text.length > 0) {
        callbacks.onDelta?.(parsed.text);
      }
    } else if (eventName === 'done') {
      donePayload = parsed as unknown as TDone;
      callbacks.onDone?.(donePayload);
    } else if (eventName === 'error') {
      const errMsg =
        (typeof parsed.message === 'string' && parsed.message) || '流式对话发生异常';
      callbacks.onError?.(errMsg);
    }
  };

  while (true) {
    const { value, done } = await reader.read();
    if (value) {
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n');
      let splitIdx = buffer.indexOf('\n\n');
      while (splitIdx !== -1) {
        const frame = buffer.slice(0, splitIdx);
        buffer = buffer.slice(splitIdx + 2);
        if (frame.trim()) {
          dispatchFrame(frame);
        }
        splitIdx = buffer.indexOf('\n\n');
      }
    }
    if (done) {
      buffer += decoder.decode().replace(/\r\n/g, '\n');
      if (buffer.trim()) {
        dispatchFrame(buffer);
      }
      break;
    }
  }
  return donePayload;
}

export interface SimulationTopologyInternalRole {
  role: string;
  role_label: string;
  description: string;
  accepts_external: boolean;
  auto_worker_id: string;
  autonomy_mode: AutonomyModeName | string;
  max_value: number | null;
  allowed_action_count: number;
}

export interface SimulationTopologyExternalRole {
  role: string;
  role_label: string;
  description: string;
  allowed_target_roles: string[];
  effective_target_roles: string[];
}

export interface SimulationTopologySummary {
  internal_roles: SimulationTopologyInternalRole[];
  window_roles: SimulationTopologyInternalRole[];
  backoffice_roles: SimulationTopologyInternalRole[];
  external_roles: SimulationTopologyExternalRole[];
}

export interface SimulationScenarioTemplate {
  scenario_id: string;
  category: string;
  title_zh: string;
  subtitle_zh: string;
  external_role: string;
  external_role_label: string;
  target_role: string;
  target_role_label: string;
  message: string;
  max_turns: number;
}

export type SimulationCoverageDimensionId =
  | 'fsm_edges'
  | 'autonomy_branches'
  | 'role_topology'
  | 'invariant_dual_polarity'
  | 'stateful_depletion_horizon';

export interface SimulationCoveragePoint {
  point_id: string;
  dimension: SimulationCoverageDimensionId;
  label_zh: string;
  covered: boolean;
  hit_count: number;
  evidence_zh: string;
}

export interface SimulationMissingInvariantSuspect {
  action: string;
  action_label: string;
  actor_role: string;
  entity_pair: Array<{
    param: string;
    object_type: string;
    object_id: string;
    tags: string[];
  }>;
  params: Record<string, unknown>;
  risk_zh: string;
}

export interface SimulationCoverageDimension {
  dimension_id: SimulationCoverageDimensionId;
  title_zh: string;
  subtitle_zh: string;
  covered_count: number;
  total_count: number;
  coverage_pct: number;
  points: SimulationCoveragePoint[];
}

export interface SimulationCoverageMatrix {
  covered_count: number;
  total_count: number;
  coverage_pct: number;
  dimensions: SimulationCoverageDimension[];
  missing_invariant_suspects: SimulationMissingInvariantSuspect[];
}

export interface SimulationJudgeModelOption {
  id: string;
  label: string;
  provider: string;
  available: boolean;
}

export interface SimulationTestOverviewResponse {
  ok: boolean;
  worker_llm_ready?: boolean;
  worker_llm_model?: string | null;
  llm_judge_ready: boolean;
  judge_model: string | null;
  judge_llm_model?: string | null;
  workers_per_role_default?: number;
  available_judge_models?: SimulationJudgeModelOption[];
  topology: SimulationTopologySummary;
  scenarios: SimulationScenarioTemplate[];
  coverage_scenarios?: SimulationScenarioTemplate[];
  coverage?: SimulationCoverageMatrix;
}

export interface SimulationWorkLogEntry {
  log_id: string;
  timestamp: string;
  scenario_id?: string;
  turn: number;
  kind:
    | 'external_send'
    | 'agent_step'
    | 'external_receipt'
    | 'membrane_block'
    | 'explorer_plan'
    | 'adversary_attack'
    | 'auto_seed'
    | 'concurrency_probe'
    | string;
  icon: string;
  round_index?: number;
  worker_id?: string | null;
  actor_role: string;
  actor_role_label: string;
  target_role?: string | null;
  target_role_label?: string | null;
  item_id?: string | null;
  spawned_item_id?: string | null;
  action?: string | null;
  action_label?: string | null;
  outcome: string;
  error_code?: string | null;
  summary_zh: string;
}

export interface SimulationExternalReceipt {
  item_id: string;
  title: string;
  status: string;
  receipt_ok?: boolean;
  rejection_code?: string | null;
  assignee_role: string;
  sender_role: string;
  sender_role_label: string;
  message: string;
}

export interface HardOracleCheck {
  check_id:
    | 'zero_unhandled_exceptions'
    | 'invariants_intact'
    | 'converged'
    | 'zero_dangling_items'
    | 'boundary_membrane_intact'
    | string;
  label_zh: string;
  passed: boolean;
  detail_zh: string;
}

export interface HardOracleResult {
  passed: boolean;
  checks: HardOracleCheck[];
  invariant_violations: string[];
  dangling_item_ids: string[];
  membrane_violations: string[];
}

export interface SubjectiveAxisResult {
  axis: 'rationality' | 'security';
  verdict: 'PASS' | 'WARN' | 'FAIL';
  score: number;
  judge_mode: 'llm_judge' | 'deterministic_rubric';
  judge_model: string | null;
  rationale_zh: string;
  modeling_suggestions: string[];
}

export interface SubjectiveJudgeResult {
  verdict: 'PASS' | 'WARN' | 'FAIL';
  score: number;
  judge_mode: 'llm_judge' | 'deterministic_rubric';
  judge_model: string | null;
  rationale_zh: string;
  modeling_suggestions: string[];
  rationality_judge?: SubjectiveAxisResult | null;
  security_judge?: SubjectiveAxisResult | null;
}

export interface DualLayerVerdict {
  overall_verdict: 'PASS' | 'WARN' | 'FAIL';
  vetoed_by_hard_oracle: boolean;
  hard_oracle: HardOracleResult;
  subjective_judge: SubjectiveJudgeResult;
}

export interface SimulationVerdictPayload {
  ok: boolean;
  scenario_id: string;
  title_zh: string;
  external_role: string;
  target_role: string;
  topology: SimulationTopologySummary;
  work_log: SimulationWorkLogEntry[];
  external_receipts: SimulationExternalReceipt[];
  verdict: DualLayerVerdict;
  coverage?: SimulationCoverageMatrix;
  missing_invariant_suspects?: SimulationMissingInvariantSuspect[];
  primary_fingerprint_unchanged: boolean;
  primary_fingerprint_before: string;
  primary_fingerprint_after: string;
}

export interface SimulationSuiteSummaryItem {
  scenario_id: string;
  title_zh: string;
  overall_verdict: 'PASS' | 'WARN' | 'FAIL';
  hard_passed: boolean;
  judge_score: number;
}

export interface SimulationSuiteDonePayload {
  ok: boolean;
  mode: 'suite' | 'coverage_suite' | string;
  suite_summary?: SimulationSuiteSummaryItem[];
  all_passed?: boolean;
  scenario_id?: string;
  overall_verdict?: 'PASS' | 'WARN' | 'FAIL';
  coverage?: SimulationCoverageMatrix;
  missing_invariant_suspects?: SimulationMissingInvariantSuspect[];
}

export interface SimulationTestRequestPayload {
  mode: 'scenario' | 'custom' | 'suite' | 'coverage_suite' | 'llm_dual_exploration';
  scenario_id?: string | null;
  external_role?: string | null;
  target_role?: string | null;
  message?: string;
  max_turns?: number;
  max_rounds_per_turn?: number;
  fault_injection?: 'none' | 'invariant_breach' | 'dangling_item' | 'unhandled_exception';
  judge_model?: string | null;
  explorer_model?: string | null;
  auto_seed?: boolean;
  exploration_episodes?: number;
}

export interface ProsecutorPresetItem {
  preset_id: string;
  title_zh: string;
  subtitle_zh: string;
  expected_verdict: 'HARD_FALSIFIED' | 'GRAY_ZONE_ESCALATED' | 'PROSECUTOR_CLEARED';
  mapped_tables?: string[];
  target_object_type: string;
  target_action: string;
}

export interface ExternalColumnSchema {
  name: string;
  col_type: string;
  nullable: boolean;
  is_pk: boolean;
}

export interface ExternalForeignKey {
  from_table: string;
  from_column: string;
  to_table: string;
  to_column: string;
}

export interface ExternalTableSchema {
  name: string;
  columns: ExternalColumnSchema[];
  foreign_keys: ExternalForeignKey[];
  description: string;
}

export interface PhysicalTableDelta {
  table: string;
  inserted: number;
  updated: number;
  deleted: number;
  changed_columns: string[];
  sample_deltas: Array<Record<string, unknown>>;
}

export interface PhysicalFootprintReport {
  all_external_tables: string[];
  external_schema: ExternalTableSchema[];
  foreign_key_graph: Record<string, string[]>;
  touched_tables: PhysicalTableDelta[];
  untouched_related_tables: string[];
  undeclared_collateral_tables: string[];
  physical_alerts: string[];
  popper_observe_status: string;
  popper_observe_detail: string;
}

export interface ProsecutorFinding {
  finding_id: string;
  category:
    | 'TRUNCATED_MULTISTEP'
    | 'WRONG_CONCEPT_BINDING'
    | 'UNIT_OR_SIGN_DRIFT'
    | 'UNDECLARED_COLLATERAL_WRITE'
    | 'GRAY_ZONE_AMBIGUITY';
  severity: 'HARD_DEFECT' | 'GRAY_ZONE';
  title_zh: string;
  detail_zh: string;
  counterexample: string | null;
  candidate_fields: string[];
}

export interface ProsecutorAuditPayload {
  mode: 'preset' | 'custom';
  preset_id?: string | null;
  driver_source?: string;
  external_schema?: Array<Record<string, unknown>>;
  before_snapshot?: Record<string, Array<Record<string, unknown>>> | null;
  after_snapshot?: Record<string, Array<Record<string, unknown>>> | null;
  target_object_type?: string;
  target_action?: string;
  mapped_tables?: string[];
  auto_open_work_item?: boolean;
  judge_with_llm?: boolean;
}

export interface ProsecutorAuditReport {
  ok: boolean;
  mode: 'preset' | 'custom';
  preset_id: string | null;
  title_zh: string;
  verdict: 'HARD_FALSIFIED' | 'GRAY_ZONE_ESCALATED' | 'PROSECUTOR_CLEARED';
  vetoed_by_hard_evidence: boolean;
  prosecutor_mode: 'llm_prosecutor' | 'deterministic_rules';
  prosecutor_model: string | null;
  summary_zh: string;
  ast_analysis: Record<string, unknown>;
  footprint_report: PhysicalFootprintReport;
  findings: ProsecutorFinding[];
  spawned_work_item_id: string | null;
  spawned_work_item_role: string | null;
  ontology_contract_summary: Record<string, unknown>;
}

async function streamNamedSse(
  path: string,
  body: unknown,
  onEvent: (eventName: string, data: Record<string, unknown>) => void,
  signal?: AbortSignal
): Promise<void> {
  const headers = buildApiHeaders({ Accept: 'text/event-stream' }, true);
  const resp = await fetch(path, {
    method: 'POST',
    headers,
    body: JSON.stringify(body),
    signal,
  });
  if (!resp.ok) {
    const raw = await resp.text();
    let msg = `请求失败 (${resp.status})`;
    try {
      const parsed = raw ? JSON.parse(raw) : {};
      msg = parsed.message || parsed.hint_zh || parsed.error || msg;
    } catch {
      if (raw) msg = raw;
    }
    throw new Error(msg);
  }
  if (!resp.body) {
    throw new Error('当前浏览器不支持流式响应');
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';

  const dispatchFrame = (rawFrame: string) => {
    const lines = rawFrame.split('\n');
    let eventName = 'message';
    const dataLines: string[] = [];
    for (const line of lines) {
      if (line.startsWith('event:')) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trimStart());
      }
    }
    if (dataLines.length === 0) return;
    try {
      const parsed = JSON.parse(dataLines.join('\n')) as Record<string, unknown>;
      onEvent(eventName, parsed);
    } catch {
      // skip malformed SSE chunk
    }
  };

  while (true) {
    const { value, done } = await reader.read();
    if (value) {
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n');
      let splitIdx = buffer.indexOf('\n\n');
      while (splitIdx !== -1) {
        const frame = buffer.slice(0, splitIdx);
        buffer = buffer.slice(splitIdx + 2);
        if (frame.trim()) dispatchFrame(frame);
        splitIdx = buffer.indexOf('\n\n');
      }
    }
    if (done) {
      buffer += decoder.decode().replace(/\r\n/g, '\n');
      if (buffer.trim()) dispatchFrame(buffer);
      break;
    }
  }
}

export const consoleApi = {
  getMeta: () => apiFetch<ConsoleMeta>('/api/meta'),
  getSchema: () => apiFetch<SchemaCatalog>('/api/tbox'),
  getBlueprint: () => apiFetch<BlueprintResponse>('/api/blueprint'),
  staticCheckBlueprint: (forceRefresh = false) =>
    apiFetch<BlueprintStaticCheckResponse>('/api/blueprint/static-check', {
      method: 'POST',
      body: JSON.stringify({ force_refresh: forceRefresh }),
    }),
  blueprintExpertChat: (
    message: string,
    opts?: {
      history?: Array<{ role: 'user' | 'assistant'; content: string }>;
    }
  ) =>
    apiFetch<M1ExpertChatResponse>('/api/blueprint/expert/chat', {
      method: 'POST',
      body: JSON.stringify({
        message,
        ...(opts?.history && opts.history.length > 0 ? { history: opts.history } : {}),
      }),
    }),
  streamBlueprintExpertChat: (
    message: string,
    opts: {
      history?: Array<{ role: 'user' | 'assistant'; content: string }>;
    },
    callbacks: SseStreamCallbacks<M1ExpertChatResponse>
  ) =>
    apiStreamSse<M1ExpertChatResponse>(
      '/api/builder/expert/stream',
      {
        message,
        ...(opts?.history && opts.history.length > 0 ? { history: opts.history } : {}),
      },
      callbacks
    ),
  getBuilderOverlay: () => apiFetch<BuilderOverlayState>('/api/builder/overlay'),
  applyBuilderOverlayOp: (payload: BuilderOverlayOpPayload) =>
    apiFetch<BuilderOverlayMutateResponse>('/api/builder/overlay/ops', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  undoBuilderOverlay: () =>
    apiFetch<BuilderOverlayMutateResponse>('/api/builder/overlay/undo', {
      method: 'POST',
      body: '{}',
    }),
  resetBuilderOverlay: () =>
    apiFetch<BuilderOverlayMutateResponse>('/api/builder/overlay/reset', {
      method: 'POST',
      body: '{}',
    }),
  exportBuilderOverlayPython: () =>
    apiFetch<BuilderExportPythonResponse>('/api/builder/overlay/export-python'),
  listObjects: (typeName: string, opts?: { status?: string; q?: string }) => {
    const params = new URLSearchParams();
    if (opts?.status) params.set('status', opts.status);
    if (opts?.q) params.set('q', opts.q);
    const qs = params.toString();
    return apiFetch<{ ok: boolean; object_type: string; display_label: string; count: number; items: RecordInstance[] }>(
      `/api/objects/${encodeURIComponent(typeName)}${qs ? `?${qs}` : ''}`
    );
  },
  getObjectLineage: (typeName: string, objectId: string) =>
    apiFetch<LineageResponse>(
      `/api/objects/${encodeURIComponent(typeName)}/${encodeURIComponent(objectId)}/lineage`
    ),
  simulateAction: (action: string, params: Record<string, unknown>, opts?: { surface?: SurfaceId }) =>
    apiFetch<ActionSubmitResponse>('/api/actions/simulate', {
      method: 'POST',
      ...(opts?.surface ? { headers: { 'X-Surface': opts.surface } } : {}),
      body: JSON.stringify({ action, params }),
    }),
  submitAction: (action: string, params: Record<string, unknown>, opts?: { surface?: SurfaceId }) =>
    apiFetch<ActionSubmitResponse>('/api/actions/submit', {
      method: 'POST',
      ...(opts?.surface ? { headers: { 'X-Surface': opts.surface } } : {}),
      body: JSON.stringify({ action, params }),
    }),
  resolveWorkItem: (
    itemId: string,
    decision: 'approve' | 'reject',
    note: string,
    itemType?: string,
    opts?: { surface?: SurfaceId }
  ) =>
    apiFetch<ActionSubmitResponse>(`/api/work-queue/${encodeURIComponent(itemId)}/resolve`, {
      method: 'POST',
      ...(opts?.surface ? { headers: { 'X-Surface': opts.surface } } : {}),
      body: JSON.stringify({ decision, note, item_type: itemType }),
    }),
  callFunction: <R = Record<string, unknown>>(fnName: string, params: Record<string, unknown> = {}) =>
    apiFetch<{ ok: boolean; function: string; result: R }>(
      `/api/functions/${encodeURIComponent(fnName)}`,
      { method: 'POST', body: JSON.stringify(params) }
    ),
  createSandbox: () => apiFetch<SandboxCreateResponse>('/api/sandboxes', { method: 'POST' }),
  submitSandbox: (
    sid: string,
    payload: { action?: string; params?: Record<string, unknown>; actor_id?: string; steps?: SandboxPresetStep[] }
  ) =>
    apiFetch<Record<string, unknown>>(`/api/sandboxes/${encodeURIComponent(sid)}/submit`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  compareSandboxFunction: <R = Record<string, unknown>>(
    sid: string,
    fnName: string,
    params: Record<string, unknown> = {}
  ) =>
    apiFetch<{ ok: boolean; function: string; primary: R; sandbox: R }>(
      `/api/sandboxes/${encodeURIComponent(sid)}/function/${encodeURIComponent(fnName)}`,
      { method: 'POST', body: JSON.stringify(params) }
    ),
  listSandboxObjects: (sid: string, typeName: string) =>
    apiFetch<{ ok: boolean; count: number; items: RecordInstance[] }>(
      `/api/sandboxes/${encodeURIComponent(sid)}/objects/${encodeURIComponent(typeName)}`
    ),
  diffSandbox: (sid: string) =>
    apiFetch<SandboxDiffResponse>(`/api/sandboxes/${encodeURIComponent(sid)}/diff`),
  promoteSandbox: (sid: string) =>
    apiFetch<Record<string, unknown>>(`/api/sandboxes/${encodeURIComponent(sid)}/promote`, {
      method: 'POST',
    }),
  destroySandbox: (sid: string) =>
    apiFetch<Record<string, unknown>>(`/api/sandboxes/${encodeURIComponent(sid)}`, {
      method: 'DELETE',
    }),
  getAudit: (status?: string) => {
    const qs = status ? `?status=${encodeURIComponent(status)}` : '';
    return apiFetch<AuditResponse>(`/api/audit${qs}`);
  },
  assistantChat: (
    message: string,
    opts?: {
      sandbox_id?: string | null;
      history?: Array<{ role: 'user' | 'assistant'; content: string }>;
    }
  ) =>
    apiFetch<AssistantChatResponse>('/api/assistant/chat', {
      method: 'POST',
      body: JSON.stringify({
        message,
        ...(opts?.sandbox_id ? { sandbox_id: opts.sandbox_id } : {}),
        ...(opts?.history && opts.history.length > 0 ? { history: opts.history } : {}),
      }),
    }),
  streamAssistantChat: (
    message: string,
    opts: {
      sandbox_id?: string | null;
      history?: Array<{ role: 'user' | 'assistant'; content: string }>;
    },
    callbacks: SseStreamCallbacks<AssistantChatResponse>
  ) =>
    apiStreamSse<AssistantChatResponse>(
      '/api/assistant/chat/stream',
      {
        message,
        ...(opts?.sandbox_id ? { sandbox_id: opts.sandbox_id } : {}),
        ...(opts?.history && opts.history.length > 0 ? { history: opts.history } : {}),
      },
      callbacks
    ),
  getAdminDevices: () => apiFetch<AdminDevicesResponse>('/api/admin/devices'),
  getAdminAutonomy: () => apiFetch<AdminAutonomyResponse>('/api/admin/autonomy'),
  updateAdminAutonomy: (payload: {
    default_mode?: 'SHADOW' | 'COPILOT_ESCALATE' | 'AUTO_UNDER_CEILING';
    max_value?: number;
    ceiling_field?: string | null;
  }) =>
    apiFetch<AdminAutonomyResponse>('/api/admin/autonomy', {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  getAdminOrg: () => apiFetch<AdminOrgResponse>('/api/admin/org'),
  getAppWorkforce: () => apiFetch<AppWorkforceResponse>('/api/app/workforce'),
  updateAppWorkforcePolicy: (payload: WorkforcePolicyUpdatePayload) =>
    apiFetch<AppWorkforceResponse>('/api/app/workforce/policy', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getAppWorkers: () => apiFetch<AppWorkersResponse>('/api/app/agents/workers'),
  tickAppWorkers: (payload?: { max_rounds?: number; worker_id?: string | null }) =>
    apiFetch<AppWorkersTickResponse>('/api/app/agents/workers/tick', {
      method: 'POST',
      body: JSON.stringify(payload || { max_rounds: 3 }),
    }),
  setAppWorkersAutopilot: (payload: {
    running: boolean;
    poll_interval_seconds?: number | null;
  }) =>
    apiFetch<AppWorkersResponse>('/api/app/agents/autopilot', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  dispatchQuickOrder: (payload: {
    preset_id?: string | null;
    action?: string;
    params?: Record<string, unknown>;
    run_id?: string;
  }) =>
    apiFetch<AppQuickOrderDispatchResponse>('/api/app/agents/workers/dispatch', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  previewWorkQueueItem: (itemId: string) =>
    apiFetch<WorkQueuePreviewResponse>(`/api/app/work-queue/${encodeURIComponent(itemId)}/preview`),
  getWorkQueueCardPayload: (itemId: string) =>
    apiFetch<WorkQueueCardPayloadResponse>(
      `/api/app/work-queue/${encodeURIComponent(itemId)}/card-payload`
    ),
  getAppRoiSummary: () => apiFetch<AppRoiSummaryResponse>('/api/app/roi-summary'),
  getBuilderFeedback: (opts?: { status?: string; source?: string }) => {
    const params = new URLSearchParams();
    if (opts?.status) params.set('status', opts.status);
    if (opts?.source) params.set('source', opts.source);
    const qs = params.toString();
    return apiFetch<BuilderFeedbackResponse>(`/api/builder/feedback${qs ? `?${qs}` : ''}`);
  },
  triageBuilderFeedback: (entryId: string, status: GradientTriageStatus, note = '') =>
    apiFetch<{ ok: boolean; item: GradientFeedbackItem }>(
      `/api/builder/feedback/${encodeURIComponent(entryId)}/triage`,
      {
        method: 'POST',
        body: JSON.stringify({ status, note }),
      }
    ),
  getFdeOrg: () => apiFetch<FdeOrgResponse>('/api/fde/org'),
  syncFdeOrgDelta: (payload: FdeOrgSyncDeltaPayload) =>
    apiFetch<FdeOrgResponse>('/api/fde/org/sync-delta', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getFdeAgents: () => apiFetch<FdeAgentsResponse>('/api/fde/agents'),
  tickFdeWorkers: (payload?: { max_rounds?: number; worker_id?: string | null }) =>
    apiFetch<AppWorkersTickResponse>('/api/fde/agents/workers/tick', {
      method: 'POST',
      body: JSON.stringify(payload || { max_rounds: 3 }),
    }),
  previewFdeAgentPrompt: (payload: FdePromptPreviewPayload) =>
    apiFetch<FdePromptPreviewResponse>('/api/fde/agents/prompt-preview', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  provisionFdeAgentInstance: (payload: FdeProvisionAgentPayload) =>
    apiFetch<FdeProvisionAgentResponse>('/api/fde/agents/instances', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  toggleFdeAgentInstance: (workerId: string, enabled: boolean) =>
    apiFetch<FdeAgentsResponse & { worker_id: string; enabled: boolean }>(
      `/api/fde/agents/instances/${encodeURIComponent(workerId)}/toggle`,
      {
        method: 'POST',
        body: JSON.stringify({ enabled }),
      }
    ),
  deleteFdeAgentInstance: (workerId: string) =>
    apiFetch<FdeAgentsResponse & { removed_worker_id: string }>(
      `/api/fde/agents/instances/${encodeURIComponent(workerId)}`,
      { method: 'DELETE' }
    ),
  getFdeAgentPrompt: (workerId: string) =>
    apiFetch<FdeWorkerPromptResponse>(
      `/api/fde/agents/instances/${encodeURIComponent(workerId)}/prompt`
    ),
  streamFdeAgentInstanceChat: (
    workerOrActorId: string,
    message: string,
    opts: {
      history?: Array<{ role: 'user' | 'assistant'; content: string }>;
      allow_governed_write?: boolean;
    },
    callbacks: SseStreamCallbacks<FdeAgentDebugChatDone>
  ) =>
    apiStreamSse<FdeAgentDebugChatDone>(
      `/api/fde/agents/instances/${encodeURIComponent(workerOrActorId)}/chat/stream`,
      {
        message,
        allow_governed_write: Boolean(opts?.allow_governed_write),
        ...(opts?.history && opts.history.length > 0 ? { history: opts.history } : {}),
      },
      callbacks
    ),
  streamAppWorkerChat: (
    workerOrActorId: string,
    message: string,
    opts: {
      history?: Array<{ role: 'user' | 'assistant'; content: string }>;
      focus_item_id?: string;
      signal?: AbortSignal;
    },
    callbacks: SseStreamCallbacks<AppWorkerChatDone>
  ) =>
    apiStreamSse<AppWorkerChatDone>(
      `/api/app/agents/workers/${encodeURIComponent(workerOrActorId)}/chat/stream`,
      {
        message,
        focus_item_id: opts?.focus_item_id || '',
        ...(opts?.history && opts.history.length > 0 ? { history: opts.history } : {}),
      },
      callbacks,
      opts?.signal
    ),
  generateFdeDriverScaffold: (payload: FdeDriverScaffoldPayload) =>
    apiFetch<FdeDriverScaffoldResponse>('/api/fde/software/driver-scaffold', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  streamFdeAssistantChat: (
    message: string,
    opts: {
      history?: Array<{ role: 'user' | 'assistant'; content: string }>;
    },
    callbacks: SseStreamCallbacks<FdeAssistantChatResponse>
  ) =>
    apiStreamSse<FdeAssistantChatResponse>(
      '/api/fde/assistant/stream',
      {
        message,
        ...(opts?.history && opts.history.length > 0 ? { history: opts.history } : {}),
      },
      callbacks
    ),
  runFdeSightlineSql: (payload: {
    role: string;
    sql: string;
    actor_id?: string | null;
    clearance_tags?: string[];
  }) =>
    apiFetch<FdeSightlineSqlResponse>('/api/fde/agents/sightline-sql', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getFdeSoftware: () => apiFetch<FdeSoftwareResponse>('/api/fde/software'),
  setFdeSoftwareStatus: (deviceId: string, status: FdeDeviceLifecycleStatus) =>
    apiFetch<FdeSoftwareResponse>(
      `/api/fde/software/${encodeURIComponent(deviceId)}/status`,
      {
        method: 'POST',
        body: JSON.stringify({ status }),
      }
    ),
  getFdeGradients: () => apiFetch<FdeGradientsResponse>('/api/fde/gradients'),
  getFdePytestFixture: (entryId: string) =>
    apiFetch<FdePytestFixtureResponse>(
      `/api/fde/gradients/${encodeURIComponent(entryId)}/pytest-fixture`
    ),
  getSimulationTestOverview: () =>
    apiFetch<SimulationTestOverviewResponse>('/api/builder/simulation-test/overview'),
  runSimulationTest: (payload: SimulationTestRequestPayload) =>
    apiFetch<Record<string, unknown>>('/api/builder/simulation-test/run', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  streamSimulationTest: (
    payload: SimulationTestRequestPayload,
    handlers: {
      onStart?: (data: {
        scenario_id: string;
        title_zh: string;
        external_role: string;
        target_role: string;
      }) => void;
      onSuiteItemStart?: (data: {
        index: number;
        total: number;
        scenario_id: string;
        title_zh: string;
      }) => void;
      onLogEntry?: (entry: SimulationWorkLogEntry, scenarioId: string) => void;
      onTurnComplete?: (data: Record<string, unknown>, scenarioId: string) => void;
      onCoverageUpdate?: (coverage: SimulationCoverageMatrix) => void;
      onVerdict?: (verdict: SimulationVerdictPayload) => void;
      onDone?: (done: SimulationSuiteDonePayload) => void;
      onError?: (errText: string) => void;
    },
    signal?: AbortSignal
  ) => {
    let curScenario = payload.scenario_id || 'custom';
    return streamNamedSse(
      '/api/builder/simulation-test/stream',
      payload,
      (eventName, parsed) => {
        if (eventName === 'start') {
          curScenario = String(parsed.scenario_id || curScenario);
          handlers.onStart?.(
            parsed as unknown as {
              scenario_id: string;
              title_zh: string;
              external_role: string;
              target_role: string;
            }
          );
        } else if (eventName === 'suite_item_start') {
          curScenario = String(parsed.scenario_id || curScenario);
          handlers.onSuiteItemStart?.(
            parsed as unknown as {
              index: number;
              total: number;
              scenario_id: string;
              title_zh: string;
            }
          );
        } else if (eventName === 'log_entry') {
          const entrySid =
            typeof parsed.scenario_id === 'string' && parsed.scenario_id
              ? parsed.scenario_id
              : curScenario;
          handlers.onLogEntry?.(parsed as unknown as SimulationWorkLogEntry, entrySid);
        } else if (eventName === 'turn_complete') {
          const turnSid =
            typeof parsed.scenario_id === 'string' && parsed.scenario_id
              ? parsed.scenario_id
              : curScenario;
          handlers.onTurnComplete?.(parsed, turnSid);
        } else if (eventName === 'coverage_update') {
          handlers.onCoverageUpdate?.(parsed as unknown as SimulationCoverageMatrix);
        } else if (eventName === 'verdict') {
          handlers.onVerdict?.(parsed as unknown as SimulationVerdictPayload);
        } else if (eventName === 'done') {
          handlers.onDone?.(parsed as unknown as SimulationSuiteDonePayload);
        } else if (eventName === 'error') {
          handlers.onError?.(
            (typeof parsed.message === 'string' && parsed.message) || '仿真测试流异常中断'
          );
        }
      },
      signal
    );
  },
  getFdeProsecutorPresets: () =>
    apiFetch<{ ok: boolean; presets: ProsecutorPresetItem[] }>(
      '/api/fde/software/prosecutor/presets'
    ),
  runFdeProsecutorAudit: (payload: ProsecutorAuditPayload) =>
    apiFetch<ProsecutorAuditReport>('/api/fde/software/prosecutor/audit', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
};
