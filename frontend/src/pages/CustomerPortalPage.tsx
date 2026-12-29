import { ArrowLeft, ArrowUpRight, CarFront, ClipboardList, Link2, LogOut, Mail, Plus, RefreshCw, Trash2 } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { Link, Route, Routes, useNavigate, useParams } from "react-router-dom";

import { ApiError } from "../api";
import { CustomerNotifications } from "../components/CustomerNotifications";
import { PdfDownloadButton } from "../components/PdfDownloadButton";
import { customerApi, customerError, parseSharedLink, type CustomerInvoice, type CustomerInvoiceDetails, type CustomerSavedLink, type CustomerVehicle } from "../customerPortal";
import { useI18n } from "../i18n";
import { formatCurrency, formatDate, formatDateOnly } from "../utils";
import { AccessShell } from "./AccessChoicePage";

export default function CustomerPortalPage() {
  const { t } = useI18n();
  const [profile, setProfile] = useState<{ email: string } | null>();
  const [loadError, setLoadError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [loggedOut, setLoggedOut] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    void customerApi.profile(controller.signal).then(setProfile).catch((problem: unknown) => {
      if (controller.signal.aborted) return;
      if (problem instanceof ApiError && problem.status === 401) setProfile(null);
      else setLoadError(true);
    });
    return () => controller.abort();
  }, [attempt]);

  if (profile) return <Routes>
    <Route path="/customer" element={<SavedServices email={profile.email} onSignedOut={() => { setLoggedOut(true); setProfile(null); }} />} />
    <Route path="/customer/invoices/:invoiceId" element={<CustomerInvoicePage />} />
  </Routes>;
  return <AccessShell>
    <section className="customer-auth-card" aria-labelledby="customer-sign-in-title">
      <Link className="customer-back" to="/"><ArrowLeft size={16} />{t("customer.backToChoice")}</Link>
      <span className="access-icon"><Mail size={24} /></span>
      <h1 id="customer-sign-in-title">{t("customer.signIn")}</h1>
      {loadError ? <>
        <p role="alert">{t("customer.loadFailed")}</p>
        <button className="ghost-button" type="button" onClick={() => { setLoadError(false); setAttempt((value) => value + 1); }}>{t("common.refresh")}</button>
      </> : profile === undefined ? <p role="status">{t("common.loading")}</p>
        : <CustomerLogin onSignIn={setProfile} signedOut={loggedOut} />}
    </section>
  </AccessShell>;
}

function CustomerLogin({ onSignIn, signedOut }: { onSignIn: (profile: { email: string }) => void; signedOut: boolean }) {
  const { t, language } = useI18n();
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [resent, setResent] = useState(false);

  async function sendCode() {
    setBusy(true);
    setError("");
    setResent(false);
    try {
      await customerApi.requestCode(email.trim(), language);
      setResent(sent);
      setSent(true);
      setCode("");
    } catch (problem) {
      setError(customerError(problem, "customer.codeSendFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (!sent) return sendCode();
    setBusy(true);
    setError("");
    setResent(false);
    try {
      onSignIn(await customerApi.verify(email.trim(), code, language));
    } catch (problem) {
      setError(customerError(problem, "customer.badCode"));
    } finally {
      setBusy(false);
    }
  }

  return <>
    <p>{t(sent ? "customer.codeSent" : "customer.loginDescription", { email })}</p>
    {signedOut && !sent && <p role="status">{t("customer.signedOut")}</p>}
    <form className="customer-form" onSubmit={(event) => void submit(event)}>
      {sent ? <label>{t("login.code")}<input key="code" value={code} onChange={(event) => setCode(event.target.value.replace(/\D/g, ""))}
        inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} required disabled={busy} /></label>
        : <label>{t("login.email")}<input key="email" type="email" value={email} onChange={(event) => setEmail(event.target.value)}
          autoComplete="email" maxLength={254} required disabled={busy} /></label>}
      {error && <p className="card-form-error" role="alert">{t(error)}</p>}
      {resent && <p role="status">{t("customer.codeResent")}</p>}
      <button className="primary-button" type="submit" disabled={busy || (sent && code.length !== 6)}>
        {t(sent ? (busy ? "login.verifying" : "login.verify") : (busy ? "customer.sendingCode" : "customer.sendCode"))}
      </button>
      {sent && <div className="customer-auth-actions">
        <button className="text-button" type="button" disabled={busy} onClick={() => { setSent(false); setCode(""); setError(""); setResent(false); }}>{t("customer.changeEmail")}</button>
        <button className="text-button" type="button" disabled={busy} onClick={() => void sendCode()}>{t("customer.resendCode")}</button>
      </div>}
    </form>
  </>;
}

function SavedServices({ email, onSignedOut }: { email: string; onSignedOut: () => void }) {
  const { t } = useI18n();
  const navigate = useNavigate();
  const [links, setLinks] = useState<CustomerSavedLink[]>([]);
  const [vehicles, setVehicles] = useState<CustomerVehicle[]>();
  const [value, setValue] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(true);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    void Promise.all([customerApi.vehicles(controller.signal), customerApi.links(controller.signal)]).then(([ownVehicles, savedLinks]) => {
      if (controller.signal.aborted) return;
      setVehicles(ownVehicles);
      setLinks(savedLinks);
    }).catch((problem: unknown) => {
      if (!controller.signal.aborted) setError(customerError(problem, "customer.loadFailed"));
    }).finally(() => { if (!controller.signal.aborted) setBusy(false); });
    return () => controller.abort();
  }, [attempt]);

  async function run(action: () => Promise<void>, fallback: string) {
    if (busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
    } catch (problem) {
      setError(customerError(problem, fallback));
    } finally {
      setBusy(false);
    }
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setNotice("");
    const link = parseSharedLink(value);
    if (!link) { setError("customer.invalidLink"); return; }
    void run(async () => {
      const saved = await customerApi.save(link);
      setLinks((current) => [saved, ...current.filter(({ id }) => id !== saved.id)]);
      setValue("");
      setNotice("customer.linkSaved");
    }, "customer.saveFailed");
  }

  function open(link: CustomerSavedLink) {
    void run(async () => {
      try {
        const { path } = await customerApi.open(link.id);
        navigate(path, { state: { fromCustomerPortal: true } });
      } catch (problem) {
        if (problem instanceof ApiError && problem.status === 404) {
          setLinks((current) => current.map((item) => item.id === link.id ? { ...item, available: false } : item));
        }
        throw problem;
      }
    }, "customer.loadFailed");
  }

  function remove(link: CustomerSavedLink) {
    void run(async () => {
      await customerApi.remove(link.id);
      setLinks((current) => current.filter(({ id }) => id !== link.id));
      setNotice("customer.linkRemoved");
    }, "customer.removeFailed");
  }

  return <AccessShell actions={<><CustomerNotifications key={email} refreshKey={attempt} />
    <button className="icon-button" title={t("common.logout")} aria-label={t("common.logout")} type="button"
    disabled={busy} onClick={() => void run(async () => { await customerApi.logout(); onSignedOut(); }, "customer.logoutFailed")}>
    <LogOut size={18} />
  </button></>}>
    <div className="customer-dashboard">
      <div className="customer-dashboard-heading">
        <div><h1>{t("customer.dashboard")}</h1><p>{email}</p></div>
        <button className="ghost-button" type="button" disabled={busy} onClick={() => { setBusy(true); setError(""); setAttempt((value) => value + 1); }}>
          <RefreshCw size={16} />{t("common.refresh")}
        </button>
      </div>
      <div className="customer-messages">
        {error && <p className="card-form-error" role="alert">{t(error)}</p>}
        {notice && <p role="status">{t(notice)}</p>}
      </div>
      <section className="customer-vehicles" aria-labelledby="customer-vehicles-title" aria-busy={busy}>
        <h2 id="customer-vehicles-title">{t("customer.myVehicles")}</h2>
        {vehicles?.length ? <div className="customer-vehicle-list">{vehicles.map((vehicle) =>
          <CustomerVehicleCard key={vehicle.id} vehicle={vehicle} />)}</div>
          : <div className="customer-empty"><CarFront size={25} />
            <p>{t(vehicles === undefined ? (error ? "customer.loadFailed" : "common.loading") : "customer.noAssignedVehicles")}</p>
          </div>}
      </section>
      <details className="customer-legacy">
        <summary>{t("customer.savedTitle")}</summary>
        <section className="customer-add" aria-labelledby="customer-add-title">
        <span className="access-icon"><Link2 size={22} /></span>
        <div>
          <h2 id="customer-add-title">{t("customer.addTitle")}</h2>
          <p>{t("customer.addDescription")}</p>
          <form onSubmit={save} className="customer-link-form">
            <label className="sr-only" htmlFor="customer-service-link">{t("customer.linkLabel")}</label>
            <input id="customer-service-link" placeholder={t("customer.linkLabel")} required maxLength={1000} value={value}
              onChange={(event) => setValue(event.target.value)} inputMode="url" autoComplete="off" spellCheck={false} disabled={busy} />
            <button className="primary-button" type="submit" disabled={busy}><Plus size={17} />{t("customer.saveLink")}</button>
          </form>
        </div>
        </section>
      <section aria-label={t("customer.savedTitle")} aria-busy={busy}>
        {links.length ? <ul className="customer-items">{links.map((link) => <li key={link.id} className="customer-item">
          <span className="access-icon">{link.kind === "tracking" ? <CarFront size={23} /> : <ClipboardList size={23} />}</span>
          <div className="customer-item-text">
            <span className="customer-item-kind">{t(`customer.kind.${link.kind}`)}</span>
            <h3>{link.available ? `${link.vehicle} · ${link.vehicle_code}` : t("customer.linkUnavailable")}</h3>
            {link.available && <p>{link.workshop} · {link.reference}</p>}
            {link.available && link.status && <span className="customer-item-status">
              {t(`${link.kind === "tracking" ? "tracking" : "estimate"}.status.${link.status}`)}
            </span>}
          </div>
          <div className="customer-item-actions">
            {link.available && <button type="button" className="ghost-button" disabled={busy} onClick={() => open(link)}>
              {t(link.kind === "tracking" ? "customer.openTracking" : "customer.openEstimate")}<ArrowUpRight size={16} />
            </button>}
            <button type="button" className="icon-button" aria-label={t("customer.removeLink")} title={t("customer.removeLink")}
              disabled={busy} onClick={() => remove(link)}><Trash2 size={17} /></button>
          </div>
        </li>)}</ul> : <div className="customer-empty"><ClipboardList size={25} />
          <p>{t(busy ? "common.loading" : "customer.empty")}</p>
        </div>}
      </section>
      </details>
    </div>
  </AccessShell>;
}

function CustomerVehicleCard({ vehicle }: { vehicle: CustomerVehicle }) {
  const { t, language } = useI18n();
  return <article className="customer-vehicle-card">
    <header><span className="access-icon"><CarFront size={23} /></span><div>
      <h3>{vehicle.description}</h3><p>{vehicle.code} · {vehicle.workshop}</p>
    </div></header>
    <div className="customer-vehicle-sections">
      <section aria-label={t("customer.serviceHistory")}>
        <h4>{t("customer.serviceHistory")}</h4>
        <ul>{vehicle.visits.map((visit) => <li key={visit.id}>
          <Link to={`/service-tracking/${visit.id}`}>
            <span><strong>{visit.reference}</strong><small>{formatDate(visit.created_at, language)} · {t(`tracking.status.${visit.status}`)}</small></span>
            <ArrowUpRight size={16} aria-hidden="true" />
          </Link>
        </li>)}</ul>
      </section>
      <section aria-label={t("customer.myEstimates")}>
        <h4>{t("customer.myEstimates")}</h4>
        {vehicle.estimates.length ? <ul>{vehicle.estimates.map((offer) => <li key={offer.id}>
          <Link to={`/estimate-approval/${offer.id}`} className="customer-estimate-link">
            <span><strong>{offer.number}</strong>
              <span className="customer-estimate-summary">
                <span className={`estimate-status estimate-status-${offer.status}`}>{t(`estimate.status.${offer.status}`)}</span>
                <small>{formatCurrency(offer.total, language, offer.currency)}</small>
              </span>
            </span>
            <span className="customer-estimate-action">{t(offer.can_respond ? "customer.respondToEstimate" : "customer.openEstimate")}<ArrowUpRight size={16} aria-hidden="true" /></span>
          </Link>
        </li>)}</ul> : <p>{t("customer.noEstimates")}</p>}
      </section>
    </div>
    <CustomerInvoices invoices={vehicle.invoices ?? []} />
  </article>;
}

function CustomerInvoices({ invoices }: { invoices: CustomerInvoice[] }) {
  const { language, t } = useI18n();
  return <section className="customer-invoices" aria-label={t("customer.myInvoices")}>
    <h4>{t("customer.myInvoices")}</h4>
    {invoices.length ? <ul className="customer-invoice-list">{invoices.map((invoice) => <li key={invoice.id} className="customer-invoice">
      <div className="customer-invoice-reference">
        <Link to={`/customer/invoices/${invoice.id}`}><strong>{invoice.number}</strong><ArrowUpRight size={14} aria-hidden="true" /></Link>
        <small>{formatDate(invoice.issued_at, language, "Europe/Istanbul")}</small>
        {invoice.due_date && <small>{t("customer.invoiceDue", { date: formatDateOnly(invoice.due_date, language) })}</small>}
        <span className={`invoice-status status-${invoice.status}`}>{t(`finance.status.${invoice.status}`)}</span>
      </div>
      <CustomerInvoiceAmounts invoice={invoice} />
      <div className="customer-invoice-download"><PdfDownloadButton label={t("customer.invoicePdf")}
        pdfPath={(locale) => `/customer/invoices/${invoice.id}/pdf?language=${locale}`} /></div>
    </li>)}</ul> : <p>{t("customer.noInvoices")}</p>}
  </section>;
}

function CustomerInvoiceAmounts({ invoice }: { invoice: CustomerInvoice }) {
  const { language, t } = useI18n();
  return <dl className="customer-invoice-amounts">
    <div><dt>{t("finance.total")}</dt><dd>{formatCurrency(invoice.total, language, invoice.currency)}</dd></div>
    <div><dt>{t("finance.paid")}</dt><dd>{formatCurrency(invoice.paid, language, invoice.currency)}</dd></div>
    <div><dt>{t("customer.invoiceBalance")}</dt><dd>{formatCurrency(invoice.balance_due, language, invoice.currency)}</dd></div>
  </dl>;
}

function CustomerInvoicePage() {
  const { invoiceId = "" } = useParams();
  const { language, t } = useI18n();
  const [result, setResult] = useState<{ id: string; invoice?: CustomerInvoiceDetails; error?: string }>();
  const [attempt, setAttempt] = useState(0);
  const current = result?.id === invoiceId ? result : undefined;
  const invoice = current?.invoice;
  useEffect(() => {
    const controller = new AbortController();
    void customerApi.invoice(invoiceId, controller.signal).then((record) => {
      if (!controller.signal.aborted) setResult({ id: invoiceId, invoice: record });
    }).catch((problem: unknown) => {
      if (controller.signal.aborted) return;
      const error = problem instanceof ApiError && [404, 422].includes(problem.status)
        ? "customer.invoiceUnavailable" : customerError(problem, "customer.loadFailed");
      setResult({ id: invoiceId, error });
    });
    return () => controller.abort();
  }, [attempt, invoiceId]);

  return <AccessShell>
    <div className="customer-dashboard customer-invoice-page">
      <Link className="customer-back" to="/customer"><ArrowLeft size={16} />{t("customer.backToPortal")}</Link>
      {invoice ? <>
        <div className="customer-dashboard-heading">
          <div><h1>{t("finance.invoiceDetails")}</h1><p>{invoice.workshop} · {invoice.vehicle} · {invoice.vehicle_code}</p></div>
          <PdfDownloadButton label={t("customer.invoicePdf")} pdfPath={(locale) => `/customer/invoices/${invoice.id}/pdf?language=${locale}`} />
        </div>
        <section className="customer-vehicle-card" aria-label={invoice.number}>
          <div className="customer-invoice-reference">
            <strong>{invoice.number}</strong>
            <time dateTime={invoice.issued_at}>{formatDate(invoice.issued_at, language, "Europe/Istanbul")}</time>
            {invoice.due_date && <small>{t("customer.invoiceDue", { date: formatDateOnly(invoice.due_date, language) })}</small>}
            <span className={`invoice-status status-${invoice.status}`}>{t(`finance.status.${invoice.status}`)}</span>
          </div>
          <CustomerInvoiceAmounts invoice={invoice} />
          <ul className="customer-invoice-lines" aria-label={t("customer.invoiceItems")}>
            {invoice.line_items.map((line) => <li key={line.id}>
              <div>
                <strong>{line.description}</strong>
                <small>{line.quantity} × {formatCurrency(line.unit_price, language, invoice.currency)} · {t("finance.vatAtRate", { rate: Number(line.tax_rate) })}</small>
              </div>
              <strong>{formatCurrency(line.line_total, language, invoice.currency)}</strong>
            </li>)}
          </ul>
          <dl className="customer-invoice-amounts">
            {invoice.tax_breakdown.map((group) => <div key={group.tax_rate}>
              <dt>{t("finance.vatAtRate", { rate: Number(group.tax_rate) })}</dt>
              <dd>{formatCurrency(group.tax_amount, language, invoice.currency)}</dd>
            </div>)}
          </dl>
        </section>
      </> : current?.error ? <>
        <p className="card-form-error" role="alert">{t(current.error)}</p>
        {current.error === "customer.loadFailed" && <button type="button" className="ghost-button" onClick={() => {
          setResult(undefined);
          setAttempt((value) => value + 1);
        }}>{t("common.refresh")}</button>}
      </> : <p role="status">{t("common.loading")}</p>}
    </div>
  </AccessShell>;
}
