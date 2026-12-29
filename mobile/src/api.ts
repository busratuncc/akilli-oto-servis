import { fetch } from "expo/fetch";
import { File } from "expo-file-system";

import type { Appointment, AuthMessage, AuthUser, CustomerNotification, DashboardSummary, DeliverySuggestion, DeliverySuggestionInput, Estimate, HandoverDetails, ManualDepositPayload, PartNotificationStatus, PartReadyNotification, RegistrationPayload, RepairTimer, RepairTimerChange, Vehicle, VehicleHistory, WorkOrder, WorkOrderCustomerPhone, WorkOrderCustomerPhoneUpdate, WorkOrderHandover, WorkOrderPhoto, WorkOrderProfit } from "../../frontend/src/types";

export type { AuthUser, Vehicle, WorkOrder, WorkOrderPhoto };
export type PhotoStage = WorkOrderPhoto["stage"];
export type WorkOrderDraft = {
  vehicle_id: string;
  client_request_id: string;
  customer_complaint: string;
  customer_phone?: string;
  customer_email?: string;
  planned_delivery_minutes?: number;
  mileage: number | null;
  symptoms: string | null;
  diagnosis?: string | null;
  actions?: string | null;
  result?: string | null;
  status: WorkOrder["status"];
  dtc_codes: WorkOrder["dtc_codes"];
  approved_by_mechanic?: boolean;
};
export type VehiclePayload = Pick<Vehicle, "anonymous_code" | "brand" | "model" | "model_year" | "engine" | "fuel_type" | "mileage">;
export type IntakeVehicle = Pick<Vehicle, "id" | "anonymous_code" | "brand" | "model" | "mileage">;
export type IntakeAppointment = Pick<Appointment, "id" | "vehicle_id" | "work_order_id" | "scheduled_start" |
  "service_type" | "customer_complaint" | "status">;
export type IntakeHistory = {
  vehicle: IntakeVehicle;
  last_maintenance: { title: string; completed_at: string; mileage: number | null } | null;
  open_orders: Pick<WorkOrder, "id" | "status" | "customer_complaint" | "created_at">[];
};
export type IntakeSchedule = { appointments: IntakeAppointment[]; histories: IntakeHistory[] };

const productionOrigin = "https://akilliotoservis.com.tr";
const localPreview = process.env.EXPO_PUBLIC_LOCAL_PREVIEW === "1";
const defaultApiUrl = localPreview ? "http://127.0.0.1:5174/api" : `${productionOrigin}/api`;
const allowLocalApi = __DEV__ || localPreview;
const configured = allowLocalApi ? process.env.EXPO_PUBLIC_API_URL ?? defaultApiUrl : defaultApiUrl;
const base = new URL(configured);
if (base.href !== `${base.origin}/api` || (base.origin !== productionOrigin && (
  !allowLocalApi || base.protocol !== "http:" || !["10.0.2.2", "127.0.0.1", "localhost"].includes(base.hostname)
))) {
  throw new Error("Geçersiz API adresi. Canlı sunucuyu veya yerel geliştirme adresini kullanın.");
}
export const siteUrl = base.origin === productionOrigin ? productionOrigin : `http://${base.hostname}:5174`;
export const sessionStorageKey = `autoservis.session.${base.host.replace(/[^a-z0-9.]/gi, "-")}`;

export function mobilePanelSource(page: string, session: string) {
  return {
    uri: `${siteUrl}/api/auth/mobile-web?page=${encodeURIComponent(page)}`,
    headers: { Authorization: `Bearer ${session.slice("autoservis_session=".length)}` },
  };
}

type AuthResponse = { user: AuthUser };
type RequestOptions = { method?: "POST" | "PATCH" | "DELETE"; json?: unknown; form?: FormData; session?: string; timeoutMs?: number };

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
    this.name = "ApiError";
  }
}

export const errorText = (error: unknown) =>
  error instanceof ApiError ? error.message : "İşlem tamamlanamadı. Lütfen tekrar deneyin.";

export function isSessionCookie(value: string | null): value is string {
  return value !== null && /^autoservis_session=[A-Za-z0-9_-]{64}$/.test(value);
}

function sessionFrom(headers: Headers): string {
  const cookie = headers.get("set-cookie")?.split(";", 1)[0].trim() ?? null;
  if (!isSessionCookie(cookie)) {
    throw new ApiError("Sunucu oturum bilgisi göndermedi. Tekrar giriş yapın.", 502);
  }
  return cookie;
}

async function request(path: string, options: RequestOptions = {}) {
  const headers = { Accept: "application/json", ...sessionHeaders(options.session) };
  if (options.json !== undefined) Object.assign(headers, { "Content-Type": "application/json" });
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), options.timeoutMs ?? 45_000);
  try {
    const response = await fetch(`${base.href}${path}`, {
      method: options.method ?? "GET",
      body: options.form ?? (options.json === undefined ? undefined : JSON.stringify(options.json)),
      headers,
      signal: controller.signal,
      credentials: "omit",
      redirect: "error",
    });
    const data: unknown = response.status === 204 ? undefined : await response.json().catch(() => undefined);
    if (!response.ok) {
      const detail = (data as { detail?: unknown } | undefined)?.detail;
      const message = typeof detail === "string" ? detail : response.status === 422
        ? "Girilen bilgileri kontrol edip tekrar deneyin." : "Sunucu isteği tamamlayamadı.";
      throw new ApiError(message, response.status);
    }
    return { data, headers: response.headers };
  } catch (error) {
    if (error instanceof ApiError) throw error;
    throw new ApiError("Sunucuya bağlanılamadı. Bağlantını kontrol edip tekrar dene.", 0);
  } finally {
    clearTimeout(timeout);
  }
}

async function json<T>(path: string, options?: RequestOptions): Promise<T> {
  return (await request(path, options)).data as T;
}

export const sessionHeaders = (session?: string): Record<string, string> => session ? { Cookie: session } : {};

export async function downloadPanelReport(address: URL, session: string) {
  const response = await fetch(`${base.origin}${address.pathname}${address.search}`, {
    credentials: "omit", redirect: "error", headers: sessionHeaders(session), signal: AbortSignal.timeout(45_000),
  });
  if (!response.ok) {
    throw new ApiError("Rapor indirilemedi.", response.status);
  }
  const mime = response.headers.get("content-type")?.split(";")[0];
  if (mime !== "application/pdf" && mime !== "text/csv") throw new Error("Geçersiz rapor türü.");
  const header = response.headers.get("content-disposition");
  const suggested = header?.match(/filename="([^"]+)"/i)?.[1];
  const extension = mime === "application/pdf" ? "pdf" : "csv";
  const filename = suggested && /^[\w.-]{1,200}$/.test(suggested) && suggested.endsWith(`.${extension}`)
    ? suggested : `rapor.${extension}`;
  return { contents: new Uint8Array(await response.arrayBuffer()), filename, mime };
}

export const api = {
  register: (payload: RegistrationPayload) => json<AuthResponse>("/auth/register", { method: "POST", json: payload }),
  async requestOtp(email: string, password: string, language: "tr" | "en") {
    const response = await request("/auth/request-otp", { method: "POST", json: { email, password, language } });
    const delivery = response.data as AuthMessage;
    return {
      auth: delivery.user ? { user: delivery.user, session: sessionFrom(response.headers) } : null,
      localCode: allowLocalApi && base.origin !== productionOrigin ? delivery.local_code : null,
      needsPasswordSetup: delivery.needs_password_setup,
    };
  },
  async verifyOtp(email: string, password: string, code: string, language: "tr" | "en") {
    const response = await request("/auth/verify", { method: "POST", json: { email, password, code, language } });
    return { user: (response.data as AuthResponse).user, session: sessionFrom(response.headers) };
  },
  requestPasswordReset: (email: string, language: "tr" | "en") =>
    json<{ message: string }>("/auth/password-reset/request", { method: "POST", json: { email, language } }),
  confirmPasswordReset: (email: string, password: string, code: string, language: "tr" | "en") =>
    json<void>("/auth/password-reset/confirm", { method: "POST", json: { email, password, code, language } }),
  me: (session: string, timeoutMs?: number) => json<AuthResponse>("/auth/me", { session, timeoutMs }),
  preferences: (session: string, language: "tr" | "en") =>
    json<AuthResponse>("/auth/preferences", { session, method: "PATCH", json: { preferred_language: language } }),
  logout: (session: string) => json<void>("/auth/logout", { method: "POST", session }),
  vehicles: (session: string, timeoutMs?: number) => json<Vehicle[]>("/vehicles", { session, timeoutMs }),
  createVehicle: (session: string, payload: VehiclePayload) => json<Vehicle>("/vehicles", { session, method: "POST", json: payload }),
  updateVehicle: (session: string, id: string, payload: Omit<VehiclePayload, "anonymous_code">) =>
    json<Vehicle>(`/vehicles/${encodeURIComponent(id)}`, { session, method: "PATCH", json: payload }),
  archiveVehicle: (session: string, id: string, archived: boolean) =>
    json<Vehicle>(`/vehicles/${encodeURIComponent(id)}/archive`, { session, method: "PATCH", json: { archived } }),
  deleteVehicle: (session: string, id: string) => json<void>(`/vehicles/${encodeURIComponent(id)}`, { session, method: "DELETE" }),
  history: (session: string, id: string) => json<VehicleHistory>(`/vehicles/${encodeURIComponent(id)}/history`, { session }),
  intakeHistory: (session: string, id: string) =>
    json<IntakeHistory>(`/vehicles/${encodeURIComponent(id)}/intake-history`, { session, timeoutMs: 5_000 }),
  intakeSchedule: (session: string, appointmentId?: string) =>
    json<IntakeSchedule>(`/appointments/intake${appointmentId ? `?appointment_id=${encodeURIComponent(appointmentId)}` : ""}`, {
      session, timeoutMs: 5_000,
    }),
  dashboard: (session: string) => json<DashboardSummary>("/dashboard/summary", { session }),
  partReadyNotifications: (session: string) => json<PartReadyNotification[]>("/part-ready-notifications", { session }),
  readPartReadyNotification: (session: string, id: string) =>
    json<void>(`/part-ready-notifications/${encodeURIComponent(id)}/read`, { session, method: "PATCH" }),
  workOrderPartNotifications: (session: string, id: string) =>
    json<PartNotificationStatus[]>(`/work-orders/${encodeURIComponent(id)}/part-notifications`, { session }),
  orders: (session: string) => json<WorkOrder[]>("/work-orders", { session }),
  estimates: (session: string) => json<Estimate[]>("/estimates", { session }),
  recordDeposit: (session: string, estimateId: string, deposit: ManualDepositPayload) =>
    json<Estimate>(`/estimates/${encodeURIComponent(estimateId)}/deposit`, { method: "POST", json: deposit, session }),
  refundDeposit: (session: string, estimateId: string, reason: string, returnUnusedParts: boolean) =>
    json<Estimate>(`/estimates/${encodeURIComponent(estimateId)}/cancel-and-refund`, {
      method: "POST", session,
      json: { reason, return_unused_parts: returnUnusedParts, manual_refund_confirmed: true },
    }),
  order: (session: string, orderId: string) => json<WorkOrder>(`/work-orders/${encodeURIComponent(orderId)}`, { session }),
  repairTimer: (session: string, orderId: string) =>
    json<RepairTimer>(`/work-orders/${encodeURIComponent(orderId)}/repair-timer`, { session }),
  orderProfit: (session: string, orderId: string) =>
    json<WorkOrderProfit>(`/work-orders/${encodeURIComponent(orderId)}/profit`, { session }),
  changeRepairTimer: (session: string, orderId: string, payload: RepairTimerChange) =>
    json<RepairTimer>(`/work-orders/${encodeURIComponent(orderId)}/repair-timer`, { session, method: "POST", json: payload }),
  workOrderCustomerPhone: (session: string, orderId: string) =>
    json<WorkOrderCustomerPhone>(`/work-orders/${encodeURIComponent(orderId)}/customer-phone`, { session }),
  updateWorkOrderCustomerPhone: (session: string, orderId: string, payload: WorkOrderCustomerPhoneUpdate) =>
    json<WorkOrderCustomerPhone>(`/work-orders/${encodeURIComponent(orderId)}/customer-phone`, { session, method: "PATCH", json: payload }),
  workOrderCustomerNotifications: (session: string, orderId: string) =>
    json<CustomerNotification[]>(`/work-orders/${encodeURIComponent(orderId)}/customer-notifications`, { session }),
  recordWorkOrderCustomerNotification: (session: string, orderId: string, requestId: string, planRevision?: number) =>
    json<CustomerNotification>(`/work-orders/${encodeURIComponent(orderId)}/customer-notifications`, {
      session, method: "POST", json: { request_id: requestId, delivery_plan_revision: planRevision },
    }),
  handover: (session: string, orderId: string) =>
    json<WorkOrderHandover>(`/work-orders/${encodeURIComponent(orderId)}/handover`, { session }),
  deliverOrder: (session: string, orderId: string, details?: HandoverDetails) =>
    json<WorkOrder>(`/work-orders/${encodeURIComponent(orderId)}/deliver`, { method: "POST", session, json: details }),
  handoverTrackingLink: (session: string, orderId: string) =>
    json<{ tracking_url: string }>(`/work-orders/${encodeURIComponent(orderId)}/handover/tracking-link`, { session }),
  setHandoverPhotoVisibility: (session: string, orderId: string, photoId: string, shared: boolean) =>
    json<void>(`/work-orders/${encodeURIComponent(orderId)}/photos/${encodeURIComponent(photoId)}`, {
      session, method: "PATCH", json: { shared_with_customer: shared },
    }),
  createOrder: (session: string, draft: WorkOrderDraft) =>
    json<WorkOrder>("/work-orders", { method: "POST", json: draft, session, timeoutMs: 120_000 }),
  deliverySuggestion: (session: string, payload: DeliverySuggestionInput) =>
    json<DeliverySuggestion>("/work-orders/delivery-suggestion", { method: "POST", json: payload, session, timeoutMs: 5_000 }),
  createAppointmentOrder: (session: string, appointmentId: string, draft: WorkOrderDraft) =>
    json<{ order: WorkOrder; already_linked: boolean }>(`/appointments/${encodeURIComponent(appointmentId)}/intake`, {
      method: "POST", json: draft, session, timeoutMs: 120_000,
    }),
  photos: (session: string, orderId: string) =>
    json<WorkOrderPhoto[]>(`/work-orders/${encodeURIComponent(orderId)}/photos`, { session }),
  photoUrl: (orderId: string, photoId: string) =>
    `${base.href}/work-orders/${encodeURIComponent(orderId)}/photos/${encodeURIComponent(photoId)}`,
  uploadPhoto(session: string, orderId: string, uri: string, stage: PhotoStage, caption: string, clientPhotoId?: string) {
    const form = new FormData();
    form.append("image", new File(uri), "servis.jpg");
    form.append("stage", stage);
    if (caption) form.append("caption", caption);
    if (clientPhotoId) form.append("client_photo_id", clientPhotoId);
    return json<WorkOrderPhoto>(`/work-orders/${encodeURIComponent(orderId)}/photos`, { method: "POST", form, session });
  },
};
