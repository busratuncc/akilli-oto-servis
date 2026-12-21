import { MessageCircle } from "lucide-react";
import { useRef, useState } from "react";
import { Link } from "react-router-dom";

import { api, ApiError } from "../api";
import { useI18n } from "../i18n";
import { hasMobilePanel } from "../mobilePanel";
import { formatDateOnly } from "../utils";

export function DeliveryDelayWhatsApp({ orderId }: { orderId: string }) {
  const { language, t } = useI18n();
  const inFlight = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function share() {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError("");
    // Reserve the tab during the click so the browser can open it after the request.
    const tab = hasMobilePanel() ? null : window.open("about:blank", "_blank");
    if (tab) tab.opener = null;

    try {
      const update = await api.deliveryDelayShare(orderId);
      const lines = [t("delay.shareMessage")];
      if (update.expected_delivery_on) {
        const date = formatDateOnly(update.expected_delivery_on, language);
        const time = update.expected_delivery_time?.slice(0, 5);
        lines.push(t("delay.shareDate", { date: time ? `${date} · ${time}` : date }));
      }
      if (update.note) lines.push(update.note);
      lines.push(t("delay.shareLink"), update.tracking_url);
      const recipient = update.whatsapp_recipient;
      const phonePath = recipient && /^[1-9][0-9]{7,14}$/.test(recipient) ? recipient : "";
      const url = `https://wa.me/${phonePath}?text=${encodeURIComponent(lines.join("\n"))}`;
      if (tab && !tab.closed) tab.location.replace(url);
      else if (!tab) window.location.assign(url);
    } catch (requestError) {
      tab?.close();
      setError(t(requestError instanceof ApiError && requestError.status === 409 ? "delay.shareUnavailable" : "delay.shareError"));
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  return <div className="queue-whatsapp">
    <button type="button" className="secondary-button queue-reschedule" disabled={busy} onClick={() => void share()}>
      <MessageCircle size={16} aria-hidden="true" /> {t(busy ? "delay.sharePreparing" : "delay.shareWhatsApp")}
    </button>
    <Link className="ghost-button queue-reschedule" to={`/work-orders?order=${orderId}#customer-notifications`}>
      {t("customerNotification.history")}
    </Link>
    {error && <small className="inline-warning" role="alert">{error}</small>}
  </div>;
}
