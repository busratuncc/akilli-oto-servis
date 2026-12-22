import { useEffect, useRef, useState } from "react";
import { Bell, TriangleAlert } from "lucide-react";

import { api, ApiError } from "../api";
import { useI18n } from "../i18n";
import type { WorkshopPartReminder } from "../types";
import { formatDate } from "../utils";
import { newClientRequestId } from "../workOrderDraft";

export const UNREAD_REMINDER_WARNING_AGE_MS = 60 * 60_000;

function formatReminderAge(minutes: number, language: "tr" | "en") {
  const formatter = new Intl.RelativeTimeFormat(language, { numeric: "always" });
  if (minutes >= 1440) return formatter.format(-Math.floor(minutes / 1440), "day");
  if (minutes >= 60) return formatter.format(-Math.floor(minutes / 60), "hour");
  return formatter.format(-minutes, "minute");
}

export function PartNotificationReminderButton({ orderId, receiptId, lastReminder, canSend, showWaitWarning, onChanged, notify }: {
  orderId: string;
  receiptId: string;
  lastReminder?: WorkshopPartReminder | null;
  canSend: boolean;
  showWaitWarning: boolean;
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
  const [clock, setClock] = useState(Date.now);
  const latest = sent && (!lastReminder || Date.parse(sent.reminded_at) > Date.parse(lastReminder.reminded_at)) ? sent : lastReminder;
  const remindedAt = latest ? Date.parse(latest.reminded_at) : 0;
  const deadline = latest ? Date.parse(latest.can_remind_at) : 0;
  const now = Math.max(clock, Date.now());
  const waiting = canSend && deadline > now;
  const elapsedMinutes = Math.floor(Math.max(0, now - remindedAt) / 60_000);

  useEffect(() => {
    if (!remindedAt) return;
    const now = Date.now();
    const nextMinute = remindedAt + (elapsedMinutes + 1) * 60_000;
    const nextUpdate = waiting ? Math.min(nextMinute, deadline) : nextMinute;
    const timer = window.setTimeout(() => setClock(Date.now()), Math.max(0, nextUpdate - now));
    return () => window.clearTimeout(timer);
  }, [deadline, elapsedMinutes, remindedAt, waiting]);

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
      {" · "}<span>{elapsedMinutes === 0 ? t("partsReady.justNow") : formatReminderAge(elapsedMinutes, language)}</span>
    </small>}
    {showWaitWarning && canSend && latest && now - remindedAt >= UNREAD_REMINDER_WARNING_AGE_MS && <span className="queue-notification-state queue-part-wait-warning">
      <TriangleAlert size={14} aria-hidden="true" /> {t("partsReady.unreadHourWarning")}
    </span>}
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
