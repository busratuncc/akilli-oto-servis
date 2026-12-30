import { lazy, Suspense, useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { CheckCircle2, Info, Languages, LogOut, Moon, RefreshCw, Server, Sun, X } from "lucide-react";
import { Link, Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";

import { api, ApiError } from "./api";
import { canOpenPage } from "./access";
import { Sidebar } from "./components/Sidebar";
import { WorkshopNotifications } from "./components/PartReadyNotifications";
import { useI18n } from "./i18n";
import { sendToMobilePanel } from "./mobilePanel";
import { testCardPaymentsEnabled } from "./releaseConfig";
import { AccountInformationPage } from "./pages/AccountInformationPage";
import { AssistantPage } from "./pages/AssistantPage";
import { DashboardPage } from "./pages/DashboardPage";
import { LoginPage } from "./pages/LoginPage";
import { AccessChoicePage } from "./pages/AccessChoicePage";
import { FinancePage } from "./pages/FinancePage";
import { CardPaymentPage } from "./pages/CardPaymentPage";
import { InventoryPage } from "./pages/InventoryPage";
import { TestBank3DPage } from "./pages/TestBank3DPage";
import { SettingsPage } from "./pages/SettingsPage";
import { TeamJoinPage, TeamPage } from "./pages/TeamPage";
import type { IntakeDraft } from "./pages/WorkOrdersPage";
import { WorkOrdersPage } from "./pages/WorkOrdersPage";
import { useTheme } from "./theme";
import type { AuthUser, DashboardSummary, NoticeDetail, NoticeTone, Notify, Vehicle, WorkOrder } from "./types";

const AppointmentsPage = lazy(() => import("./pages/AppointmentsPage").then((module) => ({ default: module.AppointmentsPage })));
const VehiclesPage = lazy(() => import("./pages/VehiclesPage").then((module) => ({ default: module.VehiclesPage })));
const VehicleHistoryPage = lazy(() => import("./pages/VehicleHistoryPage").then((module) => ({ default: module.VehicleHistoryPage })));
const WorkshopQueuePage = lazy(() => import("./pages/WorkshopQueuePage").then((module) => ({ default: module.WorkshopQueuePage })));
const DeliveryPlanPage = lazy(() => import("./pages/DeliveryPlanPage"));
const WorkOrderHandoverPage = lazy(() => import("./pages/WorkOrderHandoverPage"));
const AnalyticsPage = lazy(() => import("./pages/AnalyticsPage").then((module) => ({ default: module.AnalyticsPage })));
const QualityPage = lazy(() => import("./pages/QualityPage"));
const TechniciansPage = lazy(() => import("./pages/TechniciansPage").then((module) => ({ default: module.TechniciansPage })));
const InspectionsPage = lazy(() => import("./pages/InspectionsPage").then((module) => ({ default: module.InspectionsPage })));
const EstimatesPage = lazy(() => import("./pages/EstimatesPage").then((module) => ({ default: module.EstimatesPage })));
const EstimateApprovalPage = lazy(() => import("./pages/EstimateApprovalPage").then((module) => ({ default: module.EstimateApprovalPage })));
const ServiceTrackingPage = lazy(() => import("./pages/ServiceTrackingPage"));
const DailyCollectionsPage = lazy(() => import("./pages/DailyCollectionsPage"));
const CustomerPortalPage = lazy(() => import("./pages/CustomerPortalPage"));

type NoticeDetailView = number | "all";

function focusNoticePage(list: HTMLDivElement, items: HTMLLIElement[], direction: -1 | 1) {
  list.scrollTop += direction * list.clientHeight;
  const top = list.getBoundingClientRect().top + list.clientTop;
  const bottom = top + list.clientHeight;
  const visible = items.map((item) => ({ item, bounds: item.getBoundingClientRect() }))
    .filter(({ bounds }) => bounds.bottom > top && bounds.top < bottom);
  const atEnd = list.scrollTop + list.clientHeight >= list.scrollHeight - 1;
  const target = direction > 0 && atEnd
    ? visible.at(-1)
    : visible.find(({ bounds }) => bounds.top >= top && bounds.bottom <= bottom) ?? visible[0];
  target?.item.focus({ preventScroll: true });
}

const PAGE_TITLE_KEYS: Record<string, string> = {
  "/": "nav.dashboard",
  "/vehicles": "nav.vehicles",
  "/work-orders": "nav.orders",
  "/workshop-queue": "queue.title",
  "/appointments": "nav.appointments",
  "/technicians": "nav.technicians",
  "/analytics": "nav.analytics",
  "/quality": "quality.title",
  "/inspections": "nav.inspections",
  "/estimates": "nav.estimates",
  "/inventory": "nav.inventory",
  "/finance": "nav.finance",
  "/finance/daily-collections": "collections.title",
  "/assistant": "nav.assistant",
  "/settings": "nav.settings",
  "/team": "team.title",
  "/team/join": "team.join",
};

function WorkshopApp() {
  const location = useLocation();
  const navigate = useNavigate();
  const { language, setLanguage, t } = useI18n();
  const { theme, toggleTheme } = useTheme();
  const [user, setUser] = useState<AuthUser | null>(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [vehicles, setVehicles] = useState<Vehicle[]>([]);
  const [orders, setOrders] = useState<WorkOrder[]>([]);
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [healthy, setHealthy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<{ message: string; tone: NoticeTone; details?: NoticeDetail[] } | null>(null);
  const [openNoticeDetail, setOpenNoticeDetail] = useState<NoticeDetailView | null>(null);
  const noticeListRef = useRef<HTMLDivElement>(null);
  const noticeListTriggerRef = useRef<HTMLButtonElement>(null);
  const noticeDetailId = useId();
  const showAllNoticeDetails = openNoticeDetail === "all";
  const noticeDetailButtons: { view: NoticeDetailView; label: string }[] =
    notice?.details?.map(({ label }, index) => ({ view: index, label })) ?? [];
  if (noticeDetailButtons.length > 1) {
    noticeDetailButtons.push({ view: "all", label: t(showAllNoticeDetails ? "common.hideAll" : "common.showAll") });
  }
  const visibleNoticeDetails = notice?.details?.filter((_, index) => showAllNoticeDetails || openNoticeDetail === index) ?? [];
  const noticeDetailsExpanded = visibleNoticeDetails.length > 0;
  const [error, setError] = useState("");
  const [intakeDraft, setIntakeDraft] = useState<IntakeDraft | null>(null);

  const notify = useCallback<Notify>((message, tone = "success", details) => {
    setOpenNoticeDetail(null);
    setNotice({ message, tone, details });
  }, []);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const [vehicleData, orderData, dashboardData, health] = await Promise.all([
        api.listVehicles(),
        api.listWorkOrders(),
        api.dashboard(),
        api.health(),
      ]);
      setVehicles(vehicleData);
      setOrders(orderData);
      setSummary(dashboardData);
      setHealthy(health.status === "ok");
      setError("");
    } catch (requestError) {
      setHealthy(false);
      if (requestError instanceof ApiError && requestError.status === 401) {
        setUser(null);
      } else {
        setError(requestError instanceof Error ? requestError.message : t("common.connectionError"));
      }
    } finally {
      setLoading(false);
    }
  }, [t]);

  useEffect(() => {
    let active = true;
    void api.me()
      .then((result) => {
        if (!active) return;
        setUser(result.user);
        setLanguage(result.user.preferred_language);
      })
      .catch(() => {
        if (active) setUser(null);
      })
      .finally(() => {
        if (active) setAuthLoading(false);
      });
    return () => { active = false; };
  }, [setLanguage]);

  useEffect(() => {
    if (user) void refresh();
  }, [refresh, user?.id, user?.role]);

  useEffect(() => {
    if (!notice || notice.details) return;
    const timeout = window.setTimeout(() => setNotice(null), 4000);
    return () => window.clearTimeout(timeout);
  }, [notice]);

  useEffect(() => {
    setNotice((current) => current?.details ? null : current);
  }, [location.pathname, user?.id, user?.workshop_id]);

  useLayoutEffect(() => {
    if (noticeDetailsExpanded) noticeListRef.current?.focus({ preventScroll: true });
  }, [openNoticeDetail, noticeDetailsExpanded]);

  useEffect(() => {
    if (!noticeDetailsExpanded) return;
    function closeNoticeDetails(event: KeyboardEvent) {
      if (event.key !== "Escape" || event.defaultPrevented || event.isComposing || document.querySelector("dialog:modal")) return;
      event.preventDefault();
      setOpenNoticeDetail(null);
      noticeListTriggerRef.current?.focus({ preventScroll: true });
    }
    window.addEventListener("keydown", closeNoticeDetails);
    return () => window.removeEventListener("keydown", closeNoticeDetails);
  }, [noticeDetailsExpanded]);

  const vehicleMap = useMemo(
    () => new Map(vehicles.map((vehicle) => [vehicle.id, vehicle])),
    [vehicles],
  );

  const consumeDraft = useCallback(() => setIntakeDraft(null), []);

  function moveNoticeListFocus(event: ReactKeyboardEvent<HTMLDivElement>) {
    if (event.defaultPrevented || event.nativeEvent.isComposing || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    const { key, currentTarget } = event;
    const isPageKey = key === "PageUp" || key === "PageDown";
    if (isPageKey) event.preventDefault();
    if (!isPageKey && key !== "ArrowDown" && key !== "ArrowUp" && key !== "Home" && key !== "End") return;

    const items = Array.from(currentTarget.querySelectorAll<HTMLLIElement>("li[tabindex]"));
    if (items.length === 0) return;
    if (isPageKey) {
      focusNoticePage(currentTarget, items, key === "PageDown" ? 1 : -1);
      return;
    }
    event.preventDefault();

    const currentIndex = items.findIndex((item) => item === document.activeElement);
    const lastIndex = items.length - 1;
    let nextIndex: number;
    switch (key) {
      case "Home": nextIndex = 0; break;
      case "End": nextIndex = lastIndex; break;
      case "ArrowDown": nextIndex = Math.min(currentIndex + 1, lastIndex); break;
      case "ArrowUp": nextIndex = currentIndex < 0 ? lastIndex : Math.max(currentIndex - 1, 0); break;
    }
    const nextItem = items[nextIndex];
    nextItem.focus({ preventScroll: true });
    nextItem.scrollIntoView({ block: "nearest", inline: "nearest" });
  }

  function useAssistantDraft(draft: IntakeDraft) {
    setIntakeDraft(draft);
    navigate("/work-orders");
  }

  async function changeLanguage(next: "tr" | "en") {
    setLanguage(next);
    if (!user) return;
    try {
      const result = await api.updatePreferences(next);
      setUser(result.user);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t("common.connectionError"));
    }
  }

  async function logout() {
    try {
      await api.logout();
    } finally {
      sendToMobilePanel({ kind: "logout" });
      setUser(null);
      setVehicles([]);
      setOrders([]);
      setSummary(null);
      setHealthy(false);
      navigate("/");
    }
  }

  if (location.pathname.startsWith("/estimate-approval/")) {
    return <Suspense fallback={<div className="auth-splash"><Server size={24} /><strong>{t("common.loading")}</strong></div>}><Routes><Route path="/estimate-approval/:estimateId" element={<EstimateApprovalPage />} /><Route path="*" element={<Navigate to="/" replace />} /></Routes></Suspense>;
  }

  if (location.pathname.startsWith("/service-tracking/")) {
    return <Suspense fallback={<div className="auth-splash" role="status">{t("common.loading")}</div>}>
      <Routes><Route path="/service-tracking/:orderId" element={<ServiceTrackingPage key={location.pathname + location.hash} />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Suspense>;
  }

  if (location.pathname === "/privacy" || location.pathname === "/account-deletion") {
    return <AccountInformationPage deletion={location.pathname === "/account-deletion"} />;
  }

  if (testCardPaymentsEnabled && location.pathname === "/test-bank/3d") {
    return <TestBank3DPage />;
  }

  if (authLoading) {
    return <div className="auth-splash"><span className="splash-mark"><Server size={24} /></span><strong>{t("app.name")}</strong></div>;
  }

  if (!user) {
    if (location.pathname === "/") return <AccessChoicePage />;
    return <LoginPage showAccessChoice={location.pathname === "/workshop-login"} onAuthenticated={(authenticatedUser) => {
      setUser(authenticatedUser);
      setLanguage(authenticatedUser.preferred_language);
      if (location.pathname === "/workshop-login") navigate("/", { replace: true });
    }} />;
  }
  if (location.pathname === "/workshop-login") return <Navigate to="/" replace />;

  return (
    <div className="app-shell">
      <Sidebar role={user.role} />
      <div className="workspace">
        <header className="topbar">
          <div>
            <span className="breadcrumb">{t("app.name")} /</span>
            <strong>{t(location.pathname.startsWith("/vehicles/") ? "vehicleHistory.title"
              : location.pathname.endsWith("/handover") ? "handover.title"
              : location.pathname.endsWith("/delivery-plan") ? "queue.timing.currentPlan" : PAGE_TITLE_KEYS[location.pathname] ?? "common.app")}</strong>
            <span className="workshop-role">{t(`team.${user.role}`)}</span>
          </div>
          <div className="topbar-actions">
            <span className={`server-pill ${healthy ? "online" : "offline"}`}><Server size={15} /> {healthy ? t("common.online") : t("common.offline")}</span>
            <label className="compact-select" title={t("common.language")}><Languages size={16} /><select value={language} onChange={(event) => void changeLanguage(event.target.value as "tr" | "en")}><option value="tr">TR</option><option value="en">EN</option></select></label>
            <button className="icon-button" title={theme === "dark" ? t("common.light") : t("common.dark")} onClick={toggleTheme}>{theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}</button>
            <button className="icon-button" title={t("common.refresh")} onClick={() => void refresh()} disabled={loading}><RefreshCw size={18} className={loading ? "spin" : ""} /></button>
            <WorkshopNotifications key={`${user.id}:${user.workshop_id ?? user.id}:${user.role}`} role={user.role} onOpenOrder={refresh} />
            <button className="user-button" title={`${user.full_name} · ${user.email}`} onClick={() => void logout()}><span>{user.full_name.split(" ")[0]}</span><LogOut size={17} /><span className="sr-only">{t("common.logout")}</span></button>
          </div>
        </header>

        <main className="page-content">
          {error && <div className="toast error-toast"><X size={18} /><span>{error}</span><button onClick={() => setError("")}><X size={16} /></button></div>}
          <div className={notice ? `toast ${notice.tone}-toast` : undefined}>
            {notice && (notice.tone === "info" ? <Info size={18} aria-hidden="true" /> : <CheckCircle2 size={18} aria-hidden="true" />)}
            <span role="status">{notice?.message}{notice?.details && <span className="sr-only">
              {". " + notice.details.map(({ label }) => label).join(". ")}
            </span>}</span>
            {notice && <button type="button" aria-label={t("common.dismissNotification")} onClick={() => setNotice(null)}>
              <X size={16} aria-hidden="true" />
            </button>}
            {notice?.details && <div className="toast-details">
              <div className="toast-detail-buttons">
                {noticeDetailButtons.map(({ view, label }) => <div className="toast-detail-shortcut" key={view}>
                  <button type="button" aria-expanded={openNoticeDetail === view} aria-controls={noticeDetailId}
                    aria-keyshortcuts={openNoticeDetail === view ? "Escape" : undefined}
                    onClick={(event) => {
                      noticeListTriggerRef.current = event.currentTarget;
                      setOpenNoticeDetail((current) => current === view ? null : view);
                    }}>
                    {label}
                  </button>
                  {openNoticeDetail === view && <kbd aria-hidden="true">Esc</kbd>}
                </div>)}
              </div>
              {noticeDetailsExpanded && <div className="toast-detail-keys" aria-hidden="true">
                <kbd>↑</kbd>
                <kbd>↓</kbd>
                <kbd>Home</kbd>
                <kbd>End</kbd>
                <kbd>Page Up</kbd>
                <kbd>Page Down</kbd>
              </div>}
              <div key={openNoticeDetail} ref={noticeListRef} id={noticeDetailId} className="toast-detail-content" hidden={!noticeDetailsExpanded}
                role="region" aria-label={showAllNoticeDetails ? t("common.allChanges") : visibleNoticeDetails[0]?.label}
                aria-keyshortcuts={noticeDetailsExpanded ? "ArrowUp ArrowDown Home End PageUp PageDown" : undefined}
                tabIndex={0} onKeyDown={moveNoticeListFocus}>
                {visibleNoticeDetails.map((detail) => <div className="toast-detail-group" key={detail.label}>
                  {showAllNoticeDetails && <h3>{detail.label}</h3>}
                  {detail.items.length ? <ul>{detail.items.map(({ id, label, before, after }) => <li key={id} tabIndex={-1}>
                    <strong>{label}</strong>
                    <dl>
                      <div>
                        <dt>{t("common.previousValue")}</dt>
                        <dd className={after === undefined ? "toast-detail-value-removed" : undefined}>{before}</dd>
                      </div>
                      {after !== undefined && <div>
                        <dt>{t("common.newValue")}</dt>
                        <dd className="toast-detail-value-new">{after}</dd>
                      </div>}
                    </dl>
                  </li>)}</ul>
                  : <p>{detail.emptyMessage}</p>}
                </div>)}
              </div>
            </div>}
          </div>

          {!canOpenPage(user.role, location.pathname) ? <section className="panel"><p>{t("team.forbidden")}</p></section> : <Suspense fallback={<div className="loading-card">{t("common.loading")}</div>}><Routes>
            <Route path="/" element={<DashboardPage summary={summary} vehicleMap={vehicleMap} />} />
            <Route path="/vehicles" element={<VehiclesPage canManage={user.role !== "mechanic"} canDelete={user.role === "owner"} vehicles={vehicles} orders={orders} onChanged={refresh} notify={notify} reportError={setError} />} />
            <Route path="/vehicles/:vehicleId" element={<VehicleHistoryPage key={location.pathname} />} />
            <Route path="/work-orders" element={<WorkOrdersPage key={`${user.id}:${user.workshop_id ?? user.id}`} draftKey={`autoservis:work-order-draft:v1:${user.id}:${user.workshop_id ?? user.id}`} role={user.role} vehicles={vehicles} orders={orders} initialDraft={intakeDraft} onDraftConsumed={consumeDraft} onChanged={refresh} notify={notify} reportError={setError} />} />
            <Route path="/workshop-queue" element={<WorkshopQueuePage onChanged={refresh} notify={notify} />} />
            <Route path="/work-orders/:workOrderId/delivery-plan" element={<DeliveryPlanPage key={location.pathname} onChanged={refresh} notify={notify} />} />
            <Route path="/work-orders/:workOrderId/handover" element={<WorkOrderHandoverPage key={location.pathname} onDelivered={refresh} />} />
            <Route path="/appointments" element={<AppointmentsPage vehicles={vehicles} orders={orders} notify={notify} reportError={setError} />} />
            <Route path="/technicians" element={<TechniciansPage user={user} readOnly={user.role !== "owner"} notify={notify} reportError={setError} />} />
            <Route path="/analytics" element={<AnalyticsPage reportError={setError} />} />
            <Route path="/quality" element={<QualityPage key={user.workshop_id ?? user.id} vehicles={vehicles} role={user.role} />} />
            <Route path="/inspections" element={<InspectionsPage readOnly={user.role === "advisor"} vehicles={vehicles} orders={orders} onChanged={refresh} notify={notify} reportError={setError} />} />
            <Route path="/estimates" element={<EstimatesPage canCollect={user.role === "owner"} vehicles={vehicles} orders={orders} notify={notify} reportError={setError} />} />
            <Route path="/inventory" element={<InventoryPage readOnly={user.role === "advisor"} orders={orders} vehicles={vehicles} notify={notify} reportError={setError} />} />
            <Route path="/finance" element={<FinancePage canCollect={user.role === "owner"} vehicles={vehicles} orders={orders} notify={notify} reportError={setError} />} />
            <Route path="/finance/daily-collections" element={<DailyCollectionsPage canSave={user.role === "owner"} />} />
            {testCardPaymentsEnabled && <Route path="/finance/card-payment/:invoiceId" element={<CardPaymentPage reportError={setError} />} />}
            <Route path="/assistant" element={<AssistantPage onUseDraft={useAssistantDraft} notify={notify} reportError={setError} />} />
            <Route path="/settings" element={<SettingsPage user={user} onUserUpdated={setUser} notify={notify} reportError={setError} />} />
            <Route path="/team" element={<TeamPage />} />
            <Route path="/team/join" element={<TeamJoinPage user={user} onJoined={(member) => {
              setVehicles([]); setOrders([]); setSummary(null); setIntakeDraft(null);
              setUser(member); navigate("/", { replace: true });
            }} />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes></Suspense>}
        </main>
      </div>
    </div>
  );
}

export default function App() {
  const location = useLocation();
  const { t } = useI18n();
  if (location.pathname === "/customer" || /^\/customer\/invoices\/[^/]+\/?$/.test(location.pathname)) {
    return <Suspense fallback={<div className="auth-splash" role="status">{t("common.loading")}</div>}><CustomerPortalPage /></Suspense>;
  }
  const serviceTracking = location.pathname.startsWith("/service-tracking/");
  const customerDetail = serviceTracking || location.pathname.startsWith("/estimate-approval/");
  const receiptView = serviceTracking && new URLSearchParams(location.search).get("view") === "handover";
  const fromCustomer = customerDetail && (location.state?.fromCustomerPortal || (!location.hash && (!location.search || receiptView)));
  return <>
    {fromCustomer && <div className="customer-detail-nav"><Link className="ghost-button" to="/customer">{t("customer.backToPortal")}</Link></div>}
    <WorkshopApp />
  </>;
}
