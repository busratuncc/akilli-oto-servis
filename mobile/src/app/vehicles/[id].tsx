import { router, useLocalSearchParams } from "expo-router";
import CalendarDays from "lucide-react-native/icons/calendar-days";
import CarFront from "lucide-react-native/icons/car-front";
import ClipboardList from "lucide-react-native/icons/clipboard-list";
import Plus from "lucide-react-native/icons/plus";
import ReceiptText from "lucide-react-native/icons/receipt-text";
import { useEffect, useState } from "react";
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from "react-native";

import type { VehicleHistory } from "../../../../frontend/src/types";
import { formatCurrency, formatDate, formatNumber, orderCode } from "../../../../frontend/src/utils";
import { formatVehicleFuel } from "../../../../frontend/src/vehicleSpecs";
import { api, errorText } from "../../api";
import { useAppearance } from "../../appearance";
import { useSession } from "../../session";
import { Button, Card, Copy, Kicker, Notice, Screen, StatusBadge, Title } from "../../ui";

export default function VehicleDetails() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { account } = useSession();
  const { color, language, t } = useAppearance();
  const [history, setHistory] = useState<VehicleHistory>();
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const session = account?.session;

  useEffect(() => {
    if (!id || !session) return;
    let active = true;
    void api.history(session, id).then((data) => { if (active) setHistory(data); }).catch((requestError) => {
      if (active) setError(errorText(requestError));
    });
    return () => { active = false; };
  }, [id, session, attempt]);

  const formatTime = (time: string) => formatDate(time, language, "Europe/Istanbul");

  if (!history) return <Screen>
    {error ? <><Notice message={error} /><Button secondary label={t("common.refresh")} onPress={() => { setError(""); setAttempt(attempt + 1); }} /></> :
      <ActivityIndicator color={color.accent} accessibilityLabel={t("common.loading")} />}
  </Screen>;

  const { vehicle, events, work_orders: orders, invoices } = history;
  return <Screen>
    <Card>
      <View style={styles.heading}>
        <CarFront size={25} color={color.accent} />
        <View style={{ flex: 1 }}><Kicker>{vehicle.anonymous_code}</Kicker><Title>{vehicle.brand} {vehicle.model}</Title></View>
      </View>
      <Copy>{vehicle.model_year ?? t("vehicles.noYear")} · {vehicle.engine || t("vehicles.noEngine")}</Copy>
      <Copy small>{formatNumber(vehicle.mileage, language)} km {vehicle.fuel_type ? ` · ${formatVehicleFuel(vehicle.fuel_type, t)}` : ""}</Copy>
      {!vehicle.archived_at && <Button label={t("orders.new")} icon={Plus}
        onPress={() => router.push({ pathname: "/new-order", params: { vehicleId: vehicle.id } })} />}
    </Card>
    <Card>
      <View style={styles.heading}><CalendarDays size={18} color={color.accent} /><Title small>{t("vehicleHistory.timeline")}</Title></View>
      {events.map((event) => <View key={`${event.kind}:${event.id}`} style={[styles.row, { borderColor: color.border }]}>
        <Text style={[styles.name, { color: color.text }]}>{t(`vehicleHistory.event.${event.kind}`)}</Text>
        {event.title && <Copy small>{event.title}</Copy>}
        <Copy small>{formatTime(event.occurred_at)}{event.mileage !== null ? ` · ${formatNumber(event.mileage, language)} km` : ""}</Copy>
      </View>)}
      {events.length === 0 && <Copy small>{t("vehicleHistory.emptyTimeline")}</Copy>}
    </Card>
    <Card>
      <View style={styles.heading}><ClipboardList size={18} color={color.accent} /><Title small>{t("nav.orders")}</Title></View>
      {orders.map((order) => <Pressable key={order.id} accessibilityRole="button"
        onPress={() => router.push({ pathname: "/orders/[id]", params: { id: order.id } })}
        style={[styles.row, { borderColor: color.border }]}>
        <View style={styles.heading}>
          <Text style={[styles.name, { color: color.accent, flex: 1 }]}>{orderCode(order.id)}</Text><StatusBadge status={order.status} />
        </View>
        <Copy small>{formatTime(order.created_at)}</Copy><Copy>{order.customer_complaint}</Copy>
        {order.dtc_codes.length > 0 && <Copy small>{order.dtc_codes.map(({ code }) => code).join(" · ")}</Copy>}
      </Pressable>)}
      {orders.length === 0 && <Copy small>{t("vehicleHistory.emptyOrders")}</Copy>}
    </Card>
    {invoices && <Card>
      <View style={styles.heading}><ReceiptText size={18} color={color.accent} /><Title small>{t("vehicleHistory.invoices")}</Title></View>
      {invoices.map((invoice) => <View key={invoice.id} style={[styles.row, { borderColor: color.border }]}>
        <Text style={[styles.name, { color: color.text }]}>{invoice.invoice_number}</Text>
        <Copy small>{formatTime(invoice.issued_at)} · {t(`finance.status.${invoice.status}`)}</Copy>
        <Copy>{formatCurrency(invoice.total_amount, language, invoice.currency)}</Copy>
      </View>)}
      {invoices.length === 0 && <Copy small>{t("vehicleHistory.emptyInvoices")}</Copy>}
    </Card>}
  </Screen>;
}

const styles = StyleSheet.create({
  heading: { flexDirection: "row", gap: 8, alignItems: "center" },
  row: { borderTopWidth: 1, paddingTop: 12, gap: 5 },
  name: { fontSize: 15, fontWeight: "700" },
});
