import { type PropsWithChildren, useEffect } from "react";
import { ArrowLeft } from "lucide-react";
import { useLocation, useNavigate } from "react-router-dom";

import { useI18n } from "../i18n";
import { hasMobilePanel } from "../mobilePanel";

export function useCreationPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const separate = hasMobilePanel();
  const query = new URLSearchParams(location.search);
  const mode = separate ? query.get("create") : null;

  function open(form: string, values: Record<string, string> = {}) {
    const search = new URLSearchParams(location.search);
    search.set("create", form);
    for (const [key, value] of Object.entries(values)) search.set(key, value);
    void navigate({ search: search.toString() }, { state: { fromCreationList: true } });
  }

  function close() {
    if ((window.history.state?.key ?? "default") !== location.key) return;
    if (location.state?.fromCreationList) {
      void navigate(-1);
      return;
    }
    const search = new URLSearchParams(location.search);
    search.delete("create");
    search.delete("sourceReminder");
    search.delete("record");
    search.delete("newInvoiceFor");
    void navigate({ search: search.toString() }, { replace: true });
  }

  return { separate, mode, sourceReminderId: query.get("sourceReminder"), recordId: query.get("record"), open, close };
}

export function CreationPage({ title, onBack, busy, children }: PropsWithChildren<{
  title: string;
  onBack: () => void;
  busy?: boolean;
}>) {
  const { language } = useI18n();
  useEffect(() => { window.scrollTo(0, 0); }, []);
  return <div className="page-stack">
    <section className="page-title-row">
      <h2>{title}</h2>
      <button type="button" className="ghost-button" disabled={busy} onClick={onBack}>
        <ArrowLeft size={17} /> {language === "tr" ? "Geri" : "Back"}
      </button>
    </section>
    {children}
  </div>;
}
