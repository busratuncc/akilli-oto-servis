import { useEffect, useState, type FormEvent } from "react";

import { api, ApiError } from "../api";
import { useI18n } from "../i18n";

export function WorkOrderCustomerEmailEditor({ orderId }: { orderId: string }) {
  const { t } = useI18n();
  const [email, setEmail] = useState<string | null>();
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(true);
  const [problem, setProblem] = useState("");
  const [saved, setSaved] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    void api.workOrderCustomerEmail(orderId).then(({ customer_email }) => {
      if (!active) return;
      setEmail(customer_email);
      setInput(customer_email ?? "");
    }).catch(() => { if (active) setProblem("orders.customerEmailLoadError"); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [orderId, attempt]);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const next = input.trim() || null;
    if (busy || email === undefined || email === next) return;
    setBusy(true);
    setProblem("");
    setSaved(false);
    try {
      const { customer_email } = await api.updateWorkOrderCustomerEmail(orderId, next, email);
      setEmail(customer_email);
      setInput(customer_email ?? "");
      setSaved(true);
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        setEmail(undefined);
        setProblem("orders.customerEmailConflict");
      } else setProblem("orders.customerEmailSaveError");
    } finally {
      setBusy(false);
    }
  }

  return <section className="order-review-panel">
    <h4>{t("orders.customerEmailTitle")}</h4>
    <p className="panel-copy">{t("orders.customerEmailEditHelp")}</p>
    {problem && <p className="inline-warning" role="alert">{t(problem)}</p>}
    {saved && <p role="status">{t("orders.customerEmailSaved")}</p>}
    {email === undefined ? <button type="button" className="ghost-button" disabled={busy} onClick={() => {
      setBusy(true); setProblem(""); setAttempt((value) => value + 1);
    }}>{t(busy ? "common.loading" : "common.refresh")}</button> : <form className="customer-link-form" onSubmit={(event) => void save(event)}>
      <input aria-label={t("orders.customerEmailTitle")} type="email" maxLength={254} autoComplete="off" value={input} disabled={busy}
        onChange={(event) => { setInput(event.target.value); setSaved(false); }} />
      <button type="submit" className="secondary-button" disabled={busy || (input.trim() || null) === email}>{t("orders.customerEmailSave")}</button>
    </form>}
  </section>;
}
