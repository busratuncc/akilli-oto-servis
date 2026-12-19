import { CreationPage, useCreationPage } from "../components/CreationPage";
import { FormEvent, useCallback, useEffect, useState } from "react";

import { api } from "../api";
import { useI18n } from "../i18n";
import type { AuthUser, StaffRole, TeamInvite, TeamMember } from "../types";
import { formatDate } from "../utils";

export function TeamJoinPage({ user, onJoined }: { user: AuthUser; onJoined: (user: AuthUser) => void }) {
  const { t } = useI18n();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const token = new URLSearchParams(window.location.hash.slice(1)).get("token");
  async function join() {
    if (!token) return;
    setBusy(true);
    setError("");
    try {
      onJoined((await api.acceptTeamInvite(token)).user);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t("team.error"));
    } finally {
      setBusy(false);
    }
  }
  return <section className="panel settings-form">
    <h2>{t("team.join")}</h2>
    <p>{t("team.joinAs", { email: user.email })}</p>
    {token ? <button className="primary-button" disabled={busy} onClick={() => void join()}>{t("team.join")}</button> : <p>{t("team.invalidInvite")}</p>}
    {error && <p className="inline-warning" role="alert">{error}</p>}
  </section>;
}

export function TeamPage() {
  const { t, language } = useI18n();
  const creation = useCreationPage();
  const [members, setMembers] = useState<TeamMember[]>([]);
  const [invites, setInvites] = useState<TeamInvite[]>([]);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<StaffRole>("mechanic");
  const [link, setLink] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [removeId, setRemoveId] = useState("");
  const [copied, setCopied] = useState(false);

  const load = useCallback(async () => {
    const [people, invitations] = await Promise.all([api.teamMembers(), api.teamInvitations()]);
    setMembers(people);
    setInvites(invitations);
  }, []);
  useEffect(() => {
    const refresh = () => { void load().catch(() => setError(t("team.error"))); };
    refresh();
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, [load, t]);

  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await action();
      await load();
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t("team.error"));
    } finally {
      setBusy(false);
    }
  }

  function invite(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      const result = await api.inviteTeamMember(email.trim(), role);
      setLink(result.url);
      setEmail("");
      setCopied(false);
    });
  }

  const inviteForm = <section className="panel form-panel">
      <form className="settings-form" onSubmit={invite}>
        <label>{t("login.email")}<input required type="email" value={email} onChange={(event) => setEmail(event.target.value)} /></label>
        <label>{t("team.role")}<select value={role} onChange={(event) => setRole(event.target.value as StaffRole)}>
          <option value="mechanic">{t("team.mechanic")}</option><option value="advisor">{t("team.advisor")}</option>
        </select></label>
        <button className="primary-button" disabled={busy}>{t("team.invite")}</button>
        {link && <div className="share-link-box">
          <label>{t("team.link")}<input readOnly value={link} onFocus={(event) => event.target.select()} /></label>
          <button type="button" className="ghost-button" onClick={() => void navigator.clipboard.writeText(link)
            .then(() => setCopied(true)).catch(() => setError(t("estimate.copyError")))}>{t(copied ? "estimate.linkCopied" : "estimate.copy")}</button>
          <small>{t("team.linkHelp")}</small>
        </div>}
      </form>
      {error && <p className="inline-warning" role="alert">{error}</p>}
    </section>;

  if (creation.mode === "invitation") {
    return <CreationPage title={t("team.invite")} onBack={creation.close} busy={busy}>{inviteForm}</CreationPage>;
  }

  return <div className="page-stack">
    <section className="page-title-row">
      <div><h2>{t("team.title")}</h2><p>{t("team.help")}</p></div>
      {creation.separate ? <div className="form-actions">
        <button className="primary-button" disabled={busy} onClick={() => {
          setLink("");
          setCopied(false);
          setError("");
          creation.open("invitation");
        }}>{t("team.invite")}</button>
        <button className="ghost-button" disabled={busy} onClick={() => void run(async () => undefined)}>{t("common.refresh")}</button>
      </div> : <button className="ghost-button" disabled={busy} onClick={() => void run(async () => undefined)}>{t("common.refresh")}</button>}
    </section>
    {creation.separate ? (error && <p className="inline-warning" role="alert">{error}</p>) : inviteForm}
    <section className="panel">
      <h3>{t("team.members")}</h3>
      {members.length === 0 && <p>{t("team.empty")}</p>}
      {members.map((person) => <div className="team-member-row" key={person.id}>
        <div><strong>{person.full_name}</strong><p>{person.email}</p></div>
        <label>{t("team.role")}<select disabled={busy} value={person.role}
          onChange={(event) => void run(() => api.changeTeamRole(person.id, event.target.value as StaffRole))}>
          <option value="mechanic">{t("team.mechanic")}</option><option value="advisor">{t("team.advisor")}</option>
        </select></label>
        {removeId === person.id ? <div>
          <button className="ghost-button" disabled={busy} onClick={() => void run(async () => { await api.removeTeamMember(person.id); setRemoveId(""); })}>{t("team.confirmRemove")}</button>
          <button className="ghost-button" onClick={() => setRemoveId("")}>{t("common.cancel")}</button>
        </div> : <button className="ghost-button" onClick={() => setRemoveId(person.id)}>{t("team.remove")}</button>}
      </div>)}
    </section>
    {invites.length > 0 && <section className="panel">
      <h3>{t("team.pending")}</h3>
      {invites.map((invite) => <div className="team-member-row" key={invite.id}>
        <div><strong>{invite.email}</strong><p>{t(`team.${invite.role}`)} · {formatDate(invite.expires_at, language)}</p></div>
        <button className="ghost-button" disabled={busy} onClick={() => void run(async () => { await api.revokeTeamInvite(invite.id); setLink(""); })}>{t("team.revoke")}</button>
      </div>)}
    </section>}
  </div>;
}
