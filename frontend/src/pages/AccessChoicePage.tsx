import { ArrowRight, CarFront, LayoutDashboard, Languages, Moon, Sun, Wrench } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import { useI18n } from "../i18n";
import { useTheme } from "../theme";
import "./customerPortal.css";

export function AccessShell({ children, actions }: { children: ReactNode; actions?: ReactNode }) {
  const { language, setLanguage, t } = useI18n();
  const { theme, toggleTheme } = useTheme();
  return <main className="customer-shell">
    <header className="customer-header">
      <Link to="/" className="customer-brand"><span className="brand-mark"><Wrench size={21} /></span>{t("release.appName")}</Link>
      <div className="customer-controls">
        <label className="compact-select"><Languages size={16} />
          <select aria-label={t("common.language")} value={language} onChange={(event) => setLanguage(event.target.value as "tr" | "en")}>
            <option value="tr">TR</option><option value="en">EN</option>
          </select>
        </label>
        <button className="icon-button" type="button" onClick={toggleTheme} aria-label={t(theme === "dark" ? "common.light" : "common.dark")}>
          {theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}
        </button>
        {actions}
      </div>
    </header>
    {children}
    <footer className="customer-footer"><Link to="/privacy">{t("release.privacy")}</Link></footer>
  </main>;
}

export function AccessChoicePage() {
  const { t } = useI18n();
  return <AccessShell>
    <section className="access-choice" aria-labelledby="access-choice-title">
      <h1 id="access-choice-title">{t("customer.chooseTitle")}</h1>
      <p>{t("customer.chooseDescription")}</p>
      <div className="access-options">
        <Link to="/customer" className="access-option access-option-customer">
          <span className="access-icon"><CarFront size={27} /></span>
          <h2>{t("customer.signIn")}</h2>
          <p>{t("customer.optionDescription")}</p>
          <span className="access-option-action">{t("customer.openPortal")} <ArrowRight size={17} /></span>
        </Link>
        <Link to="/workshop-login" className="access-option">
          <span className="access-icon"><LayoutDashboard size={25} /></span>
          <h2>{t("customer.workshopSignIn")}</h2>
          <p>{t("customer.workshopDescription")}</p>
          <span className="access-option-action">{t("customer.openWorkshop")} <ArrowRight size={17} /></span>
        </Link>
      </div>
    </section>
  </AccessShell>;
}
