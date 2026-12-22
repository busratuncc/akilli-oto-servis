import { useEffect, useRef, useState } from "react";
import { Bell } from "lucide-react";

import { api, ApiError } from "../api";
import { useI18n } from "../i18n";
import type { WorkshopPartReminder } from "../types";
import { formatDate } from "../utils";
import { newClientRequestId } from "../workOrderDraft";

export function PartNotificationReminderButton({ orderId, receiptId, lastReminder, canSend, onChanged, notify }: {
  orderId: string;
  receiptId: string;
  lastReminder?: WorkshopPartReminder | null;
  canSend: boolean;
  onChanged: () => Promise<void>;
  notify: (message: string) => void;
}) {
  const { t, language } = useI18n();
  const requestId = useRef<string | null>(null);
  const inFlight = useRef(false);
  const [confirming, setConfirming] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [sent, setSent] = useState<WorkshopPartReminder | null>(null);
  const [expiredDeadline, setExpiredDeadline] = useState(0);
  const latest = sent && (!lastReminder || Date.parse(sent.reminded_at) > Date.parse(lastReminder.reminded_at)) ? sent : lastReminder;
  const deadline = latest ? Date.parse(latest.can_remind_at) : 0;
  const waiting = canSend && deadline > Date.now() && deadline !== expiredDeadline;

  useEffect(() => {
    if (!waiting) return;
    const timer = window.setTimeout(() => setExpiredDeadline(deadline), Math.max(0, deadline - Date.now()));
    return () => window.clearTimeout(timer);
  }, [deadline, waiting]);

  async function send() {
    if (!canSend || deadline > Date.now() || inFlight.current) return;
    inFlight.current = true;
    setSaving(true);
    setError("");
    try {
      requestId.current ??= newClientRequestId();
      setSent(await api.remindPartNotification(orderId, receiptId, requestId.current));
      requestId.current = null;
      setConfirming(false);
      notify(t("partsReady.reminderSent"));
      void onChanged();
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 429) {
        setConfirming(false);
        setError(t("partsReady.reminderCooldown"));
        await onChanged();
      } else if (failure instanceof ApiError && [404, 409].includes(failure.status)) {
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
    {latest && <small className="queue-part-last-reminder">
      {t("partsReady.lastReminder")} · {latest.actor_name ?? t("partsReady.unknownSender")} ·{" "}
      <time dateTime={latest.reminded_at}>{formatDate(latest.reminded_at, language, "Europe/Istanbul")}</time>
    </small>}
    {waiting && latest && <small>{t("partsReady.nextReminderAt")} ·{" "}
      <time dateTime={latest.can_remind_at}>{formatDate(latest.can_remind_at, language, "Europe/Istanbul")}</time>
    </small>}
    {canSend && (confirming ? <>
      <small>{t("partsReady.remindHelp")}</small>
      <div className="procurement-actions">
        <button type="button" className="primary-button" disabled={saving || waiting} onClick={() => void send()}>
          {t(saving ? "common.saving" : "partsReady.remindConfirm")}
        </button>
        <button type="button" className="ghost-button" disabled={saving}
          onClick={() => { setConfirming(false); setError(""); }}>{t("common.cancel")}</button>
      </div>
    </> : <button type="button" className="ghost-button" disabled={waiting} onClick={() => { setConfirming(true); setError(""); }}>
      <Bell size={15} aria-hidden="true" /> {t("partsReady.remind")}
    </button>)}
    {error && (!waiting || confirming) && <small role="alert" className="inline-warning">{error}</small>}
  </>;
}
