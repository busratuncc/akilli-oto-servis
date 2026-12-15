import type {
  CaseSearchResult,
  AIRuntimeStatus,
  DashboardSummary,
  AnalyticsOverview,
  ExtractionPreview,
  Vehicle,
  VehicleHistory,
  WorkOrder,
  CustomerProgressUpdate,
  WorkshopQueue,
  WorkOrderPhoto,
  TeamMember,
  TeamInvite,
  StaffRole,
  WorkOrderReview,
  RepeatFault,
  RepeatFaultCandidate,
  RepeatFaultReview,
  SpeechEvaluation,
  SpeechEvaluationInput,
  SpeechObdCorrection,
  SpeechObdCorrectionFilters,
  TranscriptionResult,
  AuthMessage,
  AuthResponse,
  RegistrationPayload,
  ProfileUpdatePayload,
  AuditEvent,
  FinanceSummary,
  Invoice,
  InvoiceCreatePayload,
  PaymentCreatePayload,
  InventoryPart,
  InventorySummary,
  StockMovementFilters,
  StockMovementPage,
  StockReservation,
  ReservedWorkOrderPart,
  PartOrder,
  CardPaymentStartResult,
  CardChallenge,
  CardChallengeVerifyResult,
  EvaluationMode,
  EvaluationQuery,
  EvaluationQueryKind,
  EvaluationRun,
  EvaluationSummary,
  EvidenceResponse,
  Appointment,
  AppointmentScheduleChange,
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

const API_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000/api";

export class ApiError extends Error {
  constructor(message: string, public status: number, public detail?: unknown) {
    super(message);
    this.name = "ApiError";
  }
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

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await apiResponse(path, init);
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

async function requestPdf(path: string): Promise<{ blob: Blob; filename: string }> {
  const response = await apiResponse(path);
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

function speechObdCorrectionQuery(recordingId: string | null, filters: SpeechObdCorrectionFilters) {
  const query = vehicleHistoryQuery(filters.startDate, filters.endDate);
  if (recordingId) query.set("recording_id", recordingId);
  if (filters.confirmedCode) query.set("confirmed_code", filters.confirmedCode);
  return query;
}

function stockMovementQuery(filters: StockMovementFilters) {
  const query = vehicleHistoryQuery(filters.startDate, filters.endDate);
  if (filters.partId) query.set("part_id", filters.partId);
  if (filters.movementType) query.set("movement_type", filters.movementType);
  if (filters.workOrderId) query.set("work_order_id", filters.workOrderId);
  return query;
}

export const api = {
  register: (payload: RegistrationPayload) =>
    request<AuthResponse>("/auth/register", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  requestOtp: (email: string, language: "tr" | "en") =>
    request<AuthMessage>("/auth/request-otp", {
      method: "POST",
      body: JSON.stringify({ email, language }),
    }),
  verifyOtp: (email: string, code: string, language: "tr" | "en") =>
    request<AuthResponse>("/auth/verify", {
      method: "POST",
      body: JSON.stringify({ email, code, language }),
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
  vehicleHistoryPdf: (id: string, language: "tr" | "en", startDate: string, endDate: string) => {
    const query = vehicleHistoryQuery(startDate, endDate);
    query.set("language", language);
    return requestPdf(`/vehicles/${id}/history/pdf?${query}`);
  },
  createVehicle: (payload: Record<string, unknown>) =>
    request<Vehicle>("/vehicles", { method: "POST", body: JSON.stringify(payload) }),
  updateVehicle: (id: string, payload: Record<string, unknown>) =>
    request<Vehicle>(`/vehicles/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  setVehicleArchived: (id: string, archived: boolean) =>
    request<Vehicle>(`/vehicles/${id}/archive`, { method: "PATCH", body: JSON.stringify({ archived }) }),
  deleteVehicle: (id: string) => request<void>(`/vehicles/${id}`, { method: "DELETE" }),
  listWorkOrders: () => request<WorkOrder[]>("/work-orders"),
  listWorkOrderReservedParts: (id: string, signal?: AbortSignal) =>
    request<ReservedWorkOrderPart[]>(`/work-orders/${id}/reserved-parts`, { signal }),
  listPartOrders: (id: string, signal?: AbortSignal) =>
    request<PartOrder[]>(`/work-orders/${id}/part-orders`, { signal }),
  createPartOrder: (id: string, payload: Pick<PartOrder, "part_id" | "quantity" | "supplier" | "expected_on">) =>
    request<PartOrder>(`/work-orders/${id}/part-orders`, { method: "POST", body: JSON.stringify(payload) }),
  updatePartOrder: (id: string, partOrderId: string, status: "received" | "cancelled") =>
    request<PartOrder>(`/work-orders/${id}/part-orders/${partOrderId}`, { method: "PATCH", body: JSON.stringify({ status }) }),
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
  publicWorkOrderPhotos: (id: string, token: string) => request<WorkOrderPhoto[]>(`/public/estimates/${id}/photos`, {
    method: "POST", body: JSON.stringify({ token }),
  }),
  publicWorkOrderPhoto: async (id: string, photoId: string, token: string) =>
    (await apiResponse(`/public/estimates/${id}/photos/${photoId}`, {
      method: "POST", body: JSON.stringify({ token }),
    })).blob(),
  listSpeechEvaluations: () => request<SpeechEvaluation[]>("/speech-evaluations"),
  saveSpeechEvaluation: (payload: SpeechEvaluationInput) =>
    request<SpeechEvaluation>("/speech-evaluations", { method: "POST", body: JSON.stringify(payload) }),
  listSpeechObdCorrections: (recordingId: string | null, filters: SpeechObdCorrectionFilters, offset: number, limit: number, signal: AbortSignal) => {
    const query = speechObdCorrectionQuery(recordingId, filters);
    query.set("offset", String(offset));
    query.set("limit", String(limit));
    return request<SpeechObdCorrection[]>("/speech-evaluations/obd-corrections?" + query, { signal });
  },
  speechObdCorrectionsCsvUrl: (recordingId: string | null, filters: SpeechObdCorrectionFilters) =>
    API_URL + "/speech-evaluations/obd-corrections/export.csv?" + speechObdCorrectionQuery(recordingId, filters),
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
  saveRepeatFaultReview: (id: string, input: Pick<RepeatFaultReview, "decision" | "previous_order_id"> & { version: string | null }) =>
    request<RepeatFaultReview>(`/work-orders/${id}/repeat-fault`, {
      method: "PUT", body: JSON.stringify(input),
    }),
  getVehicleObdHistory: (vehicleId: string, code: string) =>
    request<WorkOrder[]>(`/vehicles/${vehicleId}/obd/${encodeURIComponent(code)}/history`),
  workOrderReviewsCsvUrl: `${API_URL}/work-orders/reviews/export.csv`,
  createWorkOrder: (payload: Record<string, unknown>) =>
    request<WorkOrder>("/work-orders", { method: "POST", body: JSON.stringify(payload) }),
  updateWorkOrder: (id: string, payload: Record<string, unknown>) =>
    request<WorkOrder>(`/work-orders/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deliverWorkOrder: (id: string) =>
    request<WorkOrder>(`/work-orders/${id}/deliver`, { method: "POST" }),
  updateCustomerProgress: (id: string, payload: CustomerProgressUpdate) =>
    request<WorkOrder>(`/work-orders/${id}/customer-progress`, { method: "PUT", body: JSON.stringify(payload) }),
  workshopQueue: (signal?: AbortSignal) => request<WorkshopQueue>("/workshop-queue", { signal }),
  listInvoices: () => request<Invoice[]>("/invoices"),
  getInvoice: (id: string) => request<Invoice>(`/invoices/${id}`),
  financialPdf: (resource: "estimates" | "invoices", id: string, language: "tr" | "en") =>
    requestPdf(`/${resource}/${id}/pdf?language=${language}`),
  financeSummary: () => request<FinanceSummary>("/finance/summary"),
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
  stockMovementPdf: (filters: StockMovementFilters, language: "tr" | "en") => {
    const query = stockMovementQuery(filters);
    query.set("language", language);
    return requestPdf(`/inventory/movements/export.pdf?${query}`);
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
  listEvaluationQueries: () => request<EvaluationQuery[]>("/evaluation/queries"),
  createEvaluationQuery: (payload: {
    name: string;
    query_text: string;
    query_kind: EvaluationQueryKind;
    dtc_code: string | null;
    expected_work_order_id: string;
    notes: string | null;
  }) => request<EvaluationQuery>("/evaluation/queries", {
    method: "POST",
    body: JSON.stringify(payload),
  }),
  deleteEvaluationQuery: (id: string) =>
    request<void>(`/evaluation/queries/${id}`, { method: "DELETE" }),
  listEvaluationRuns: () => request<EvaluationRun[]>("/evaluation/runs"),
  evaluationRunCsvUrl: (id: string) => `${API_URL}/evaluation/runs/${id}/export.csv`,
  runEvaluation: (modes: EvaluationMode[], topK: number) =>
    request<EvaluationRun>("/evaluation/runs", {
      method: "POST",
      body: JSON.stringify({ modes, top_k: topK }),
    }),
  evaluationSummary: () => request<EvaluationSummary>("/evaluation/summary"),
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
  listEstimates: () => request<Estimate[]>("/estimates"),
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
  refundDeposit: (id: string, reason: string, returnUnusedParts: boolean) =>
    request<Estimate>(`/estimates/${id}/cancel-and-refund`, {
      method: "POST", body: JSON.stringify({ reason, return_unused_parts: returnUnusedParts }),
    }),
  decideEstimateExtra: (id: string, extraId: string, token: string, decision: "approved" | "rejected") =>
    request<PublicEstimate>(`/public/estimates/${id}/extras/${extraId}/decision`, {
      method: "POST", body: JSON.stringify({ token, decision }),
    }),
  convertEstimateToInvoice: (id: string, dueDate: string | null) =>
    request<Invoice>(`/estimates/${id}/invoice`, {
      method: "POST",
      body: JSON.stringify({ due_date: dueDate }),
    }),
  recordCashDeposit: (id: string, note: string) =>
    request<Estimate>(`/estimates/${id}/cash-deposit`, {
      method: "POST",
      body: JSON.stringify({ note }),
    }),
  startCustomerPayment: (id: string, token: string, stage: CustomerPaymentStage) =>
    request<CardPaymentStartResult>(`/public/estimates/${id}/payment/start`, {
      method: "POST",
      body: JSON.stringify({ token, stage }),
    }),
  customerChallengeDetails: (id: string, challengeId: string, token: string, challengeToken: string) =>
    request<CardChallenge>(`/public/estimates/${id}/payment/${challengeId}/details`, {
      method: "POST",
      body: JSON.stringify({ token, challenge_token: challengeToken }),
    }),
  verifyCustomerPayment: (id: string, challengeId: string, token: string, challengeToken: string, code: string) =>
    request<CardChallengeVerifyResult>(`/public/estimates/${id}/payment/${challengeId}/verify`, {
      method: "POST",
      body: JSON.stringify({ token, challenge_token: challengeToken, code }),
    }),
  publicEstimateDetails: (id: string, token: string) =>
    request<PublicEstimate>(`/public/estimates/${id}/details`, {
      method: "POST",
      body: JSON.stringify({ token }),
    }),
  publicEstimateDecision: (
    id: string,
    token: string,
    decision: "approved" | "rejected",
    note: string | null,
  ) => request<PublicEstimate>(`/public/estimates/${id}/decision`, {
    method: "POST",
    body: JSON.stringify({ token, decision, note }),
  }),
};

