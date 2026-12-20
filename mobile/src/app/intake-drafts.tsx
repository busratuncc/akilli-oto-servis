import { router, useFocusEffect } from "expo-router";
import FolderOpen from "lucide-react-native/icons/folder-open";
import Plus from "lucide-react-native/icons/plus";
import { useCallback, useMemo, useState } from "react";
import { Alert, View } from "react-native";

import { formatDate } from "../../../frontend/src/utils";
import { useAppearance } from "../appearance";
import { appointmentIntakeMessages, intakeDraftMessages } from "../intakeDraftMessages";
import { intakeStore } from "../offlineIntake";
import type { SavedIntake } from "../offlineIntake";
import { useSession } from "../session";
import { Button, Card, Copy, Heading, Kicker, Notice, Screen, Title } from "../ui";

export default function IntakeDrafts() {
  const { account } = useSession();
  const { language, t } = useAppearance();
  const copy = intakeDraftMessages[language];
  const appointmentCopy = appointmentIntakeMessages[language];
  const [rows, setRows] = useState<[string, SavedIntake][]>();
  const [error, setError] = useState("");
  const userId = account?.user.id;
  const workshopId = account?.user.workshop_id ?? null;
  const store = useMemo(() => userId ? intakeStore({ id: userId, workshop_id: workshopId }) : null, [userId, workshopId]);

  const refresh = useCallback(() => {
    if (!store) return;
    try {
      setRows(store.drafts.list());
      setError("");
    } catch {
      setRows(undefined);
      setError(copy.storage);
    }
  }, [store, copy.storage]);
  useFocusEffect(refresh);

  function confirmDiscard(id: string) {
    Alert.alert(copy.discard, copy.confirm, [
      { text: t("common.cancel"), style: "cancel" },
      { text: copy.discard, style: "destructive", onPress() {
        if (!store) return;
        try {
          if (store.drafts.discard(id)) {
            try { store.clearOrphanPhotos(); } catch { /* Retried when the next draft changes. */ }
          }
          refresh();
        } catch {
          setError(copy.storage);
        }
      } },
    ]);
  }

  return <Screen>
    <Heading kicker={t("orders.intake")} title={copy.title}>
      <Button icon={Plus} label={t("orders.new")} onPress={() => router.push("/new-order")} />
    </Heading>
    <Notice message={error} />
    {error && <Button label={t("common.refresh")} secondary onPress={refresh} />}
    {rows?.length === 0 && <Card><Copy>{copy.empty}</Copy></Card>}
    {rows?.map(([id, draft]) => {
      const vehicle = draft.vehicle;
      const attached = draft.photos.filter(Boolean).length;
      const uploaded = draft.photos.filter((photo) => photo?.uploaded).length;
      return <Card key={id}>
        <View style={{ gap: 4 }}>
          <Kicker>{draft.pending ? copy.pending : copy.saved}</Kicker>
          <Title small>{vehicle ? `${vehicle.anonymous_code} · ${vehicle.brand} ${vehicle.model}` : t("orders.selectVehicle")}</Title>
          {draft.appointment && <Copy small>{appointmentCopy.source} · {draft.appointment.service_type}</Copy>}
          {draft.existingOrderId && <Copy small>{appointmentCopy.linked}</Copy>}
          {Boolean(draft.values.complaint.trim()) && <Copy>{draft.values.complaint}</Copy>}
          <Copy small>{[
            draft.savedAt && formatDate(draft.savedAt, language, "Europe/Istanbul"),
            draft.pending?.orderId && copy.orderCreated,
            draft.pending && attached ? copy.summary(uploaded, attached) : copy.photos(attached),
          ].filter(Boolean).join(" · ")}</Copy>
        </View>
        <Button icon={FolderOpen} secondary label={draft.pending ? copy.retry : copy.continue}
          onPress={() => router.push({ pathname: "/new-order", params: { draftId: id } })} />
        {!draft.pending && <Button label={copy.discard} secondary onPress={() => confirmDiscard(id)} />}
      </Card>;
    })}
  </Screen>;
}
