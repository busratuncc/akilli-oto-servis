import { router, useFocusEffect } from "expo-router";
import CarFront from "lucide-react-native/icons/car-front";
import Bell from "lucide-react-native/icons/bell";
import Bot from "lucide-react-native/icons/bot";
import CalendarDays from "lucide-react-native/icons/calendar-days";
import ChartNoAxesCombined from "lucide-react-native/icons/chart-no-axes-combined";
import ClipboardCheck from "lucide-react-native/icons/clipboard-check";
import FileCheck2 from "lucide-react-native/icons/file-check-2";
import FolderOpen from "lucide-react-native/icons/folder-open";
import ListTodo from "lucide-react-native/icons/list-todo";
import ReceiptText from "lucide-react-native/icons/receipt-text";
import Settings from "lucide-react-native/icons/settings";
import UsersRound from "lucide-react-native/icons/users-round";
import Warehouse from "lucide-react-native/icons/warehouse";
import CheckCircle2 from "lucide-react-native/icons/check-circle-2";
import ChevronRight from "lucide-react-native/icons/chevron-right";
import ClipboardList from "lucide-react-native/icons/clipboard-list";
import Clock3 from "lucide-react-native/icons/clock-3";
import Gauge from "lucide-react-native/icons/gauge";
import LogOut from "lucide-react-native/icons/log-out";
import Plus from "lucide-react-native/icons/plus";
import RefreshCw from "lucide-react-native/icons/refresh-cw";
import Search from "lucide-react-native/icons/search";
import ShieldCheck from "lucide-react-native/icons/shield-check";
import Wrench from "lucide-react-native/icons/wrench";
import { useCallback, useMemo, useRef, useState } from "react";
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";

import type { DashboardSummary, PartReadyNotification, WorkOrderStatus } from "../../../frontend/src/types";
import { canOpenPage } from "../../../frontend/src/access";
import { workshopPages } from "../../../frontend/src/navigation";
import { formatDate, orderCode, vehicleSearchKey, WORK_ORDER_STATUSES } from "../../../frontend/src/utils";
import { api, ApiError, errorText } from "../api";
import type { Vehicle, WorkOrder } from "../api";
import { useAppearance } from "../appearance";
import { appointmentIntakeMessages, intakeDraftMessages } from "../intakeDraftMessages";
import { intakeStore } from "../offlineIntake";
import { useSession } from "../session";
import {
  AppearanceControls, Brand, Button, Card, ChoiceField, Copy, Field, Heading, IconButton, Kicker,
  NavyPanel, Notice, Screen, StatusBadge, TintIcon, Title,
} from "../ui";
import { Vehicles } from "../vehicles";

const icons = {
  "/": Gauge, "/vehicles": CarFront, "/work-orders": ClipboardList, "/workshop-queue": ListTodo,
  "/appointments": CalendarDays, "/technicians": UsersRound, "/analytics": ChartNoAxesCombined,
  "/quality": ShieldCheck,
  "/inspections": ClipboardCheck, "/estimates": FileCheck2, "/inventory": Warehouse,
  "/finance": ReceiptText, "/assistant": Bot, "/settings": Settings, "/team": UsersRound,
};
type Section = "/" | "/vehicles" | "/work-orders";

function openOrder(id: string) {
  router.push({ pathname: "/orders/[id]", params: { id } });
}

export default function Workshop() {
  const { account, signOut, invalidate, updateUser } = useSession();
  const { color, language, setLanguage, t } = useAppearance();
  const [records, setRecords] = useState<{ vehicles: Vehicle[]; orders: WorkOrder[]; summary: DashboardSummary }>();
  const [section, setSection] = useState<Section>("/");
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState<WorkOrderStatus | "all">("all");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [partNotices, setPartNotices] = useState<PartReadyNotification[]>([]);
  const [noticesOpen, setNoticesOpen] = useState(false);
  const [openingNotice, setOpeningNotice] = useState(false);
  const noticeRevision = useRef(0);
  const loadAgain = useRef<(() => void) | null>(null);
  const session = account?.session;
  const canSchedule = Boolean(account && canOpenPage(account.user.role, "/appointments"));
  const userId = account?.user.id;
  const canReceiveNotices = Boolean(account && account.user.role !== "advisor");
  const workshopId = account?.user.workshop_id ?? null;
  const intake = useMemo(() => userId ? intakeStore({ id: userId, workshop_id: workshopId }) : null, [userId, workshopId]);

  useFocusEffect(useCallback(() => {
    if (!session || !canReceiveNotices) return;
    let active = true;
    const load = () => {
      const requested = ++noticeRevision.current;
      void api.partReadyNotifications(session).then((items) => {
        if (active && requested === noticeRevision.current) setPartNotices(items);
      }).catch(() => { /* Retry while the workshop is open. */ });
    };
    load();
    const timer = setInterval(load, 30_000);
    return () => { active = false; clearInterval(timer); };
  }, [session, canReceiveNotices]));

  async function openPartNotice(item: PartReadyNotification) {
    if (!session || openingNotice) return;
    setOpeningNotice(true);
    setError("");
    try {
      await api.readPartReadyNotification(session, item.receipt_id);
      openOrder(item.work_order_id);
    } catch (requestError) {
      if (!(requestError instanceof ApiError && requestError.status === 404)) {
        setError(errorText(requestError));
        return;
      }
    } finally {
      setOpeningNotice(false);
    }
    noticeRevision.current += 1;
    setPartNotices((items) => items.filter(({ receipt_id }) => receipt_id !== item.receipt_id));
  }

  useFocusEffect(useCallback(() => {
    if (!session) return;
    let active = true;
    let latest = 0;
    const load = () => {
      const requestId = ++latest;
      setLoading(true);
      setError("");
      const availableVehicles = api.vehicles(session).then((rows) => {
        if (active && requestId === latest) {
          try { intake?.cacheVehicles(rows); } catch { /* Online vehicle management still works. */ }
        }
        return rows;
      });
      if (canSchedule && intake) {
        const fetchedAt = new Date().toISOString();
        void api.intakeSchedule(session).then((data) => {
          if (active && requestId === latest) intake.cacheSchedule(data, fetchedAt);
        }).catch(() => { /* Opening appointment intake can retry the refresh. */ });
      }
      Promise.all([availableVehicles, api.orders(session), api.dashboard(session)]).then(([vehicles, orders, summary]) => {
        if (active && requestId === latest) setRecords({ vehicles, orders, summary });
      }).catch(async (requestError) => {
        if (!active || requestId !== latest) return;
        if (requestError instanceof ApiError && requestError.status === 401) {
          await invalidate().catch(() => setError("Oturum kapatılamadı."));
        } else {
          setError(errorText(requestError));
        }
      }).finally(() => {
        if (active && requestId === latest) setLoading(false);
      });
    };
    loadAgain.current = load;
    load();
    return () => { active = false; loadAgain.current = null; };
  }, [session, invalidate, intake, canSchedule]));

  async function logout() {
    if (busy) return;
    setBusy(true);
    try {
      await signOut();
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      setBusy(false);
    }
  }

  async function changeLanguage(next: "tr" | "en") {
    if (!session || next === language || busy) return;
    setBusy(true);
    try {
      const { user } = await api.preferences(session, next);
      updateUser(user);
      setLanguage(next);
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      setBusy(false);
    }
  }

  const vehicles = records?.vehicles ?? [];
  const orders = records?.orders ?? [];
  const summary = records?.summary;
  const byId = new Map(vehicles.map((vehicle) => [vehicle.id, vehicle]));
  const activePage = workshopPages.find(({ path }) => path === section)!;
  const orderSearch = vehicleSearchKey(query);
  const visibleOrders = orders.filter((order) => {
    const vehicle = byId.get(order.vehicle_id);
    return (status === "all" || status === order.status) && vehicleSearchKey(
      `${vehicle?.anonymous_code ?? ""} ${vehicle?.brand ?? ""} ${vehicle?.model ?? ""} ${orderCode(order.id)} ${order.customer_complaint} ${order.dtc_codes.map(({ code }) => code).join(" ")}`,
    ).includes(orderSearch);
  });

  const header = <>
    <View style={[styles.sidebar, { backgroundColor: color.nav }]}>
      <View style={styles.brand}><Brand /></View>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.nav}>
        {workshopPages.filter(({ path }) => account && canOpenPage(account.user.role, path)).map(({ path, title }) => {
          const Icon = icons[path];
          const selected = path === section;
          function open() {
            if (path === "/" || path === "/vehicles" || path === "/work-orders") setSection(path);
            else if (path === "/estimates") router.push("/estimates");
            else router.push({ pathname: "/panel", params: { page: path } });
          }
          return <Pressable key={path} accessibilityRole="tab" accessibilityState={{ selected }}
            onPress={open} style={[styles.navLink, selected && { backgroundColor: color.navActive, borderBottomColor: color.accent }]}>
            <Icon size={19} color={selected ? "#ff8b52" : "#aebbc8"} />
            <Text style={[styles.navLabel, { color: selected ? "#fff" : "#aebbc8" }]}>{t(title)}</Text>
          </Pressable>;
        })}
      </ScrollView>
    </View>
    <View style={[styles.topbar, { backgroundColor: color.toolbar, borderColor: color.border }]}>
      <View style={{ flex: 1, gap: 2 }}>
        <Text style={[styles.pageName, { color: color.text }]}>{t(activePage.title)}</Text>
        <Copy small>{t(`team.${account?.user.role}`)}</Copy>
      </View>
      <View style={styles.topbarActions}>
        <AppearanceControls changeLanguage={(next) => void changeLanguage(next)} />
        <IconButton icon={RefreshCw} label={t("common.refresh")} disabled={loading} onPress={() => loadAgain.current?.()} />
        <IconButton icon={LogOut} label={t("common.logout")} disabled={busy} onPress={() => void logout()} />
      </View>
    </View>
  </>;

  return <Screen header={header}>
    {canReceiveNotices && partNotices.length > 0 && <Card>
      <Button icon={Bell} secondary label={`${t("partsReady.notifications")} (${partNotices.length})`}
        onPress={() => setNoticesOpen((value) => !value)} />
      {noticesOpen && partNotices.map((item) => <View key={item.receipt_id} style={{ paddingTop: 10, gap: 6 }}>
        <Title small>{t(item.reminded_at ? "partsReady.reminder" : "partsReady.message")}</Title>
        <Copy small>{item.vehicle_description} · {item.vehicle_code} · {orderCode(item.work_order_id)}</Copy>
        <Button label={t("queue.openOrder")} secondary disabled={openingNotice} onPress={() => void openPartNotice(item)} />
      </View>)}
    </Card>}
    <Notice message={error} />
    {!records && loading && <Card><ActivityIndicator color={color.accent} accessibilityLabel={t("common.loading")} /></Card>}
    {!records && error && <Button label={t("common.refresh")} secondary onPress={() => loadAgain.current?.()} />}
    {!records && section === "/" && <Button icon={Plus} label={t("orders.new")} onPress={() => router.push("/new-order")} />}
    {section === "/" && <Button icon={FolderOpen} label={intakeDraftMessages[language].title} secondary
      onPress={() => router.push("/intake-drafts")} />}
    {section === "/" && canSchedule &&
      <Button icon={CalendarDays} label={appointmentIntakeMessages[language].title} secondary
        onPress={() => router.push("/appointment-intake")} />}
    {summary && section === "/" && <>
      <NavyPanel variant="welcome">
        <View style={{ gap: 7 }}>
          <Kicker>{t("dashboard.kicker")}</Kicker>
          <Text accessibilityRole="header" style={styles.welcomeTitle}>{t("dashboard.title")}</Text>
          <Text style={styles.welcomeCopy}>{t("dashboard.subtitle")}</Text>
        </View>
        <Button label={t("dashboard.newOrder")} icon={ClipboardList} onPress={() => setSection("/work-orders")} />
      </NavyPanel>
      <View style={{ gap: 14 }}>
        {([
          ["dashboard.registeredVehicles", summary.total_vehicles, CarFront, "blue"],
          ["dashboard.openOrders", summary.open_work_orders, Clock3, "orange"],
          ["dashboard.completed", summary.completed_work_orders, CheckCircle2, "green"],
          ["dashboard.approved", summary.approved_cases, ShieldCheck, "purple"],
        ] as const).map(([label, value, icon, tone]) => <Card key={label} style={styles.metric}>
          <TintIcon icon={icon} tone={tone} />
          <View style={{ flex: 1, gap: 2 }}>
            <Text style={[styles.metricValue, { color: color.text }]}>{value}</Text>
            <Copy small>{t(label)}</Copy>
          </View>
        </Card>)}
      </View>
      <Card>
        <View><Kicker>{t("dashboard.live")}</Kicker><Title small>{t("dashboard.distribution")}</Title></View>
        {WORK_ORDER_STATUSES.map((value) => {
          const count = summary.status_counts[value] ?? 0;
          const width = summary.total_work_orders ? Math.round(100 * count / summary.total_work_orders) : 0;
          return <View key={value} style={{ gap: 6 }}>
            <View style={styles.between}>
              <Copy small>{t(`status.${value}`)}</Copy>
              <Text style={{ color: color.text, fontWeight: "700" }}>{count}</Text>
            </View>
            <View style={[styles.track, { backgroundColor: color.track }]}><View style={[styles.track, { width: `${width}%`, minWidth: 3, backgroundColor: color.accent }]} /></View>
          </View>;
        })}
      </Card>
      <Card>
        <View style={styles.between}>
          <View style={styles.fill}><Kicker>{t("dashboard.recent")}</Kicker><Title small>{t("dashboard.currentRecords")}</Title></View>
          <Text accessibilityRole="link" style={{ color: color.accent, fontWeight: "700" }} onPress={() => setSection("/work-orders")}>{t("dashboard.viewAll")}</Text>
        </View>
        {summary.recent_work_orders.map((order) => {
          const vehicle = byId.get(order.vehicle_id);
          return <Pressable key={order.id} style={styles.row} accessibilityRole="button" onPress={() => openOrder(order.id)}>
            <TintIcon icon={CarFront} size={38} />
            <View style={styles.fill}>
              <Text style={[styles.rowTitle, { color: color.text }]}>{vehicle ? `${vehicle.brand} ${vehicle.model}` : t("common.unknownVehicle")}</Text>
              <Copy small>{orderCode(order.id)} · {formatDate(order.created_at, language, "Europe/Istanbul")}</Copy>
            </View>
            <StatusBadge status={order.status} />
          </Pressable>;
        })}
        {summary.recent_work_orders.length === 0 && <Copy>{t("dashboard.noOrders")}</Copy>}
      </Card>
    </>}
    {records && session && account && section === "/vehicles" && <Vehicles vehicles={vehicles} orders={orders} user={account.user}
      session={session} refresh={() => loadAgain.current?.()} />}
    {section === "/work-orders" && <>
      <Heading kicker={t("orders.kicker")} title={t("orders.title")} subtitle={t("orders.subtitle")}>
        <Button icon={Plus} label={t("orders.new")} onPress={() => router.push("/new-order")} />
        <Button icon={FolderOpen} label={intakeDraftMessages[language].title} secondary
          onPress={() => router.push("/intake-drafts")} />
        {canSchedule &&
          <Button icon={CalendarDays} label={appointmentIntakeMessages[language].title} secondary
            onPress={() => router.push("/appointment-intake")} />}
      </Heading>
      {records && <Card>
        <View><Kicker>{t("orders.records", { count: orders.length })}</Kicker><Title small>{t("orders.serviceOrders")}</Title></View>
        <Field label={t("orders.search")} placeholder={t("orders.search")} hiddenLabel icon={Search} value={query} onChangeText={setQuery} />
        <ChoiceField label={t("orders.status")} value={status} hiddenLabel
          choices={[{ value: "all", label: t("orders.allStatuses") }, ...WORK_ORDER_STATUSES.map((value) => ({ value, label: t(`status.${value}`) }))]}
          onChange={(value) => setStatus(value as WorkOrderStatus | "all")} />
        {visibleOrders.map((order) => {
          const vehicle = byId.get(order.vehicle_id);
          return <Pressable key={order.id} accessibilityRole="button" onPress={() => openOrder(order.id)}
            style={({ pressed }) => [styles.row, styles.orderRow, { borderColor: color.border, backgroundColor: pressed ? color.ghost : color.panel }]}>
            <TintIcon icon={Wrench} size={38} />
            <View style={styles.fill}>
              <Text style={[styles.rowTitle, { color: color.text }]}>{vehicle ? `${vehicle.brand} ${vehicle.model}` : t("common.unknownVehicle")}</Text>
              <Copy small>{orderCode(order.id)} · {order.customer_complaint}</Copy>
            </View>
            <ChevronRight color={color.muted} size={17} />
          </Pressable>;
        })}
        {visibleOrders.length === 0 && <Copy small>{t("orders.noMatch")}</Copy>}
      </Card>}
    </>}
  </Screen>;
}

const styles = StyleSheet.create({
  sidebar: { paddingTop: 14, paddingBottom: 10, paddingHorizontal: 18, gap: 12 },
  brand: { paddingHorizontal: 4 },
  nav: { gap: 6, paddingBottom: 3 },
  navLink: { minHeight: 40, borderRadius: 12, borderBottomWidth: 3, borderBottomColor: "transparent",
    paddingTop: 3, paddingHorizontal: 13, flexDirection: "row", alignItems: "center", gap: 10 },
  navLabel: { fontSize: 14, fontWeight: "700" },
  topbar: { borderBottomWidth: 1, minHeight: 64, paddingHorizontal: 15, paddingVertical: 12, flexDirection: "row", alignItems: "center", gap: 10 },
  pageName: { fontSize: 14, fontWeight: "800" },
  topbarActions: { flexDirection: "row", alignItems: "center", gap: 6 },
  welcomeTitle: { color: "#fff", fontSize: 24, letterSpacing: -0.7, fontWeight: "800", lineHeight: 29 },
  welcomeCopy: { color: "#b8c7d5", fontSize: 16, lineHeight: 23 },
  metric: { flexDirection: "row", alignItems: "center", minHeight: 112, padding: 20, borderRadius: 16 },
  metricValue: { fontSize: 27, fontWeight: "800", letterSpacing: -0.8 },
  between: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8 },
  fill: { flex: 1, minWidth: 0, gap: 3 },
  row: { flexDirection: "row", alignItems: "center", gap: 10, minHeight: 62, paddingVertical: 8 },
  rowTitle: { fontSize: 14, fontWeight: "800" },
  orderRow: { paddingHorizontal: 10, borderWidth: 1, borderRadius: 12 },
  track: { height: 7, borderRadius: 99 },
});
