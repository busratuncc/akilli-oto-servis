import { randomUUID } from "expo-crypto";
import { useCallback, useEffect, useRef, useState } from "react";
import { View } from "react-native";

import { createCustomerNotificationsHook } from "../../frontend/src/useWorkOrderCustomerNotifications";
import { formatDate } from "../../frontend/src/utils";
import { api } from "./api";
import { useAppearance } from "./appearance";
import { Button, Card, Copy, Notice, Title } from "./ui";

const useCustomerNotifications = createCustomerNotificationsHook({ useEffect, useRef, useState });

export function WorkOrderCustomerNotifications({ orderId, session, planRevision }: {
  orderId: string;
  session: string;
  planRevision?: number;
}) {
  const { language, t } = useAppearance();
  const read = useCallback(() => api.workOrderCustomerNotifications(session, orderId), [session, orderId]);
  const write = useCallback((id: string) => api.recordWorkOrderCustomerNotification(session, orderId, id, planRevision), [session, orderId, planRevision]);
  const { history, failed, confirming, saving, saveError, reload, setConfirming, cancel, confirm } =
    useCustomerNotifications(read, write, randomUUID);

  return <Card>
    <Title small>{t("customerNotification.history")}</Title>
    {!history && !failed && <Copy small>{t("common.loading")}</Copy>}
    {failed && <>
      <Notice message={t("customerNotification.loadError")} />
      <Button label={t("common.refresh")} secondary onPress={reload} />
    </>}
    {history?.length === 0 && <Copy small>{t("customerNotification.empty")}</Copy>}
    {history?.map(record => <View key={record.id} style={{ gap: 3 }}>
      <Copy>{t("customerNotification.recorded")}</Copy>
      <Copy small>{record.actor_name} · {formatDate(record.notified_at, language, "Europe/Istanbul")}</Copy>
    </View>)}
    {history && (confirming ? <>
      <Copy>{t("customerNotification.confirmText")}</Copy>
      <Button label={t("customerNotification.confirm")} busy={saving} disabled={saveError === "planChanged"} onPress={() => void confirm()} />
      <Button label={t("common.cancel")} secondary disabled={saving} onPress={cancel} />
      {saveError && <Notice message={t(`customerNotification.${saveError}`)} />}
    </> : <Button secondary label={t(history.length ? "customerNotification.markAgain" : "customerNotification.mark")}
      onPress={() => setConfirming(true)} />)}
  </Card>;
}
