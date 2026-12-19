import { Directory, File, Paths } from "expo-file-system";

import { sessionStorageKey } from "./api";
import type { AuthUser, Vehicle, WorkOrderDraft } from "./api";

export type IntakeVehicle = Pick<Vehicle, "id" | "anonymous_code" | "brand" | "model" | "mileage">;
export type IntakePhoto = { id: string; uploaded?: true };
export const emptyIntakeFields = {
  complaint: "", mileage: "", symptoms: "", obd: "", diagnosis: "", actions: "", result: "",
};

export type IntakeDraft = {
  vehicle: IntakeVehicle | null;
  values: typeof emptyIntakeFields;
  status: WorkOrderDraft["status"];
  approved: boolean;
  photos: [IntakePhoto | null, IntakePhoto | null];
  pending?: { payload: WorkOrderDraft; orderId?: string };
};

export function emptyIntake(vehicle: IntakeVehicle | null = null): IntakeDraft {
  return {
    vehicle, values: { ...emptyIntakeFields, mileage: vehicle?.mileage?.toString() ?? "" },
    status: "draft", approved: false, photos: [null, null],
  };
}

type Manifest<T> = { revision: number; value: T };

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
  const draft = journal<IntakeDraft | null>(directory, "draft");
  const vehicles = journal<IntakeVehicle[]>(directory, "vehicles");
  return {
    draft,
    vehicles,
    cacheVehicles(rows: Vehicle[]) {
      const active = rows.filter((row) => !row.archived_at).map(({ id, anonymous_code, brand, model, mileage }) =>
        ({ id, anonymous_code, brand, model, mileage }));
      vehicles.write(active);
      return active;
    },
    photo(id: string) { return new File(directory, `${id}.jpg`); },
    clearOrphanPhotos(saved: IntakeDraft | null) {
      const retained = new Set(saved?.photos.map((photo) => photo && `${photo.id}.jpg`));
      if (!directory.exists) return;
      for (const file of directory.list()) {
        if (file instanceof File && file.name.endsWith(".jpg") && !retained.has(file.name)) file.delete();
      }
    },
  };
}
