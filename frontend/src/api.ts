import type {
  CaseSearchResult,
  AIRuntimeStatus,
  DashboardSummary,
  AnalyticsOverview,
  ExtractionPreview,
  Vehicle,
  VehicleHistory,
  WorkOrder,
  WorkOrderCostsUpdate,
  WorkOrderProfit,
  WorkOrderCustomerPhone,
  WorkOrderCustomerPhoneUpdate,
  CustomerNotification,
  CustomerProgressUpdate,
  DeliverySuggestion,
  DeliverySuggestionInput,
  DeliveryDelayShare,
  PublicWorkOrderTracking,
  WorkshopQueue,
  WorkOrderHandover,
  HandoverDetails,
  WorkOrderPhoto,
  TeamMember,
  TeamInvite,
  StaffRole,
  WorkOrderReview,
  RepeatFault,
  RepeatFaultCandidate,
  RepeatFaultReview,
  RepeatRepairQualityPage,
  RepeatRepairQualityFilters,
  RepeatRepairQualityReviewer,
  RepairWarrantyTerms,
  ReturnWarrantyDecision,
  ReturnWarrantyInput,
  SpeechObdCorrection,
  TranscriptionResult,
  AuthMessage,
  AuthResponse,
  RegistrationPayload,
  ProfileUpdatePayload,
  AuditEvent,
  FinanceSummary,
  DailyCollections,
  DailyCashCount,
  DailyCashCountInput,
  Invoice,
  InvoiceCreatePayload,
  PaymentCreatePayload,
  ManualDepositPayload,
  InventoryPart,
  InventorySummary,
  StockMovementFilters,
  StockMovementPage,
  StockReservation,
  ReservedWorkOrderPart,
  PartOrder,
  PartDeliveryImpact,
  PartReadyNotification,
  EstimateDecisionNotification,
  PartNotificationStatus,
  WorkshopPartReminder,
  PartReminderBatch,
  PartReminderBatchHistory,
  PartReminderBatchTarget,
  PartReminderHistoryFilters,
  PartReminderReportUnits,
  PartReminderSavedFilter,
  PartReminderFilterComparison,
  CardPaymentStartResult,
  CardChallenge,
  CardChallengeVerifyResult,
  EvaluationMode,
  EvidenceResponse,
  Appointment,
  AppointmentScheduleChange,
  AppointmentSlot,
  AppointmentStatus,
  Technician,
  TechnicianSummary,
  MaintenanceReminder,
  ReminderStatus,
  ScheduleSummary,
  InspectionCondition,
  InspectionReport,
  InspectionStatus,
  Estimate,
  EstimateExtraInput,
  EstimateSendResponse,
  PublicEstimate,
  DepositMode,
  CustomerPaymentStage,
} from "./types";

const API_URL = import.meta.env.VITE_API_URL ?? "/api";
const PART_REMINDER_SAVED_FILTERS_PATH = "/workshop-queue/part-reminder-batches/saved-filters";

export class ApiError extends Error {
  constructor(message: string, public status: number, public detail?: unknown) {
    super(message);
    this.name = "ApiError";
  }
}

export function appointmentConflictSlots(error: unknown): AppointmentSlot[] | null {
  const detail = error instanceof ApiError && error.status === 409 ? error.detail : null;
  if (detail && typeof detail === "object" && "code" in detail && detail.code === "technician_conflict"
    && "suggestions" in detail && Array.isArray(detail.suggestions)) {
    return detail.suggestions;
  }
  return null;
}

async function apiResponse(path: string, init?: RequestInit): Promise<Response> {
  const isFormData = init?.body instanceof FormData;
  const response = await fetch(`${API_URL}${path}`, {
    ...init,
    credentials: "include",
    headers: {
      ...(isFormData ? {} : { "Content-Type": "application/json" }),
      ...init?.headers,
    },
  });

  if (!response.ok) {
    const payload = await response.json().catch(() => ({ detail: "İstek başarısız" }));
    const detail: unknown = payload.detail;
    const message = typeof detail === "string" ? detail
      : detail && typeof detail === "object" && "message" in detail && typeof detail.message === "string"
        ? detail.message : "İstek başarısız";
    throw new ApiError(message, response.status, detail);
  }

  return response;
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await apiResponse(path, init);
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export async function requestPdf(path: string, init?: RequestInit): Promise<{ blob: Blob; filename: string }> {
  const response = await apiResponse(path, init);
  const disposition = response.headers.get("Content-Disposition");
  const filename = disposition?.match(/^attachment;\s*filename="([^"]+)"$/i)?.[1] ?? "report.pdf";
  return { blob: await response.blob(), filename };
}

function vehicleHistoryQuery(startDate: string, endDate: string) {
  const query = new URLSearchParams();
  if (startDate) query.set("start_date", startDate);
  if (endDate) query.set("end_date", endDate);
  return query;
}

function qualityQuery(filters: RepeatRepairQualityFilters) {
  const query = vehicleHistoryQuery(filters.startDate, filters.endDate);
  if (filters.recordedStartDate) query.set("recorded_start_date", filters.recordedStartDate);
  if (filters.recordedEndDate) query.set("recorded_end_date", filters.recordedEndDate);
  if (filters.vehicleId) query.set("vehicle_id", filters.vehicleId);
  if (filters.reason) query.set("reason", filters.reason);
  if (filters.reasonStatus) query.set("reason_status", filters.reasonStatus);
  if (filters.warrantyStatus) query.set("warranty_status", filters.warrantyStatus);
  if (filters.reviewerId) query.set("reviewer_id", filters.reviewerId);
  return query;
}

function qualityExportPath(filters: RepeatRepairQualityFilters, language: "tr" | "en", format: "pdf" | "csv") {
  const query = qualityQuery(filters);
  query.set("language", language);
  return `/quality/repeat-repairs/export.${format}?${query}`;
}

function stockMovementQuery(filters: StockMovementFilters) {
  const query = vehicleHistoryQuery(filters.startDate, filters.endDate);
  if (filters.partId) query.set("part_id", filters.partId);
  if (filters.movementType) query.set("movement_type", filters.movementType);
  if (filters.workOrderId) query.set("work_order_id", filters.workOrderId);
  return query;
}

function partReminderHistoryQuery(filters: PartReminderHistoryFilters, units?: PartReminderReportUnits) {
  const query = vehicleHistoryQuery(filters.start_date, filters.end_date);
  if (filters.sender_id) query.set("sender_id", filters.sender_id);
  if (filters.technician_id) query.set("technician_id", filters.technician_id);
  if (filters.outcome) query.set("outcome", filters.outcome);
  if (filters.read_state) query.set("read_state", filters.read_state);
  if (filters.read_duration) query.set("read_duration", filters.read_duration);
  if (filters.min_read_seconds) query.set("min_read_seconds", filters.min_read_seconds);
  if (filters.max_read_seconds) query.set("max_read_seconds", filters.max_read_seconds);
  if (filters.min_read_seconds && units && units.minimum !== "seconds") query.set("min_read_unit", units.minimum);
  if (filters.max_read_seconds && units && units.maximum !== "seconds") query.set("max_read_unit", units.maximum);
  if (filters.sort) query.set("sort", filters.sort);
  if (filters.search) query.set("search", filters.search);
  return query;
}

function partReminderReportPath(
  filters: PartReminderHistoryFilters, language: "tr" | "en", format: "csv" | "pdf", units?: PartReminderReportUnits,
) {
  const query = partReminderHistoryQuery(filters, units);
  query.set("language", language);
  return `/workshop-queue/part-reminder-batches/export.${format}?${query}`;
}

export const api = {
  register: (payload: RegistrationPayload) =>
    request<AuthResponse>("/auth/register", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  requestOtp: (email: string, password: string, language: "tr" | "en") =>
    request<AuthMessage>("/auth/request-otp", {
      method: "POST",
      body: JSON.stringify({ email, password, language }),
    }),
  verifyOtp: (email: string, password: string, code: string, language: "tr" | "en") =>
    request<AuthResponse>("/auth/verify", {
      method: "POST",
      body: JSON.stringify({ email, password, code, language }),
    }),
  requestPasswordReset: (email: string, language: "tr" | "en") =>
    request<{ message: string }>("/auth/password-reset/request", {
      method: "POST",
      body: JSON.stringify({ email, language }),
    }),
  confirmPasswordReset: (email: string, password: string, code: string, language: "tr" | "en") =>
    request<void>("/auth/password-reset/confirm", {
      method: "POST",
      body: JSON.stringify({ email, password, code, language }),
    }),
  me: () => request<AuthResponse>("/auth/me"),
  teamMembers: () => request<TeamMember[]>("/team/members"),
  teamInvitations: () => request<TeamInvite[]>("/team/invitations"),
  inviteTeamMember: (email: string, role: StaffRole) =>
    request<TeamInvite & { url: string }>("/team/invitations", { method: "POST", body: JSON.stringify({ email, role }) }),
  acceptTeamInvite: (token: string) =>
    request<AuthResponse>("/team/accept", { method: "POST", body: JSON.stringify({ token }) }),
  changeTeamRole: (id: string, role: StaffRole) =>
    request<void>(`/team/members/${id}`, { method: "PATCH", body: JSON.stringify({ role }) }),
  removeTeamMember: (id: string) => request<void>(`/team/members/${id}`, { method: "DELETE" }),
  revokeTeamInvite: (id: string) => request<void>(`/team/invitations/${id}`, { method: "DELETE" }),
  logout: () => request<void>("/auth/logout", { method: "POST" }),
  updatePreferences: (preferredLanguage: "tr" | "en") =>
    request<AuthResponse>("/auth/preferences", {
      method: "PATCH",
      body: JSON.stringify({ preferred_language: preferredLanguage }),
    }),
  updateProfile: (payload: ProfileUpdatePayload) =>
    request<AuthResponse>("/auth/profile", {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  accountActivity: () => request<AuditEvent[]>("/auth/activity"),
  health: () => request<{ status: string; service: string }>("/health"),
  dashboard: () => request<DashboardSummary>("/dashboard/summary"),
  analyticsOverview: (days: 7 | 30 | 90) =>
    request<AnalyticsOverview>(`/analytics/overview?days=${days}`),
  listVehicles: () => request<Vehicle[]>("/vehicles"),
  vehicleHistory: (id: string, startDate: string, endDate: string, signal?: AbortSignal) =>
    request<VehicleHistory>(`/vehicles/${id}/history?${vehicleHistoryQuery(startDate, endDate)}`, { signal }),
  vehicleHistoryPdfPath: (id: string, language: "tr" | "en", startDate: string, endDate: string) => {
    const query = vehicleHistoryQuery(startDate, endDate);
    query.set("language", language);
    return `/vehicles/${id}/history/pdf?${query}`;
  },
  createVehicle: (payload: Record<string, unknown>) =>
    request<Vehicle>("/vehicles", { method: "POST", body: JSON.stringify(payload) }),
  updateVehicle: (id: string, payload: Record<string, unknown>) =>
    request<Vehicle>(`/vehicles/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  setVehicleArchived: (id: string, archived: boolean) =>
    request<Vehicle>(`/vehicles/${id}/archive`, { method: "PATCH", body: JSON.stringify({ archived }) }),
  deleteVehicle: (id: string) => request<void>(`/vehicles/${id}`, { method: "DELETE" }),
  listWorkOrders: () => request<WorkOrder[]>("/work-orders"),
  getWorkOrder: (id: string, signal?: AbortSignal) =>
    request<WorkOrder>(`/work-orders/${encodeURIComponent(id)}`, { signal }),
  getWorkOrderProfit: (id: string, signal?: AbortSignal) =>
    request<WorkOrderProfit>(`/work-orders/${encodeURIComponent(id)}/profit`, { signal, cache: "no-store" }),
  updateWorkOrderCosts: (id: string, payload: WorkOrderCostsUpdate) =>
    request<WorkOrderProfit>(`/work-orders/${encodeURIComponent(id)}/costs`, { method: "PATCH", body: JSON.stringify(payload) }),
  listWorkOrderReservedParts: (id: string, signal?: AbortSignal) =>
    request<ReservedWorkOrderPart[]>(`/work-orders/${id}/reserved-parts`, { signal }),
  listPartOrders: (id: string, signal?: AbortSignal) =>
    request<PartOrder[]>(`/work-orders/${id}/part-orders`, { signal }),
  partDeliveryImpact: (id: string, signal?: AbortSignal) =>
    request<PartDeliveryImpact>(`/work-orders/${id}/part-delivery-impact`, { signal }),
  createPartOrder: (id: string, payload: Pick<PartOrder, "part_id" | "quantity" | "supplier" | "expected_on">) =>
    request<PartOrder>(`/work-orders/${id}/part-orders`, { method: "POST", body: JSON.stringify(payload) }),
  updatePartOrder: (id: string, partOrderId: string, status: "received" | "cancelled") =>
    request<PartOrder>(`/work-orders/${id}/part-orders/${partOrderId}`, { method: "PATCH", body: JSON.stringify({ status }) }),
  reschedulePartOrder: (id: string, partOrderId: string, expected_on: string, version: number) =>
    request<PartOrder>(`/work-orders/${id}/part-orders/${partOrderId}/schedule`, {
      method: "PATCH", body: JSON.stringify({ expected_on, version }),
    }),
  workOrderPhotos: (id: string) => request<WorkOrderPhoto[]>(`/work-orders/${id}/photos`),
  workOrderPhotoUrl: (id: string, photoId: string) => `${API_URL}/work-orders/${id}/photos/${photoId}`,
  uploadWorkOrderPhoto: (id: string, body: FormData) =>
    request<WorkOrderPhoto>(`/work-orders/${id}/photos`, { method: "POST", body }),
  setPhotoVisibility: (id: string, photoId: string, shared: boolean) =>
    request<void>(`/work-orders/${id}/photos/${photoId}`, {
      method: "PATCH", body: JSON.stringify({ shared_with_customer: shared }),
    }),
  deleteWorkOrderPhoto: (id: string, photoId: string) =>
    request<void>(`/work-orders/${id}/photos/${photoId}`, { method: "DELETE" }),
  publicWorkOrderPhotos: (id: string, token: string | null, signal?: AbortSignal) => request<WorkOrderPhoto[]>(`/public/estimates/${id}/photos`, {
    method: "POST", body: JSON.stringify({ token }), signal,
  }),
  publicWorkOrderPhoto: async (resource: "estimates" | "service-tracking", id: string, photoId: string, token: string | null, signal?: AbortSignal) =>
    (await apiResponse(`/public/${resource}/${id}/photos/${photoId}`, {
      method: "POST", body: JSON.stringify({ token }), signal,
    })).blob(),
  saveSpeechObdCorrection: (payload: Omit<SpeechObdCorrection, "id" | "created_at"> & { confirmation_token: string }) =>
    request<SpeechObdCorrection>("/speech-evaluations/obd-corrections", { method: "POST", body: JSON.stringify(payload) }),
  getWorkOrderReview: (id: string) => request<WorkOrderReview>(`/work-orders/${id}/review`),
  previewRepeatFaults: (vehicleId: string, codes: string[], signal?: AbortSignal) => {
    const query = new URLSearchParams();
    for (const code of codes) query.append("codes", code);
    return request<RepeatFaultCandidate[]>(`/vehicles/${vehicleId}/repeat-faults?${query}`, { signal });
  },
  getRepeatFault: (id: string, signal?: AbortSignal) =>
    request<RepeatFault>(`/work-orders/${id}/repeat-fault`, { signal }),
  repeatRepairQuality: (filters: RepeatRepairQualityFilters, offset: number, limit: number, signal: AbortSignal) => {
    const query = qualityQuery(filters);
    query.set("offset", String(offset));
    query.set("limit", String(limit));
    return request<RepeatRepairQualityPage>(`/quality/repeat-repairs?${query}`, { cache: "no-store", signal });
  },
  repeatRepairQualityPdfPath: (filters: RepeatRepairQualityFilters, language: "tr" | "en") =>
    qualityExportPath(filters, language, "pdf"),
  repeatRepairQualityCsvUrl: (filters: RepeatRepairQualityFilters, language: "tr" | "en") =>
    `${API_URL}${qualityExportPath(filters, language, "csv")}`,
  repeatRepairQualityReviewers: (signal: AbortSignal) =>
    request<RepeatRepairQualityReviewer[]>("/quality/repeat-repairs/reviewers", { cache: "no-store", signal }),
  getRepairWarrantyTerms: (id: string, signal: AbortSignal) =>
    request<RepairWarrantyTerms>(`/work-orders/${encodeURIComponent(id)}/warranty-terms`, { cache: "no-store", signal }),
  saveRepairWarrantyTerms: (id: string, terms: RepairWarrantyTerms) =>
    request<RepairWarrantyTerms>(`/work-orders/${encodeURIComponent(id)}/warranty-terms`, {
      method: "PUT", body: JSON.stringify(terms),
    }),
  saveReturnWarranty: (id: string, decision: ReturnWarrantyInput) =>
    request<ReturnWarrantyDecision>(`/quality/repeat-repairs/${encodeURIComponent(id)}/warranty`, {
      method: "PUT", body: JSON.stringify(decision),
    }),
  saveRepeatFaultReview: (id: string, input: Pick<RepeatFaultReview, "decision" | "previous_order_id"> & { version: string | null; repeat_reason?: string }) =>
    request<RepeatFaultReview>(`/work-orders/${id}/repeat-fault`, {
      method: "PUT", body: JSON.stringify(input),
    }),
  getVehicleObdHistory: (vehicleId: string, code: string) =>
    request<WorkOrder[]>(`/vehicles/${vehicleId}/obd/${encodeURIComponent(code)}/history`),
  workOrderReviewsCsvUrl: `${API_URL}/work-orders/reviews/export.csv`,
  createWorkOrder: (payload: Record<string, unknown>, signal?: AbortSignal) =>
    request<WorkOrder>("/work-orders", { method: "POST", body: JSON.stringify(payload), signal }),
  deliverySuggestion: (payload: DeliverySuggestionInput, signal?: AbortSignal) =>
    request<DeliverySuggestion>("/work-orders/delivery-suggestion", { method: "POST", body: JSON.stringify(payload), signal }),
  updateWorkOrder: (id: string, payload: Record<string, unknown>) =>
    request<WorkOrder>(`/work-orders/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deliverWorkOrder: (id: string, details?: HandoverDetails) =>
    request<WorkOrder>(`/work-orders/${id}/deliver`, { method: "POST", body: details && JSON.stringify(details) }),
  workOrderHandover: (id: string, signal?: AbortSignal) =>
    request<WorkOrderHandover>(`/work-orders/${encodeURIComponent(id)}/handover`, { signal }),
  handoverTrackingLink: (id: string) =>
    request<{ tracking_url: string }>(`/work-orders/${id}/handover/tracking-link`, { cache: "no-store" }),
  updateCustomerProgress: (id: string, payload: CustomerProgressUpdate) =>
    request<WorkOrder>(`/work-orders/${id}/customer-progress`, { method: "PUT", body: JSON.stringify(payload) }),
  updateRepairDelay: (id: string, payload: { reason: string | null; previous_reason: string | null; completed_at: string }) =>
    request<WorkOrder>(`/work-orders/${id}/repair-delay`, { method: "PATCH", body: JSON.stringify(payload) }),
  deliveryDelayShare: (id: string) => request<DeliveryDelayShare>(`/work-orders/${id}/delivery-share`, { cache: "no-store" }),
  workOrderCustomerPhone: (id: string) =>
    request<WorkOrderCustomerPhone>(`/work-orders/${id}/customer-phone`, { cache: "no-store" }),
  updateWorkOrderCustomerPhone: (id: string, payload: WorkOrderCustomerPhoneUpdate) =>
    request<WorkOrderCustomerPhone>(`/work-orders/${id}/customer-phone`, { method: "PATCH", body: JSON.stringify(payload) }),
  workOrderCustomerEmail: (id: string) =>
    request<{ customer_email: string | null }>(`/work-orders/${id}/customer-email`, { cache: "no-store" }),
  updateWorkOrderCustomerEmail: (id: string, email: string | null, previous: string | null) =>
    request<{ customer_email: string | null }>(`/work-orders/${id}/customer-email`, {
      method: "PATCH", body: JSON.stringify({ customer_email: email, previous_email: previous }),
    }),
  workOrderCustomerNotifications: (id: string) =>
    request<CustomerNotification[]>(`/work-orders/${id}/customer-notifications`, { cache: "no-store" }),
  recordWorkOrderCustomerNotification: (id: string, requestId: string, planRevision?: number) =>
    request<CustomerNotification>(`/work-orders/${id}/customer-notifications`, {
      method: "POST", body: JSON.stringify({ request_id: requestId, delivery_plan_revision: planRevision }),
    }),
  workshopQueue: (signal?: AbortSignal) => request<WorkshopQueue>("/workshop-queue", { signal }),
  partReminderBatches: (
    filters: PartReminderHistoryFilters, before?: string, signal?: AbortSignal, beforeWorkOrder?: string,
  ) => {
    const query = partReminderHistoryQuery(filters);
    if (before) query.set("before", before);
    if (beforeWorkOrder) query.set("before_work_order", beforeWorkOrder);
    return request<PartReminderBatchHistory>(`/workshop-queue/part-reminder-batches?${query}`, { signal, cache: "no-store" });
  },
  partReminderHistoryCsvUrl: (filters: PartReminderHistoryFilters, language: "tr" | "en", units?: PartReminderReportUnits) =>
    `${API_URL}${partReminderReportPath(filters, language, "csv", units)}`,
  partReminderHistoryPdfPath: (filters: PartReminderHistoryFilters, language: "tr" | "en", units?: PartReminderReportUnits) =>
    partReminderReportPath(filters, language, "pdf", units),
  partReminderSavedFilters: (signal: AbortSignal) =>
    request<PartReminderSavedFilter[]>(PART_REMINDER_SAVED_FILTERS_PATH, { signal, cache: "no-store" }),
  savePartReminderFilter: (
    name: string, filters: PartReminderHistoryFilters, units: PartReminderReportUnits,
    id?: string, source?: { id: string; revision: number },
  ) =>
    request<PartReminderSavedFilter>(id ? `${PART_REMINDER_SAVED_FILTERS_PATH}/${id}` : PART_REMINDER_SAVED_FILTERS_PATH, {
      method: id ? "PUT" : "POST",
      body: JSON.stringify({ name, filters: Object.fromEntries(partReminderHistoryQuery(filters, units)), source }),
    }),
  previewPartReminderFilterSource: (id: string, signal: AbortSignal) =>
    request<PartReminderFilterComparison>(`${PART_REMINDER_SAVED_FILTERS_PATH}/${id}/source`, { signal, cache: "no-store" }),
  refreshPartReminderSavedFilter: (
    id: string, comparison: PartReminderFilterComparison, fields: (keyof PartReminderHistoryFilters)[],
  ) =>
    request<PartReminderSavedFilter>(`${PART_REMINDER_SAVED_FILTERS_PATH}/${id}/source`, {
      method: "PUT",
      body: JSON.stringify({ copy_revision: comparison.personal.revision, source_revision: comparison.source.revision, fields }),
    }),
  deletePartReminderSavedFilter: (id: string) =>
    request<void>(`${PART_REMINDER_SAVED_FILTERS_PATH}/${id}`, { method: "DELETE" }),
  setPartReminderDefaultFilter: (id: string, isDefault: boolean) =>
    request<void>(`${PART_REMINDER_SAVED_FILTERS_PATH}/${id}/default`, {
      method: "PUT", body: JSON.stringify({ is_default: isDefault }),
    }),
  setPartReminderFilterSharing: (id: string, isShared: boolean) =>
    request<void>(`${PART_REMINDER_SAVED_FILTERS_PATH}/${id}/sharing`, {
      method: "PUT", body: JSON.stringify({ is_shared: isShared }),
    }),
  sendPartReminderBatch: (requestId: string, selection: { targets: PartReminderBatchTarget[] } | { retry_of: string }) =>
    request<PartReminderBatch>("/workshop-queue/part-reminder-batches", {
      method: "POST", body: JSON.stringify({ request_id: requestId, ...selection }),
    }),
  partReadyNotifications: (signal?: AbortSignal) =>
    request<PartReadyNotification[]>("/part-ready-notifications", { signal, cache: "no-store" }),
  readPartReadyNotification: (id: string) => request<void>(`/part-ready-notifications/${id}/read`, { method: "PATCH" }),
  workOrderPartNotifications: (id: string, signal?: AbortSignal) =>
    request<PartNotificationStatus[]>(`/work-orders/${encodeURIComponent(id)}/part-notifications`, { signal, cache: "no-store" }),
  remindPartNotification: (orderId: string, receiptId: string, requestId: string, overdueOnly = false) =>
    request<WorkshopPartReminder>(`/work-orders/${orderId}/part-notifications/${receiptId}/reminders`, {
      method: "POST", body: JSON.stringify({ request_id: requestId, overdue_only: overdueOnly }),
    }),
  listInvoices: () => request<Invoice[]>("/invoices"),
  getInvoice: (id: string) => request<Invoice>(`/invoices/${id}`),
  financialPdfPath: (resource: "estimates" | "invoices", id: string, language: "tr" | "en") =>
    `/${resource}/${id}/pdf?language=${language}`,
  financeSummary: () => request<FinanceSummary>("/finance/summary"),
  dailyCollections: (day: string, signal?: AbortSignal) =>
    request<DailyCollections>(`/finance/daily-collections${day ? `?day=${encodeURIComponent(day)}` : ""}`, { signal }),
  saveDailyCashCount: (day: string, payload: DailyCashCountInput & { version: string | null; observed_net_cash: string }) =>
    request<DailyCashCount>(`/finance/daily-collections/cash-count?day=${encodeURIComponent(day)}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  createInvoice: (workOrderId: string, payload: InvoiceCreatePayload) =>
    request<Invoice>(`/work-orders/${workOrderId}/invoice`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  recordPayment: (invoiceId: string, payload: PaymentCreatePayload) =>
    request<Invoice>(`/invoices/${invoiceId}/payments`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  startTestCardPayment: (invoiceId: string, amount: string, cardLast4: string) =>
    request<CardPaymentStartResult>(`/invoices/${invoiceId}/card-payment/start`, {
      method: "POST",
      body: JSON.stringify({ amount, card_last4: cardLast4 }),
    }),
  testCardChallengeDetails: (challengeId: string, token: string) =>
    request<CardChallenge>(`/card-payment/challenges/${challengeId}/details`, {
      method: "POST",
      body: JSON.stringify({ token }),
    }),
  verifyTestCardChallenge: (challengeId: string, token: string, code: string) =>
    request<CardChallengeVerifyResult>(`/card-payment/challenges/${challengeId}/verify`, {
      method: "POST",
      body: JSON.stringify({ token, code }),
    }),
  listInventoryParts: () => request<InventoryPart[]>("/inventory/parts"),
  listStockReservations: (partId: string, signal?: AbortSignal) =>
    request<StockReservation[]>(`/inventory/parts/${partId}/reservations`, { signal }),
  inventorySummary: () => request<InventorySummary>("/inventory/summary"),
  stockMovementPage: (filters: StockMovementFilters, offset: number, signal?: AbortSignal) => {
    const query = stockMovementQuery(filters);
    query.set("offset", String(offset));
    return request<StockMovementPage>(`/inventory/movements/page?${query}`, { signal });
  },
  stockMovementCsvUrl: (filters: StockMovementFilters) =>
    `${API_URL}/inventory/movements/export.csv?${stockMovementQuery(filters)}`,
  stockMovementPdfPath: (filters: StockMovementFilters, language: "tr" | "en") => {
    const query = stockMovementQuery(filters);
    query.set("language", language);
    return `/inventory/movements/export.pdf?${query}`;
  },
  createInventoryPart: (payload: Record<string, unknown>) =>
    request<InventoryPart>("/inventory/parts", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateInventoryPart: (id: string, payload: Record<string, unknown>) =>
    request<InventoryPart>(`/inventory/parts/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  recordStockMovement: (
    id: string,
    payload: { movement_type: "stock_in" | "stock_out"; quantity: string; notes: string | null },
  ) => request<InventoryPart>(`/inventory/parts/${id}/movements`, {
    method: "POST",
    body: JSON.stringify(payload),
  }),
  extractionPreview: (text: string) =>
    request<ExtractionPreview>("/ai/extract-preview", {
      method: "POST",
      body: JSON.stringify({ text }),
    }),
  aiStatus: () => request<AIRuntimeStatus>("/ai/status"),
  transcribeAudio: (audio: Blob) => {
    const form = new FormData();
    const extension = audio.type.includes("ogg") ? "ogg" : audio.type.includes("wav") ? "wav" : audio.type.includes("flac") ? "flac" : "webm";
    form.append("audio", audio, audio instanceof File ? audio.name : `servis-kaydi.${extension}`);
    form.append("retain_audio", "false");
    return request<TranscriptionResult>("/audio/transcribe", { method: "POST", body: form });
  },
  searchCases: (
    query: string,
    dtcCode?: string,
    searchMode: "hybrid" | "keyword" | "semantic" = "hybrid",
  ) =>
    request<CaseSearchResult[]>("/cases/search", {
      method: "POST",
      body: JSON.stringify({
        query,
        dtc_code: dtcCode || null,
        limit: 6,
        search_mode: searchMode,
        approved_only: false,
      }),
    }),
  evidenceAssistance: (
    query: string,
    dtcCode: string,
    searchMode: EvaluationMode,
  ) => request<EvidenceResponse>("/cases/evidence", {
    method: "POST",
    body: JSON.stringify({
      query,
      dtc_code: dtcCode || null,
      search_mode: searchMode,
    }),
  }),
  listAppointments: () => request<Appointment[]>("/appointments"),
  listAppointmentHistory: (id: string, signal?: AbortSignal) =>
    request<AppointmentScheduleChange[]>(`/appointments/${id}/history`, { signal }),
  listTechnicians: () => request<Technician[]>("/technicians"),
  technicianSummary: () => request<TechnicianSummary>("/technicians/summary"),
  createTechnician: (payload: {
    full_name: string;
    specialty: string | null;
    phone: string | null;
    weekly_capacity_hours: string;
    color: string;
  }) => request<Technician>("/technicians", {
    method: "POST",
    body: JSON.stringify(payload),
  }),
  updateTechnician: (id: string, payload: Partial<{
    full_name: string;
    specialty: string | null;
    phone: string | null;
    weekly_capacity_hours: string;
    color: string;
    active: boolean;
    notification_user_id: string | null;
  }>) => request<Technician>(`/technicians/${id}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  }),
  createAppointment: (payload: {
    vehicle_id: string;
    work_order_id?: string | null;
    maintenance_reminder_id?: string | null;
    scheduled_start: string;
    scheduled_end: string;
    service_type: string;
    customer_complaint: string;
    technician_id: string | null;
    assigned_technician?: string | null;
    notes: string | null;
  }) => request<Appointment>("/appointments", {
    method: "POST",
    body: JSON.stringify(payload),
  }),
  updateAppointment: (id: string, payload: Partial<{
    expected_updated_at: string;
    vehicle_id: string;
    scheduled_start: string;
    scheduled_end: string;
    service_type: string;
    customer_complaint: string;
    status: AppointmentStatus;
    technician_id: string | null;
    assigned_technician: string | null;
    notes: string | null;
  }>) => request<Appointment>(`/appointments/${id}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  }),
  listMaintenanceReminders: () => request<MaintenanceReminder[]>("/maintenance-reminders"),
  createMaintenanceReminder: (payload: {
    vehicle_id: string;
    title: string;
    due_date: string | null;
    due_mileage: number | null;
    notes: string | null;
  }) => request<MaintenanceReminder>("/maintenance-reminders", {
    method: "POST",
    body: JSON.stringify(payload),
  }),
  updateMaintenanceReminder: (id: string, payload: Partial<{
    vehicle_id: string;
    title: string;
    due_date: string | null;
    due_mileage: number | null;
    status: ReminderStatus;
    completed_mileage: number | null;
    next_service: { due_date: string | null; due_mileage: number | null };
    notes: string | null;
  }>) => request<MaintenanceReminder>(`/maintenance-reminders/${id}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  }),
  scheduleSummary: () => request<ScheduleSummary>("/schedule/summary"),
  listInspections: () => request<InspectionReport[]>("/inspections"),
  createInspection: (workOrderId: string) =>
    request<InspectionReport>(`/work-orders/${workOrderId}/inspection`, { method: "POST" }),
  updateInspection: (id: string, payload: {
    status?: InspectionStatus;
    odometer: number | null;
    technician_name: string | null;
    notes: string | null;
    mechanic_approved: boolean;
    items: Array<{
      item_key: string;
      condition: InspectionCondition;
      measurement: string | null;
      notes: string | null;
      resolved: boolean;
    }>;
  }) => request<InspectionReport>(`/inspections/${id}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  }),
  listEstimates: () => request<Estimate[]>("/estimates", { cache: "no-store" }),
  estimateDecisionNotifications: (signal?: AbortSignal) =>
    request<EstimateDecisionNotification[]>("/estimate-decision-notifications", { signal, cache: "no-store" }),
  readEstimateDecisionNotification: (id: string) =>
    request<void>(`/estimate-decision-notifications/${id}/read`, { method: "PATCH" }),
  createEstimate: (workOrderId: string, payload: {
    line_items: InvoiceCreatePayload["line_items"];
    discount_amount: string;
    notes: string | null;
    valid_until: string;
    deposit_mode: DepositMode;
    deposit_value: string;
  }) => request<Estimate>(`/work-orders/${workOrderId}/estimates`, {
    method: "POST",
    body: JSON.stringify(payload),
  }),
  sendEstimate: (id: string) => request<EstimateSendResponse>(`/estimates/${id}/send`, {
    method: "POST",
  }),
  requestEstimateExtra: (id: string, payload: EstimateExtraInput) =>
    request<Estimate>(`/estimates/${id}/extras`, { method: "POST", body: JSON.stringify(payload) }),
  withdrawEstimateExtra: (id: string, extraId: string) =>
    request<Estimate>(`/estimates/${id}/extras/${extraId}/withdraw`, { method: "POST" }),
  refundDeposit: (id: string, reason: string, returnUnusedParts: boolean, manualRefundConfirmed: boolean) =>
    request<Estimate>(`/estimates/${id}/cancel-and-refund`, {
      method: "POST", body: JSON.stringify({ reason, return_unused_parts: returnUnusedParts, manual_refund_confirmed: manualRefundConfirmed }),
    }),
  decideEstimateExtra: (id: string, extraId: string, token: string | null, decision: "approved" | "rejected") =>
    request<PublicEstimate>(`/public/estimates/${id}/extras/${extraId}/decision`, {
      method: "POST", body: JSON.stringify({ token, decision }),
    }),
  convertEstimateToInvoice: (id: string, dueDate: string | null) =>
    request<Invoice>(`/estimates/${id}/invoice`, {
      method: "POST",
      body: JSON.stringify({ due_date: dueDate }),
    }),
  recordDeposit: (id: string, payload: ManualDepositPayload) =>
    request<Estimate>(`/estimates/${id}/deposit`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  startCustomerPayment: (id: string, token: string | null, stage: CustomerPaymentStage) =>
    request<CardPaymentStartResult>(`/public/estimates/${id}/payment/start`, {
      method: "POST",
      body: JSON.stringify({ token, stage }),
    }),
  customerChallengeDetails: (id: string, challengeId: string, token: string | null, challengeToken: string) =>
    request<CardChallenge>(`/public/estimates/${id}/payment/${challengeId}/details`, {
      method: "POST",
      body: JSON.stringify({ token, challenge_token: challengeToken }),
    }),
  verifyCustomerPayment: (id: string, challengeId: string, token: string | null, challengeToken: string, code: string) =>
    request<CardChallengeVerifyResult>(`/public/estimates/${id}/payment/${challengeId}/verify`, {
      method: "POST",
      body: JSON.stringify({ token, challenge_token: challengeToken, code }),
    }),
  publicEstimateDetails: (id: string, token: string | null) =>
    request<PublicEstimate>(`/public/estimates/${id}/details`, {
      method: "POST",
      body: JSON.stringify({ token }),
    }),
  publicWorkOrderTracking: (id: string, token: string | null, signal?: AbortSignal) =>
    request<PublicWorkOrderTracking>(`/public/service-tracking/${id}/details`, {
      method: "POST", body: JSON.stringify({ token }), signal,
    }),
  publicEstimateDecision: (
    id: string,
    token: string | null,
    decision: "approved" | "rejected",
    note: string | null,
  ) => request<PublicEstimate>(`/public/estimates/${id}/decision`, {
    method: "POST",
    body: JSON.stringify({ token, decision, note }),
  }),
};

