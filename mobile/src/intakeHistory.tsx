import { useEffect, useState } from "react";
import { View } from "react-native";

import { formatDate, formatNumber, orderCode } from "../../frontend/src/utils";
import { api, ApiError, errorText } from "./api";
import type { IntakeHistory } from "./api";
import { useAppearance } from "./appearance";
import { appointmentIntakeMessages } from "./intakeDraftMessages";
import type { IntakeSnapshot, intakeStore } from "./offlineIntake";
import { useSession } from "./session";
import { Card, Copy, Notice, StatusBadge, Title } from "./ui";

function savedHistory(store: ReturnType<typeof intakeStore>, vehicleId: string) {
  try { return store.readHistory(vehicleId); } catch { return undefined; }
}

export function IntakeHistoryCard({ vehicleId, store, reload }: {
  vehicleId: string;
  store: ReturnType<typeof intakeStore>;
  reload: number;
}) {
  const { account, invalidate } = useSession();
  const { language, t } = useAppearance();
  const copy = appointmentIntakeMessages[language];
  const [cached] = useState(() => savedHistory(store, vehicleId));
  const [loaded, setLoaded] = useState<{
    reload: number; snapshot?: IntakeSnapshot<IntakeHistory>; error?: string; fresh?: boolean;
  }>();
  const session = account?.session;
  const mechanic = account?.user.role === "mechanic";

  useEffect(() => {
    if (!session) return;
    let active = true;
    const fetchedAt = new Date().toISOString();
    void api.intakeHistory(session, vehicleId).then((value) => {
      if (!active) return;
      try { store.cacheHistory(value, fetchedAt); } catch { /* The online summary is still available. */ }
      setLoaded({ reload, snapshot: { value, fetchedAt }, fresh: true });
    }).catch((failure) => {
      if (!active) return;
      if (failure instanceof ApiError && failure.status === 401) {
        void invalidate().catch(() => {
          if (active) setLoaded({ reload, error: errorText(failure) });
        });
      } else if (failure instanceof ApiError && (failure.status === 403 || failure.status === 404)) {
        setLoaded({ reload, error: errorText(failure) });
      } else {
        const error = failure instanceof ApiError && failure.status === 0 ? undefined : errorText(failure);
        setLoaded({ reload, error, snapshot: savedHistory(store, vehicleId) });
      }
    });
    return () => { active = false; };

  }, [session, vehicleId, store, reload, invalidate]);

  const result = loaded?.reload === reload ? loaded : undefined;
  const snapshot = result ? result.snapshot : cached;
  const error = result?.error ?? "";
  const info = snapshot?.value;
  const time = (value: string) => formatDate(value, language, "Europe/Istanbul");
  const km = (mileage: number | null) => mileage === null ? "—" : `${formatNumber(mileage, language)} km`;
  return <Card>
    <Title small>{copy.history}</Title>
    <Notice message={error} />
    {!snapshot || !info ? !error && <Copy small>{result ? copy.unavailable : t("common.loading")}</Copy> : <>
      <Copy small>{result?.fresh ? copy.cachedAt : copy.cacheLabel} · {time(snapshot.fetchedAt)}</Copy>
      <Copy>{copy.lastMileage} · {km(info.vehicle.mileage)}</Copy>
      {!mechanic && <View style={{ gap: 3 }}>
        <Title small>{copy.lastMaintenance}</Title>
        <Copy small>{info.last_maintenance ? [
          info.last_maintenance.title, time(info.last_maintenance.completed_at),
          info.last_maintenance.mileage === null ? "" : km(info.last_maintenance.mileage),
        ].filter(Boolean).join(" · ") : copy.noMaintenance}</Copy>
      </View>}
      <Title small>{copy.openOrders}</Title>
      {info.open_orders.map((order) => <View key={order.id} style={{ gap: 4 }}>
        <View style={{ flexDirection: "row", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <Copy small>{orderCode(order.id)} · {time(order.created_at)}</Copy>
          <StatusBadge status={order.status} />
        </View>
        <Copy>{order.customer_complaint}</Copy>
      </View>)}
      {info.open_orders.length === 0 && <Copy small>{copy.noOrders}</Copy>}
    </>}
  </Card>;
}
