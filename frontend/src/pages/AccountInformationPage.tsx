import { Link } from "react-router-dom";

import { useI18n } from "../i18n";
import { dataController, supportEmail } from "../releaseConfig";

export function AccountInformationPage({ deletion }: { deletion: boolean }) {
  const { t } = useI18n();
  const deletionLink = supportEmail && `mailto:${supportEmail}?subject=${encodeURIComponent(t("release.deletionSubject"))}`;

  return (
    <main className="panel account-information-page">
      <div className="page-stack">
        <div><Link to="/">{t("release.appName")}</Link><h1>{t(deletion ? "release.deletion" : "release.privacy")}</h1></div>
        {dataController && <p>{t("release.controller", { name: dataController })}</p>}
        {deletion ? (
          <div>
            <p>{t("release.deletionHow")}</p>
            <p>{t("release.deletionScope")}</p>
            {deletionLink ? <a className="ghost-button" href={deletionLink}>{t("release.sendDeletion")}</a> : <p>{t("release.contactUnavailable")}</p>}
            {supportEmail && <p>{supportEmail}</p>}
          </div>
        ) : (
          <div>
            <h2>{t("release.dataTitle")}</h2><p>{t("release.dataUse")}</p>
            <h2>{t("release.audioTitle")}</h2><p>{t("release.audioUse")}</p>
            <h2>{t("release.sharingTitle")}</h2><p>{t("release.dataSharing")}</p>
            <h2>{t("release.retentionTitle")}</h2><p>{t("release.retention")}</p>
            {supportEmail && <p><a href={`mailto:${supportEmail}`}>{supportEmail}</a></p>}
            <Link to="/account-deletion">{t("release.deletion")}</Link>
          </div>
        )}
      </div>
    </main>
  );
}
