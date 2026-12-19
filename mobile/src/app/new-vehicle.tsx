import { router } from "expo-router";
import { useRef, useState } from "react";

import { api, errorText } from "../api";
import type { VehiclePayload } from "../api";
import { useAppearance } from "../appearance";
import { useSession } from "../session";
import { Notice, Screen } from "../ui";
import { VehicleForm } from "../vehicles";

export default function NewVehicle() {
  const { account } = useSession();
  const { t } = useAppearance();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const saving = useRef(false);

  if (!account || account.user.role === "mechanic") return <Screen><Notice message={t("team.forbidden")} /></Screen>;
  const session = account.session;

  async function save(payload: VehiclePayload) {
    if (saving.current) return;
    saving.current = true;
    setBusy(true);
    setError("");
    try {
      await api.createVehicle(session, payload);
      router.back();
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      saving.current = false;
      setBusy(false);
    }
  }

  return <Screen>
    <Notice message={error} />
    <VehicleForm busy={busy} onSave={(payload) => void save(payload)} onCancel={() => router.back()} onError={setError} />
  </Screen>;
}
