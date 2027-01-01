import { ApiError, request } from "./api";
import type { Language } from "./i18n";
import type { CustomerProgress, EstimateStatus, InvoiceStatus, TaxBreakdown } from "./types";

type LinkKind = "tracking" | "estimate";
type SharedLink = { kind: LinkKind; resource_id: string; token: string };
export type CustomerSavedLink = {
  id: string;
  kind: LinkKind;
  available: boolean;
  vehicle: string | null;
  vehicle_code: string | null;
  workshop: string | null;
  reference: string | null;
  status: string | null;
};

export type CustomerVehicle = {
  id: string;
  code: string;
  description: string;
  workshop: string;
  visits: { id: string; reference: string; status: CustomerProgress["status"]; created_at: string }[];
  estimates: { id: string; number: string; status: EstimateStatus; can_respond: boolean; total: string; currency: string; created_at: string }[];
  invoices?: CustomerInvoice[];
};

export type CustomerInvoice = {
  id: string;
  number: string;
  status: InvoiceStatus;
  total: string;
  paid: string;
  balance_due: string;
  currency: string;
  issued_at: string;
  due_date: string | null;
};

type CustomerNoticeReadState = { read_at: string | null };
type CustomerNoticeKind = "estimate" | "invoice" | "payment" | "service" | "delivery" | "pickup" | "archive";
export type CustomerNoticeFilters = {
  search: string;
  notice_type: Exclude<CustomerNoticeKind, "archive"> | "all";
  read_status: "all" | "read" | "unread";
  start: string | null;
  end: string | null;
};

export type CustomerNoticeSavedFilter = {
  id: string;
  name: string;
  filters: CustomerNoticeFilters;
  is_default: boolean;
};

export type CustomerEstimateNotice = CustomerNoticeReadState & {
  estimate_id: string;
  estimate_number: string;
  workshop: string;
  shared_at: string;
};

export type CustomerInvoiceNotice = CustomerNoticeReadState & {
  invoice_id: string;
  invoice_number: string;
  workshop: string;
  issued_at: string;
};

export type CustomerInvoicePaymentNotice = CustomerNoticeReadState & {
  payment_id: string;
  invoice_id: string;
  invoice_number: string;
  workshop: string;
  amount: string;
  balance_due: string;
  currency: string;
  recorded_at: string;
};

export type CustomerServiceStatusNotice = CustomerNoticeReadState & {
  id: string;
  work_order_id: string;
  reference: string;
  workshop: string;
  status: CustomerProgress["status"];
  changed_at: string;
};

export type CustomerDeliveryPlanNotice = CustomerNoticeReadState & {
  id: string;
  work_order_id: string;
  reference: string;
  workshop: string;
  expected_delivery_on: string | null;
  expected_delivery_time: string | null;
  changed_at: string;
};

export type CustomerPickupNotice = CustomerNoticeReadState & {
  id: string;
  work_order_id: string;
  reference: string;
  workshop: string;
  ready_at: string;
};

export type ArchivedCustomerNotice = {
  id: string;
  kind: "estimate" | "delivery" | "pickup";
  work_order_id: string;
  estimate_id: string | null;
  reference: string;
  workshop: string;
  occurred_at: string;
  read_at: string | null;
};

export type CustomerInvoiceDetails = CustomerInvoice & {
  workshop: string;
  vehicle: string;
  vehicle_code: string;
  line_items: { id: string; description: string; quantity: string; unit_price: string; line_total: string; tax_rate: string }[];
  tax_breakdown: TaxBreakdown[];
};

export function parseSharedLink(value: string): SharedLink | null {
  let url: URL;
  try {
    url = new URL(value.trim(), window.location.origin);
  } catch {
    return null;
  }
  if (!/^https?:$/.test(url.protocol) || url.username || url.password) return null;
  const match = /^\/(service-tracking|estimate-approval)\/([\da-fA-F]{8}(?:-[\da-fA-F]{4}){3}-[\da-fA-F]{12})\/?$/.exec(url.pathname);
  const token = new URLSearchParams(url.hash.slice(1)).get("token")
    ?? (match?.[1] === "estimate-approval" ? url.searchParams.get("token") : null);
  if (!match || !token || !/^[A-Za-z0-9_.-]{32,200}$/.test(token)) return null;
  return { kind: match[1] === "service-tracking" ? "tracking" : "estimate", resource_id: match[2], token };
}

const postJson = (body: object): RequestInit => ({ method: "POST", body: JSON.stringify(body) });

export const customerApi = {
  profile: (signal?: AbortSignal) => request<{ email: string }>("/customer/auth/me", { signal }),
  requestCode: (email: string, language: Language) => request<void>("/customer/auth/request-code", postJson({ email, language })),
  verify: (email: string, code: string, language: Language) => request<{ email: string }>("/customer/auth/verify", postJson({ email, code, language })),
  logout: () => request<void>("/customer/auth/logout", { method: "POST" }),
  vehicles: (signal?: AbortSignal) => request<CustomerVehicle[]>("/customer/vehicles", { signal }),
  estimateNotifications: (signal?: AbortSignal) =>
    request<CustomerEstimateNotice[]>("/customer/estimate-notifications?include_read=true", { signal, cache: "no-store" }),
  readEstimateNotification: (id: string) =>
    request<void>(`/customer/estimate-notifications/${id}/read`, { method: "PATCH" }),
  invoice: (id: string, signal?: AbortSignal) =>
    request<CustomerInvoiceDetails>(`/customer/invoices/${encodeURIComponent(id)}`, { signal, cache: "no-store" }),
  invoiceNotifications: (signal?: AbortSignal) =>
    request<CustomerInvoiceNotice[]>("/customer/invoice-notifications?include_read=true", { signal, cache: "no-store" }),
  readInvoiceNotification: (id: string) =>
    request<void>(`/customer/invoice-notifications/${id}/read`, { method: "PATCH" }),
  invoicePaymentNotifications: (signal?: AbortSignal) =>
    request<CustomerInvoicePaymentNotice[]>("/customer/invoice-payment-notifications?include_read=true", { signal, cache: "no-store" }),
  readInvoicePaymentNotification: (id: string) =>
    request<void>(`/customer/invoice-payment-notifications/${id}/read`, { method: "PATCH" }),
  serviceStatusNotifications: (signal?: AbortSignal) =>
    request<CustomerServiceStatusNotice[]>("/customer/service-status-notifications?include_read=true", { signal, cache: "no-store" }),
  readServiceStatusNotification: (id: string) =>
    request<void>(`/customer/service-status-notifications/${id}/read`, { method: "PATCH" }),
  deliveryPlanNotifications: (signal?: AbortSignal) =>
    request<CustomerDeliveryPlanNotice[]>("/customer/delivery-plan-notifications?include_read=true", { signal, cache: "no-store" }),
  readDeliveryPlanNotification: (id: string) =>
    request<void>(`/customer/delivery-plan-notifications/${id}/read`, { method: "PATCH" }),
  pickupNotifications: (signal?: AbortSignal) =>
    request<CustomerPickupNotice[]>("/customer/pickup-notifications?include_read=true", { signal, cache: "no-store" }),
  readPickupNotification: (id: string) =>
    request<void>(`/customer/pickup-notifications/${id}/read`, { method: "PATCH" }),
  archivedNotifications: (signal?: AbortSignal) =>
    request<ArchivedCustomerNotice[]>("/customer/archived-notifications", { signal, cache: "no-store" }),
  readArchivedNotification: (id: string) =>
    request<void>(`/customer/archived-notifications/${id}/read`, { method: "PATCH" }),
  unreadNotification: (kind: CustomerNoticeKind, id: string) =>
    request<void>(`/customer/notifications/${kind}/${id}/unread`, { method: "PATCH" }),
  readAllNotifications: () =>
    request<Record<CustomerNoticeKind, string[]>>("/customer/notifications/read-all", { method: "PATCH" }),
  savedNoticeFilters: (signal: AbortSignal) =>
    request<CustomerNoticeSavedFilter[]>("/customer/notifications/saved-filters", { signal, cache: "no-store" }),
  saveNoticeFilter: (name: string, filters: CustomerNoticeFilters) =>
    request<CustomerNoticeSavedFilter>("/customer/notifications/saved-filters", postJson({ name, filters })),
  updateNoticeFilter: (id: string, name: string, filters: CustomerNoticeFilters) =>
    request<CustomerNoticeSavedFilter>(`/customer/notifications/saved-filters/${id}`,
      { ...postJson({ name, filters }), method: "PUT" }),
  setDefaultNoticeFilter: (id: string, isDefault: boolean) =>
    request<void>(`/customer/notifications/saved-filters/${id}/default`,
      { ...postJson({ is_default: isDefault }), method: "PUT" }),
  deleteNoticeFilter: (id: string) =>
    request<void>(`/customer/notifications/saved-filters/${id}`, { method: "DELETE" }),
  links: (signal?: AbortSignal) => request<CustomerSavedLink[]>("/customer/links", { signal }),
  save: (link: SharedLink) => request<CustomerSavedLink>("/customer/links", postJson(link)),
  open: (id: string) => request<{ path: string }>(`/customer/links/${id}/open`),
  remove: (id: string) => request<void>(`/customer/links/${id}`, { method: "DELETE" }),
};

export function customerError(error: unknown, fallback: string) {
  if (error instanceof ApiError) {
    if (error.status === 401) return "customer.sessionExpired";
    if (error.status === 429) return "customer.waitToResend";
    if (error.status === 404) return "customer.linkUnavailable";
  }
  return fallback;
}
