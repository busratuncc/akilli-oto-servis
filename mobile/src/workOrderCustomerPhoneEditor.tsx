import { useCallback, useEffect, useRef, useState } from "react";

import type { WorkOrderCustomerPhoneUpdate } from "../../frontend/src/types";
import { createWorkOrderCustomerPhoneHook } from "../../frontend/src/useWorkOrderCustomerPhone";
import { api } from "./api";
import { useAppearance } from "./appearance";
import { Button, Card, Copy, Field, Notice } from "./ui";

const useWorkOrderCustomerPhone = createWorkOrderCustomerPhoneHook({ useCallback, useEffect, useRef, useState });

export function WorkOrderCustomerPhoneEditor({ orderId, session }: { orderId: string; session: string }) {
  const { t } = useAppearance();
  const read = useCallback(() => api.workOrderCustomerPhone(session, orderId), [session, orderId]);
  const write = useCallback((payload: WorkOrderCustomerPhoneUpdate) => api.updateWorkOrderCustomerPhone(session, orderId, payload), [session, orderId]);
  const phone = useWorkOrderCustomerPhone(read, write);

  return <Card form>
    <Field label={t("orders.customerPhoneOptional")} value={phone.input} onChangeText={phone.edit}
      editable={phone.saved !== undefined && !phone.saving && !phone.needsReload}
      maxLength={40} keyboardType="phone-pad" placeholder="+90 5XX XXX XX XX" />
    {phone.invalid ? <Notice message={t("orders.customerPhoneInvalid")} /> : <Copy small>{t("orders.customerPhoneEditHelp")}</Copy>}
    {phone.feedback === "saved" ? <Copy small>{t("orders.customerPhone.saved")}</Copy>
      : phone.feedback && <Notice message={t(`orders.customerPhone.${phone.feedback}`)} />}
    {phone.saved === undefined && !phone.needsReload && <Copy small>{t("common.loading")}</Copy>}
    {phone.needsReload ? <Button label={t("common.refresh")} secondary onPress={phone.reload} />
      : <Button label={t("orders.customerPhoneSave")} secondary busy={phone.saving} disabled={!phone.canSave}
        onPress={() => void phone.save()} />}
  </Card>;
}
