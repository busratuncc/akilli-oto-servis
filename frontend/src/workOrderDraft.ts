import type { WorkOrderReviewFields, WorkOrderStatus } from "./types";

export const emptyWorkOrderForm = {
  vehicle_id: "",
  customer_complaint: "",
  customer_phone: "",
  customer_email: "",
  symptoms: "",
  diagnosis: "",
  actions: "",
  result: "",
  dtc_code: "",
  voice_transcript: "",
  mileage: "",
  status: "inspection" as WorkOrderStatus,
  approved_by_mechanic: false,
  technician_id: "",
  estimated_labor_hours: "",
  planned_delivery_minutes: "",
};

export type WorkOrderForm = typeof emptyWorkOrderForm;

export type LocalWorkOrderDraft = {
  id: string;
  form: WorkOrderForm;
  comparison: WorkOrderReviewFields | null;
  submission: Record<string, unknown> | null;
};

export function newClientRequestId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join("-");
}

export function createWorkOrderDraft(form: WorkOrderForm, comparison: WorkOrderReviewFields | null = null): LocalWorkOrderDraft {
  return { id: newClientRequestId(), form, comparison, submission: null };
}

export function readWorkOrderDraft(key: string): LocalWorkOrderDraft | null {
  const raw = localStorage.getItem(key);
  if (raw === null) return null;
  const draft: LocalWorkOrderDraft | null = JSON.parse(raw);
  if (!draft?.id || !draft.form) throw new Error("Invalid work order draft");
  const form = {
    ...draft.form,
    customer_phone: draft.form.customer_phone ?? "",
    customer_email: draft.form.customer_email ?? "",
    planned_delivery_minutes: draft.form.planned_delivery_minutes ?? "",
  };
  if (Object.entries(emptyWorkOrderForm).some(([field, value]) =>
    typeof form[field as keyof WorkOrderForm] !== typeof value)) {
    throw new Error("Invalid work order draft");
  }
  return { ...draft, form };
}
