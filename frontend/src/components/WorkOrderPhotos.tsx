import { FormEvent, useEffect, useRef, useState } from "react";

import { api } from "../api";
import { useI18n } from "../i18n";
import type { InspectionItem, WorkOrderPhoto, WorkshopRole } from "../types";
import { formatDate } from "../utils";

type PhotoActions = (photo: WorkOrderPhoto) => React.ReactNode;

export function WorkOrderPhotoGallery({ photos, url, actions }: {
  photos: WorkOrderPhoto[];
  url: (id: string) => string | undefined;
  actions?: PhotoActions;
}) {
  const { t, language } = useI18n();
  return <div className="photo-stages">
    {(["before", "after"] as const).map((stage) => <section key={stage}>
      <h4>{t(`photos.${stage}`)}</h4>
      {photos.filter((photo) => photo.stage === stage).map((photo) => {
        const src = url(photo.id);
        return <figure className="work-photo" key={photo.id}>
          {src && <a href={src} target="_blank" rel="noreferrer">
            <img loading="lazy" src={src} alt={photo.caption || t(`photos.${stage}`)} />
          </a>}
          <figcaption>
            {photo.caption && <strong>{photo.caption}</strong>}
            {photo.inspection_item_label && <span>{photo.inspection_item_label}</span>}
            <small>{formatDate(photo.created_at, language)}</small>
          </figcaption>
          {actions?.(photo)}
        </figure>;
      })}
      {!photos.some((photo) => photo.stage === stage) && <p>{t("photos.empty")}</p>}
    </section>)}
  </div>;
}

export function WorkOrderPhotos({ orderId, role }: { orderId: string; role: WorkshopRole }) {
  const { t } = useI18n();
  const [photos, setPhotos] = useState<WorkOrderPhoto[]>([]);
  const [items, setItems] = useState<InspectionItem[]>([]);
  const [stage, setStage] = useState<WorkOrderPhoto["stage"]>("before");
  const [pendingDelete, setPendingDelete] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const form = useRef<HTMLFormElement>(null);

  useEffect(() => {
    let active = true;
    void api.workOrderPhotos(orderId).then((data) => {
      if (active) setPhotos(data);
    }).catch(() => {
      if (active) setError(t("photos.error"));
    }).finally(() => {
      if (active) setLoading(false);
    });
    if (role !== "advisor") {
      void api.listInspections().then((reports) => {
        if (active) setItems(reports.find((report) => report.work_order_id === orderId)?.items ?? []);
      }).catch(() => undefined);
    }
    return () => { active = false; };
  }, [orderId, role, t]);

  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await action();
      setPhotos(await api.workOrderPhotos(orderId));
      setPendingDelete("");
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t("photos.error"));
    } finally {
      setBusy(false);
    }
  }

  function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    if (!data.get("inspection_item_id")) data.delete("inspection_item_id");
    void run(async () => {
      await api.uploadWorkOrderPhoto(orderId, data);
      form.current?.reset();
    });
  }

  return <section className="order-review-panel">
    <h4>{t("photos.title")}</h4>
    {loading ? <p>{t("common.loading")}</p> : <WorkOrderPhotoGallery photos={photos} url={(id) => api.workOrderPhotoUrl(orderId, id)} actions={(photo) => (
      <div className="photo-actions">
        <small>{t(photo.shared_with_customer ? "photos.shared" : "photos.private")}</small>
        {role !== "mechanic" && <button className="ghost-button" disabled={busy} onClick={() => void run(
          () => api.setPhotoVisibility(orderId, photo.id, !photo.shared_with_customer),
        )}>{t(photo.shared_with_customer ? "photos.unshare" : "photos.share")}</button>}
        {role === "owner" && (pendingDelete === photo.id
          ? <><button className="ghost-button" disabled={busy} onClick={() => void run(() => api.deleteWorkOrderPhoto(orderId, photo.id))}>{t("photos.confirmDelete")}</button><button className="ghost-button" onClick={() => setPendingDelete("")}>{t("common.cancel")}</button></>
          : <button className="ghost-button" disabled={busy} onClick={() => setPendingDelete(photo.id)}>{t("photos.delete")}</button>)}
      </div>
    )} />}
    {role !== "advisor" && <form ref={form} className="settings-form" onSubmit={upload}>
      <label>{t("photos.stage")}<select name="stage" value={stage} onChange={(event) => setStage(event.target.value as WorkOrderPhoto["stage"])}>
        <option value="before">{t("photos.before")}</option><option value="after">{t("photos.after")}</option>
      </select></label>
      <label>{t("photos.file")}<input name="image" type="file" required accept="image/jpeg,image/png,image/webp" /></label>
      {items.length > 0 && <label>{t("photos.inspection")}<select name="inspection_item_id" defaultValue="">
        <option value="">{t("common.select")}</option>
        {items.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
      </select></label>}
      <label>{t("photos.caption")}<input maxLength={240} name="caption" /></label>
      <button className="secondary-button" disabled={busy || photos.length >= 12}>{t("photos.upload")}</button>
    </form>}
    {error && <p role="alert" className="inline-warning">{error}</p>}
  </section>;
}

export function CustomerWorkOrderPhotos({ resource = "estimates", id, token, photos }: {
  resource?: "estimates" | "service-tracking";
  id: string;
  token: string | null;
  photos?: WorkOrderPhoto[];
}) {
  const { t } = useI18n();
  const [images, setImages] = useState<{ photo: WorkOrderPhoto; url?: string }[]>([]);
  const [error, setError] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const urls: string[] = [];
    setImages([]);
    setError(false);
    const list = photos ?? (resource === "estimates" ? api.publicWorkOrderPhotos(id, token, signal) : []);
    void Promise.resolve(list).then(async (pictures) => {
      const loaded = await Promise.allSettled(pictures.map(async (photo) => {
        const blob = await api.publicWorkOrderPhoto(resource, id, photo.id, token, signal);
        if (signal.aborted) return { photo };
        const url = URL.createObjectURL(blob);
        urls.push(url);
        return { photo, url };
      }));
      if (!signal.aborted) {
        setImages(loaded.flatMap((item) => item.status === "fulfilled" ? [item.value] : []));
        setError(loaded.some((item) => item.status === "rejected"));
      }
    }).catch(() => { if (!signal.aborted) setError(true); });
    return () => {
      controller.abort();
      urls.forEach((url) => URL.revokeObjectURL(url));
    };
  }, [resource, id, token, photos]);
  if (!images.length && !error) return null;
  return <section className="order-review-panel">
    <h3>{t("photos.title")}</h3>
    <WorkOrderPhotoGallery photos={images.map((item) => item.photo)} url={(id) => images.find((item) => item.photo.id === id)?.url} />
    {error && <p role="alert">{t("photos.error")}</p>}
  </section>;
}
