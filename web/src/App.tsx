import React, { useCallback, useEffect, useState } from 'react';
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import {
  ConsoleMeta,
  SchemaCatalog,
  SurfaceId,
  consoleApi,
  getActiveActorId,
  setActiveActorId,
} from './api/client';
import { ShellLayout } from './shell/ShellLayout';
import { CockpitPage } from './shell/pages/CockpitPage';
import { BlueprintPage } from './shell/pages/BlueprintPage';
import { SandboxPage } from './shell/pages/SandboxPage';
import { AuditPage } from './shell/pages/AuditPage';
import { AdminPage } from './shell/pages/AdminPage';
import { DynamicObjectDrawer } from './shell/components/DynamicObjectDrawer';
import { AssistantDrawer } from './shell/components/AssistantDrawer';
import { OntologyExpertDrawer } from './shell/components/blueprint/OntologyExpertDrawer';
import { AutoObjectView } from './primitives/AutoObjectView';
import { CustomerShell } from './shells/CustomerShell';
import { BuilderShell } from './shells/BuilderShell';
import { FdeShell } from './shells/FdeShell';
import { SurfacePortalPage } from './shells/SurfacePortalPage';
import { DomainViewPack, resolveActivePack } from './shell/packRegistry';
import { registerEnterprisePack } from './packs/enterprise';

registerEnterprisePack();

function sanitizeCustomerTitle(raw: string | undefined, fallback: string): string {
  const txt = String(raw || '').trim();
  if (
    !txt ||
    /(OpenOntology|Ontology|本体|M0|M1|M2|TBox|ABox|Overlay|不变量|状态机|沙盘内核|耦合模式|模型蓝图)/i.test(
      txt
    )
  ) {
    return fallback;
  }
  return txt;
}

const AppShell: React.FC = () => {
  const location = useLocation();
  const [meta, setMeta] = useState<ConsoleMeta | null>(null);
  const [schema, setSchema] = useState<SchemaCatalog | null>(null);
  const [activePack, setActivePack] = useState<DomainViewPack | null>(null);
  const [refreshTick, setRefreshTick] = useState(0);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [drawerTarget, setDrawerTarget] = useState<{
    entityType: string;
    recordId: string;
  } | null>(null);
  const [drawerHistory, setDrawerHistory] = useState<
    Array<{ entityType: string; recordId: string }>
  >([]);
  const [assistantOpen, setAssistantOpen] = useState(false);
  const [expertOpen, setExpertOpen] = useState(false);
  const [pendingPresetId, setPendingPresetId] = useState<string | null>(null);
  const [pendingSandboxId, setPendingSandboxId] = useState<string | null>(null);
  const [activeSandboxId, setActiveSandboxId] = useState<string | null>(null);
  const [sandboxSyncTick, setSandboxSyncTick] = useState(0);
  const consumePendingPreset = useCallback(() => setPendingPresetId(null), []);
  const consumePendingSandbox = useCallback(() => setPendingSandboxId(null), []);
  const handleAssistantSandboxUpdated = useCallback((sid: string) => {
    if (sid) {
      setActiveSandboxId(sid);
      setSandboxSyncTick((t) => t + 1);
    }
  }, []);

  const isCustomerRoute =
    location.pathname === '/app' || location.pathname.startsWith('/app/');
  const isModelRoute =
    location.pathname.startsWith('/blueprint') ||
    location.pathname.startsWith('/builder/model');

  useEffect(() => {
    if (isModelRoute) {
      setAssistantOpen(false);
    } else {
      setExpertOpen(false);
    }
  }, [isModelRoute]);

  const loadBootstrap = useCallback(async () => {
    try {
      setLoadError(null);
      let m: ConsoleMeta;
      try {
        m = await consoleApi.getMeta();
      } catch (err) {
        if (getActiveActorId()) {
          setActiveActorId(null);
          m = await consoleApi.getMeta();
        } else {
          throw err;
        }
      }
      if (m.demo_actor_switch && m.actor?.actor_id) {
        setActiveActorId(m.actor.actor_id);
      }
      const s = await consoleApi.getSchema();
      const pack = resolveActivePack(m, s);
      const isAppOnly =
        Array.isArray(m.enabled_surfaces) &&
        m.enabled_surfaces.length === 1 &&
        m.enabled_surfaces[0] === 'app';
      const onCustomerPath =
        window.location.pathname === '/app' || window.location.pathname.startsWith('/app/');
      document.title =
        isAppOnly || onCustomerPath
          ? sanitizeCustomerTitle(
              m.app_title,
              pack ? '企业智能运营工作台' : '智能协同运行工作台'
            )
          : m.app_title || 'OpenOntology Digital Twin Console';
      setMeta(m);
      setSchema(s);
      setActivePack(pack);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : '控制台数据初始化失败');
    }
  }, []);

  useEffect(() => {
    loadBootstrap();
  }, [loadBootstrap]);

  const handleRefresh = useCallback(() => {
    setRefreshTick((t) => t + 1);
    loadBootstrap();
  }, [loadBootstrap]);

  const handleSwitchActor = useCallback(
    async (actorId: string) => {
      setActiveActorId(actorId);
      setDrawerTarget(null);
      setDrawerHistory([]);
      setAssistantOpen(false);
      setExpertOpen(false);
      setPendingPresetId(null);
      setPendingSandboxId(null);
      setActiveSandboxId(null);
      await loadBootstrap();
      setRefreshTick((t) => t + 1);
    },
    [loadBootstrap]
  );

  const openRootObject = useCallback((entityType: string, recordId: string) => {
    setDrawerHistory([]);
    setDrawerTarget({ entityType, recordId });
  }, []);

  const pushObjectDrilldown = useCallback(
    (entityType: string, recordId: string) => {
      if (drawerTarget) {
        if (drawerTarget.entityType === entityType && drawerTarget.recordId === recordId) return;
        setDrawerHistory((prev) => [...prev.slice(-9), drawerTarget]);
      }
      setDrawerTarget({ entityType, recordId });
    },
    [drawerTarget]
  );

  const popDrawerHistory = useCallback(() => {
    setDrawerHistory((prev) => {
      if (prev.length === 0) return prev;
      const last = prev[prev.length - 1];
      setDrawerTarget(last);
      return prev.slice(0, -1);
    });
  }, []);

  if (loadError) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#F6F8FB] p-6">
        <div className="max-w-md rounded-2xl border border-rose-200 bg-white p-6 text-center shadow-sm">
          <h2 className="text-base font-bold text-rose-700">无法连接运营台服务</h2>
          <p className="mt-2 text-xs text-slate-600">{loadError}</p>
          <button
            type="button"
            onClick={loadBootstrap}
            className="mt-4 rounded-lg bg-[#0F172A] px-4 py-2 text-xs font-semibold text-white"
          >
            重新连接
          </button>
        </div>
      </div>
    );
  }

  if (!meta || !schema) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#F6F8FB] text-sm text-slate-500">
        正在加载运营工作台...
      </div>
    );
  }

  const enabledSurfaces: SurfaceId[] =
    meta.enabled_surfaces && meta.enabled_surfaces.length > 0
      ? meta.enabled_surfaces
      : ['app', 'builder', 'fde'];
  const hasApp = enabledSurfaces.includes('app');
  const hasBuilder = enabledSurfaces.includes('builder');
  const hasFde = enabledSurfaces.includes('fde');
  const allThreeEnabled = hasApp && hasBuilder && hasFde;
  const onlyAppEnabled = enabledSurfaces.length === 1 && enabledSurfaces[0] === 'app';

  const fallbackPath = onlyAppEnabled
    ? '/app/inbox'
    : hasApp && !hasBuilder && !hasFde
    ? '/app/inbox'
    : hasBuilder
    ? '/builder/model'
    : hasFde
    ? '/fde/devices'
    : '/app/inbox';

  const customerBrandTitle = sanitizeCustomerTitle(
    meta.app_title,
    activePack ? '企业智能运营工作台' : '智能协同运行工作台'
  );
  const customerBrandSubtitle = sanitizeCustomerTitle(
    meta.app_subtitle,
    activePack
      ? '全岗位业务协同 · 实时审批与风控记账中心'
      : '全岗位协同 · 实时运行与护栏审计中心'
  );

  const legacyShellContent = (
    <ShellLayout
      meta={meta}
      pack={activePack}
      onSwitchActor={handleSwitchActor}
      onOpenAssistant={() => setAssistantOpen(true)}
      onOpenOntologyExpert={() => setExpertOpen(true)}
    >
      <Routes>
        <Route
          path="/legacy"
          element={
            <CockpitPage
              key={meta.actor.actor_id}
              meta={meta}
              schema={schema}
              pack={activePack}
              refreshTick={refreshTick}
              onRefresh={handleRefresh}
              onInspectObject={openRootObject}
            />
          }
        />
        <Route
          path="/blueprint"
          element={
            <BlueprintPage
              key={meta.actor.actor_id}
              meta={meta}
              pack={activePack}
              refreshTick={refreshTick}
              onModelMutated={handleRefresh}
            />
          }
        />
        <Route
          path="/sandbox"
          element={
            <SandboxPage
              key={meta.actor.actor_id}
              meta={meta}
              schema={schema}
              pack={activePack}
              activeSandboxId={activeSandboxId}
              sandboxSyncTick={sandboxSyncTick}
              onActiveSandboxChange={setActiveSandboxId}
              pendingPresetId={pendingPresetId}
              onConsumePendingPreset={consumePendingPreset}
              pendingSandboxId={pendingSandboxId}
              onConsumePendingSandbox={consumePendingSandbox}
              onPromotedToPrimary={handleRefresh}
            />
          }
        />
        <Route
          path="/audit"
          element={
            <AuditPage
              key={meta.actor.actor_id}
              meta={meta}
              pack={activePack}
              refreshTick={refreshTick}
              onInspectObject={openRootObject}
            />
          }
        />
        <Route
          path="/admin"
          element={
            <AdminPage
              key={meta.actor.actor_id}
              meta={meta}
              schema={schema}
              onPolicyUpdated={handleRefresh}
            />
          }
        />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </ShellLayout>
  );

  return (
    <>
      <Routes>
        <Route
          path="/app/*"
          element={
            hasApp ? (
              <CustomerShell
                meta={meta}
                schema={schema}
                pack={activePack}
                brandTitle={customerBrandTitle}
                brandSubtitle={customerBrandSubtitle}
                enabledSurfaces={enabledSurfaces}
                refreshTick={refreshTick}
                onRefresh={handleRefresh}
                onSwitchActor={handleSwitchActor}
                onOpenAssistant={() => setAssistantOpen(true)}
                onInspectObject={openRootObject}
              />
            ) : (
              <Navigate to={fallbackPath} replace />
            )
          }
        />
        <Route
          path="/builder/*"
          element={
            hasBuilder ? (
              <BuilderShell
                meta={meta}
                schema={schema}
                pack={activePack}
                enabledSurfaces={enabledSurfaces}
                refreshTick={refreshTick}
                activeSandboxId={activeSandboxId}
                sandboxSyncTick={sandboxSyncTick}
                pendingPresetId={pendingPresetId}
                pendingSandboxId={pendingSandboxId}
                onActiveSandboxChange={setActiveSandboxId}
                onConsumePendingPreset={consumePendingPreset}
                onConsumePendingSandbox={consumePendingSandbox}
                onPromotedToPrimary={handleRefresh}
                onModelMutated={handleRefresh}
                onSwitchActor={handleSwitchActor}
                onOpenOntologyExpert={() => setExpertOpen(true)}
                onOpenAssistant={() => setAssistantOpen(true)}
                onInspectObject={openRootObject}
              />
            ) : (
              <Navigate to={fallbackPath} replace />
            )
          }
        />
        <Route
          path="/fde/*"
          element={
            hasFde ? (
              <FdeShell
                meta={meta}
                schema={schema}
                enabledSurfaces={enabledSurfaces}
                onRefresh={handleRefresh}
                onSwitchActor={handleSwitchActor}
              />
            ) : (
              <Navigate to={fallbackPath} replace />
            )
          }
        />
        <Route
          path="/"
          element={
            onlyAppEnabled ? (
              <Navigate to="/app/inbox" replace />
            ) : (
              <SurfacePortalPage
                meta={meta}
                schema={schema}
                enabledSurfaces={enabledSurfaces}
              />
            )
          }
        />
        <Route
          path="/*"
          element={
            onlyAppEnabled ? (
              <Navigate to="/app/inbox" replace />
            ) : allThreeEnabled ? (
              legacyShellContent
            ) : (
              <Navigate to={fallbackPath} replace />
            )
          }
        />
      </Routes>

      {isCustomerRoute || onlyAppEnabled ? (
        drawerTarget && (
          <AutoObjectView
            meta={meta}
            schema={schema}
            entityType={drawerTarget.entityType}
            recordId={drawerTarget.recordId}
            variant="drawer"
            canGoBack={drawerHistory.length > 0}
            onBack={popDrawerHistory}
            onClose={() => {
              setDrawerTarget(null);
              setDrawerHistory([]);
            }}
            onSelectObject={pushObjectDrilldown}
          />
        )
      ) : (
        <DynamicObjectDrawer
          meta={meta}
          schema={schema}
          pack={activePack}
          target={drawerTarget}
          canGoBack={drawerHistory.length > 0}
          onBack={popDrawerHistory}
          onClose={() => {
            setDrawerTarget(null);
            setDrawerHistory([]);
          }}
          onSelectObject={pushObjectDrilldown}
        />
      )}

      <AssistantDrawer
        key={`m0-${meta.actor.actor_id}`}
        open={assistantOpen}
        meta={meta}
        activeSandboxId={activeSandboxId}
        onClose={() => setAssistantOpen(false)}
        onInspectObject={openRootObject}
        onSelectSandboxPreset={(pid) => setPendingPresetId(pid)}
        onOpenSandboxSession={(sid) => {
          setPendingPresetId(null);
          setPendingSandboxId(sid);
        }}
        onSandboxUpdated={handleAssistantSandboxUpdated}
      />

      {hasBuilder && (
        <OntologyExpertDrawer
          key={`m1-${meta.actor.actor_id}`}
          open={expertOpen}
          meta={meta}
          onClose={() => setExpertOpen(false)}
          onModelMutated={handleRefresh}
        />
      )}
    </>
  );
};

export const App: React.FC = () => (
  <BrowserRouter>
    <AppShell />
  </BrowserRouter>
);

export default App;
