import { Directory, File, Paths } from "expo-file-system";

import { sessionStorageKey } from "./api";
import type { AuthUser, IntakeAppointment, IntakeHistory, IntakeSchedule, IntakeVehicle, Vehicle, WorkOrderDraft } from "./api";

export type { IntakeVehicle };
export type IntakePhoto = { id: string; uploaded?: true };
export const emptyIntakeFields = {
  complaint: "", customerPhone: "", customerEmail: "", mileage: "", symptoms: "", obd: "", diagnosis: "", actions: "", result: "",
  plannedDeliveryMinutes: "",
};

export type IntakeDraft = {
  vehicle: IntakeVehicle | null;
  values: typeof emptyIntakeFields;
  status: WorkOrderDraft["status"];
  approved: boolean;
  photos: [IntakePhoto | null, IntakePhoto | null];
  appointment?: Pick<IntakeAppointment, "id" | "scheduled_start" | "service_type">;
  existingOrderId?: string;
  pending?: { payload: WorkOrderDraft; orderId?: string };
};

export type SavedIntake = IntakeDraft & { savedAt?: string };
type SavedIntakes = { entries: Record<string, SavedIntake> };

export function emptyIntake(vehicle: IntakeVehicle | null = null): IntakeDraft {
  return {
    vehicle, values: { ...emptyIntakeFields, mileage: vehicle?.mileage?.toString() ?? "" },
    status: "draft", approved: false, photos: [null, null],
  };
}

type Manifest<T> = { revision: number; value: T };
export type IntakeSnapshot<T> = { fetchedAt: string; value: T };

// Rename a complete file into the inactive slot. A killed app leaves the last committed slot intact.
function journal<T>(directory: Directory, name: string) {
  const slots = [new File(directory, `${name}-0.json`), new File(directory, `${name}-1.json`)];
  function read() {
    const versions = slots.filter((file) => file.exists)
      .map((file) => JSON.parse(file.textSync()) as Manifest<T>);
    return versions.sort((a, b) => b.revision - a.revision)[0];
  }
  return {
    read: () => read()?.value,
    write(value: T) {
      directory.create({ intermediates: true, idempotent: true });
      const revision = (read()?.revision ?? 0) + 1;
      const target = slots[revision % slots.length];
      const temp = new File(directory, `${name}.tmp`);
      temp.write(JSON.stringify({ revision, value }));
      if (target.exists) target.delete();
      temp.moveSync(target);
    },
  };
}

export function intakeStore(user: Pick<AuthUser, "id" | "workshop_id">) {
  const directory = new Directory(Paths.document, "intake", sessionStorageKey, user.id, user.workshop_id ?? user.id);
  const draft = journal<SavedIntakes | IntakeDraft | null>(directory, "draft");
  const vehicles = journal<IntakeVehicle[]>(directory, "vehicles");
  const schedule = journal<IntakeSnapshot<IntakeSchedule>>(directory, "appointments");
  function keyedSnapshot<T>(prefix: string, id: string) {
    if (!/^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i.test(id)) throw new Error("Invalid record ID");
    return journal<IntakeSnapshot<T>>(directory, `${prefix}-${id}`);
  }
  function allDrafts(): Record<string, SavedIntake> {
    const saved = draft.read();
    if (!saved) return {};
    return "entries" in saved ? saved.entries : { legacy: saved };
  }
  return {
    drafts: {
      list: () => Object.entries(allDrafts()).sort(([, a], [, b]) =>
        (b.savedAt ?? "").localeCompare(a.savedAt ?? "")),
      get(id: string) {
        const entries = allDrafts();
        if (!Object.hasOwn(entries, id)) return undefined;
        const saved = entries[id];
        return { ...saved, values: { ...emptyIntakeFields, ...saved.values } };
      },
      save(id: string, value: IntakeDraft) {
        draft.write({ entries: { ...allDrafts(), [id]: { ...value, savedAt: new Date().toISOString() } } });
      },
      discard(id: string) {
        const entries = allDrafts();
        if (!Object.hasOwn(entries, id) || entries[id].pending) return false;
        delete entries[id];
        draft.write({ entries });
        return true;
      },
      finish(id: string) {
        const entries = allDrafts();
        delete entries[id];
        draft.write({ entries });
      },
    },
    vehicles,
    schedule,
    appointment: (id: string) => keyedSnapshot<IntakeSchedule>("appointment", id),
    readHistory(id: string) {
      const direct = keyedSnapshot<IntakeHistory>("history", id).read();
      const cached = schedule.read();
      const scheduled = cached?.value.histories.find((entry) => entry.vehicle.id === id);
      return cached && scheduled && (!direct || cached.fetchedAt > direct.fetchedAt)
        ? { value: scheduled, fetchedAt: cached.fetchedAt } : direct;
    },
    cacheHistory(value: IntakeHistory, fetchedAt: string) {
      const history = keyedSnapshot<IntakeHistory>("history", value.vehicle.id);
      const previous = history.read();
      if (!previous || previous.fetchedAt <= fetchedAt) history.write({ value, fetchedAt });
    },
    cacheSchedule(value: IntakeSchedule, fetchedAt: string) {
      const latest = schedule.read();
      if (latest && latest.fetchedAt > fetchedAt) return latest;
      const snapshot = { value, fetchedAt };
      schedule.write(snapshot);
      return snapshot;
    },
    cacheVehicles(rows: Vehicle[]) {
      const active = rows.filter((row) => !row.archived_at).map(({ id, anonymous_code, brand, model, mileage }) =>
        ({ id, anonymous_code, brand, model, mileage }));
      vehicles.write(active);
      return active;
    },
    photo(id: string) { return new File(directory, `${id}.jpg`); },
    clearOrphanPhotos() {
      if (!directory.exists) return;
      const retained = new Set(Object.values(allDrafts()).flatMap(({ photos }) =>
        photos.flatMap((photo) => photo ? [`${photo.id}.jpg`] : [])));
      for (const file of directory.list()) {
        if (file instanceof File && file.name.endsWith(".jpg") && !retained.has(file.name)) file.delete();
      }
    },
  };
}
