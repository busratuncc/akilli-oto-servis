import { useRef, useState } from "react";
import { Bell } from "lucide-react";

import { api, ApiError } from "../api";
import { useI18n } from "../i18n";
import { newClientRequestId } from "../workOrderDraft";

export function PartNotificationReminderButton({ orderId, receiptId, onChanged, notify }: {
  orderId: string;
  receiptId: string;
  onChanged: () => Promise<void>;
  notify: (message: string) => void;
}) {
  const { t } = useI18n();
  const requestId = useRef<string | null>(null);
  const inFlight = useRef(false);
  const [confirming, setConfirming] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function send() {
    if (inFlight.current) return;
    inFlight.current = true;
    setSaving(true);
    setError("");
    try {
      requestId.current ??= newClientRequestId();
      await api.remindPartNotification(orderId, receiptId, requestId.current);
      requestId.current = null;
      setConfirming(false);
      notify(t("partsReady.reminderSent"));
    } catch (failure) {
      if (failure instanceof ApiError && [404, 409].includes(failure.status)) {
        setError(failure.message);
        await onChanged();
      } else {
        setError(t("partsReady.reminderError"));
      }
    } finally {
      inFlight.current = false;
      setSaving(false);
    }
  }

  return <>
    {confirming ? <>
      <small>{t("partsReady.remindHelp")}</small>
      <div className="procurement-actions">
        <button type="button" className="primary-button" disabled={saving} onClick={() => void send()}>
          {t(saving ? "common.saving" : "partsReady.remindConfirm")}
        </button>
        <button type="button" className="ghost-button" disabled={saving}
          onClick={() => { setConfirming(false); setError(""); }}>{t("common.cancel")}</button>
      </div>
    </> : <button type="button" className="ghost-button" onClick={() => setConfirming(true)}>
      <Bell size={15} aria-hidden="true" /> {t("partsReady.remind")}
    </button>}
    {error && <small role="alert" className="inline-warning">{error}</small>}
  </>;
}
