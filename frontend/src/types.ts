export type NoticeTone = "success" | "info";
export type NoticeDetailItem = { id: string; label: string; before: string; after?: string };
export type NoticeDetail = { label: string; items: NoticeDetailItem[]; emptyMessage: string };
export type Notify = (message: string, tone?: NoticeTone, details?: NoticeDetail[]) => void;

export type Vehicle = {
  id: string;
  anonymous_code: string;
  brand: string;
  model: string;
  model_year: number | null;
  engine: string | null;
  fuel_type: string | null;
  mileage: number | null;
  archived_at: string | null;
  has_history: boolean;
  created_at: string;
};

export type VehicleHistory = {
  vehicle: Vehicle;
  events: {
    id: string;
    kind: "appointment" | "inspection" | "reminder" | "repair_completed" | "delivered";
    occurred_at: string;
    work_order_id: string | null;
    title: string | null;
    status: string | null;
    mileage: number | null;
  }[];
  work_orders: Pick<WorkOrder, "id" | "status" | "customer_complaint" | "diagnosis" | "actions" | "result"
    | "mileage" | "created_at" | "completed_at" | "delivered_at" | "dtc_codes">[];
  invoices: Pick<Invoice, "id" | "work_order_id" | "invoice_number" | "status" | "currency" | "issued_at"
    | "total_amount" | "paid_amount" | "balance_due">[] | null;
};

export type DtcCode = {
  id?: string;
  code: string;
  description?: string | null;
};

export type WorkOrderStatus =
  | "draft"
  | "inspection"
  | "repairing"
  | "waiting_parts"
  | "completed"
  | "cancelled";

export type RepairWaitReason = "parts" | "customer_approval" | "other_job" | "other";
export type RepairTimerChange = {
  revision: number;
} & ({ action: "pause"; reason: RepairWaitReason } | { action: "start" | "resume" | "finish" });

export type RepairTimer = {
  revision: number;
  state: "idle" | "active" | "waiting";
  active_seconds: number;
  waiting_seconds: number;
  wait_reason: RepairWaitReason | null;
  work_order_status: WorkOrderStatus;
  can_change: boolean;
};

export type WorkOrderProfit = {
  invoice_state: "missing" | "cancelled" | "issued";
  currency: string;
  provisional: boolean;
  invoice_net: string | null;
  part_cost: string | null;
  active_seconds: number | null;
  hourly_labor_cost: string | null;
  labor_cost: string | null;
  gross_profit: string | null;
  parts: { line_id: string; description: string; quantity: string; unit_cost: string | null }[];
};

export type WorkOrderCostsUpdate = {
  hourly_labor_cost?: string | null;
  previous_hourly_labor_cost?: string | null;
  part_costs: { line_id: string; unit_cost: string; previous_unit_cost: string | null }[];
};

export type WorkOrder = {
  id: string;
  vehicle_id: string;
  technician_id: string | null;
  estimated_labor_hours: string | null;
  actual_labor_hours: string | null;
  customer_complaint: string;
  mileage: number | null;
  symptoms: string | null;
  diagnosis: string | null;
  actions: string | null;
  result: string | null;
  status: WorkOrderStatus;
  approved_by_mechanic: boolean;
  voice_transcript: string | null;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
  delivered_at: string | null;
  delivered_by_name: string | null;
  expected_delivery_on: string | null;
  expected_delivery_time: string | null;
  initial_delivery_on: string | null;
  initial_delivery_time: string | null;
  delivery_plan_revision?: number;
  delivery_delay_reason?: string | null;
  repair_delay_reason: string | null;
  customer_update_note: string | null;
  customer_show_delivery_date?: boolean;
  customer_show_delivery_time?: boolean;
  customer_show_note?: boolean;
  customer_updated_at: string | null;
  dtc_codes: DtcCode[];
};

export type DeliverySuggestionInput = {
  vehicle_id: string;
  customer_complaint: string;
  symptoms: string;
  dtc_codes: { code: string }[];
};

export type DeliverySuggestion = { sample_count: number; median_minutes: number | null };

export type RepeatFaultCandidate = Pick<WorkOrder, "id" | "mileage" | "customer_complaint" | "diagnosis" | "actions" | "result"> & {
  completed_at: string;
  matched_codes: string[];
};

export type RepeatFaultReview = {
  previous_order_id: string;
  decision: "confirmed" | "separate";
  matched_codes: string[];
  repeat_reason: string | null;
  reviewed_at: string;
};

export type RepeatFault = {
  candidates: RepeatFaultCandidate[];
  review: RepeatFaultReview | null;
};

export type RepairWarrantyTerms = {
  part_valid_until: string | null;
  part_terms: string | null;
  labor_valid_until: string | null;
  labor_terms: string | null;
  revision: number;
};

export type WarrantyStatus = "covered" | "partial" | "not_covered" | "under_review";
export type WarrantyStatusFilter = WarrantyStatus | "unrecorded";
export type ReturnWarrantyDecision = {
  status: WarrantyStatus;
  reason: string;
  decided_by_name: string;
  decided_at: string;
  terms_revision: number;
  revision: number;
};

export type ReturnWarrantyInput = Pick<ReturnWarrantyDecision, "status" | "reason" | "terms_revision" | "revision"> & {
  previous_order_id: string;
  repeat_review_version: string;
};

export type RepeatRepairQualityRow = {
  work_order_id: string;
  vehicle_code: string;
  vehicle_description: string;
  returned_at: string;
  current_complaint: string;
  previous_order_id: string;
  previous_complaint: string;
  previous_diagnosis: string | null;
  previous_actions: string | null;
  previous_result: string | null;
  previous_completed_at: string | null;
  previous_delivered_at: string | null;
  days_to_return: number | null;
  return_clock: "delivery" | "repair_completion" | null;
  repeat_reason: string | null;
  reviewer_name: string | null;
  reason_recorded_at: string | null;
  warranty_terms?: RepairWarrantyTerms | null;
  warranty_decision?: ReturnWarrantyDecision | null;
  repeat_review_version?: string | null;
};

export type RepeatRepairQualitySummary = {
  vehicle_count: number;
  average_days_to_return: number | null;
  measured_returns: number;
  reason_recorded_count: number;
  reason_missing_count: number;
  warranty_counts: Record<WarrantyStatusFilter, number>;
};

export type RepeatRepairQualityPage = {
  rows: RepeatRepairQualityRow[];
  has_more: boolean;
  summary: RepeatRepairQualitySummary;
};

export type RepeatRepairQualityReviewer = { id: string; name: string };
export type RepeatRepairQualityFilters = {
  startDate: string;
  endDate: string;
  recordedStartDate: string;
  recordedEndDate: string;
  vehicleId: string;
  reason: string;
  reasonStatus: "" | "recorded" | "missing";
  warrantyStatus: "" | WarrantyStatusFilter;
  reviewerId: string;
};

export type CustomerProgressUpdate = Pick<WorkOrder, "expected_delivery_on" | "customer_update_note"> & {
  expected_delivery_time?: string | null;
  delivery_delay_reason?: string;
  customer_show_delivery_date?: boolean;
  customer_show_delivery_time?: boolean;
  customer_show_note?: boolean;
  version: string | null;
};

export type WorkshopAction = "send_estimate" | "renew_estimate" | "await_approval" | "await_deposit"
  | "renew_deposit" | "await_extra_approval" | "waiting_parts" | "parts_received" | "create_invoice" | "await_balance"
  | "ready_for_pickup" | "in_workshop" | "delivered";

export type WorkshopQueueItem = {
  work_order_id: string;
  vehicle_code: string;
  vehicle_description: string;
  technician_id: string | null;
  technician_name: string | null;
  status: WorkOrderStatus;
  action: WorkshopAction;
  expected_delivery_on: string | null;
  expected_delivery_time: string | null;
  initial_delivery_on: string | null;
  initial_delivery_time: string | null;
  completed_at: string | null;
  repair_vs_initial_seconds: number | null;
  repair_timer?: RepairTimer | null;
  repair_vs_current_seconds: number | null;
  handover_vs_current_seconds: number | null;
  delivery_delay_reason?: string | null;
  repair_delay_reason: string | null;
  delivery_state: "unscheduled" | "planned" | "today" | "overdue";
  customer_notification_state?: "pending" | "notified" | "renotify" | null;
  customer_notified_at?: string | null;
  invoice_id: string | null;
  has_estimate: boolean;
  balance_due: string | null;
  ordered_parts_count: number;
  parts_expected_on: string | null;
  pending_parts?: PendingPartOrder[];
  affected_parts?: AffectedPartOrder[];
  parts_delivery_conflict?: boolean;
  part_notification?: PartNotificationStatus | null;
  last_part_reminder?: WorkshopPartReminder | null;
  delivered_at: string | null;
  delivered_by_name: string | null;
};

export type AffectedPartOrder = {
  id: string;
  part_name: string;
  sku: string;
  previous_expected_on: string | null;
  expected_on: string;
};

export type PendingPartOrder = AffectedPartOrder & { quantity: string; unit: string };

export type PartReadyNotification = {
  receipt_id: string;
  work_order_id: string;
  vehicle_code: string;
  vehicle_description: string;
  created_at: string;
  reminded_at?: string | null;
};

export type PartNotificationReminder = {
  id: string;
  actor_name: string | null;
  reminded_at: string;
};

export type WorkshopPartReminder = PartNotificationReminder & { can_remind_at: string };

export type PartReminderBatchTarget = { work_order_id: string; receipt_id: string };

export type PartReminderResultStatus = "sent" | "skipped" | "failed";
export type PartReminderReadState = "read" | "unread" | "unavailable" | "reader_unknown" | "other_reader" | "not_sent";
export type PartReminderSummary = Record<PartReminderResultStatus | "read" | "unread" | "read_late", number> & {
  average_read_delay_seconds: number | null;
  shortest_read_delay_seconds: number | null;
  longest_read_delay_seconds: number | null;
};

export type PartReminderBatchResult = PartReminderBatchTarget & {
  vehicle_code: string | null;
  vehicle_description: string | null;
  technician_id: string | null;
  technician_name: string | null;
  status: PartReminderResultStatus;
  reason: string | null;
  read_state: PartReminderReadState;
  read_at: string | null;
  read_by_name: string | null;
  read_delay_seconds: number | null;
};

export type PartReminderBatch = {
  id: string;
  actor_name: string;
  created_at: string;
  retry_of: string | null;
  can_retry: boolean;
  results: PartReminderBatchResult[];
};

export type PartReminderSender = { id: string; name: string };

export type PartReminderHistoryFilters = {
  start_date: string;
  end_date: string;
  sender_id: string;
  technician_id: string;
  outcome: PartReminderResultStatus | "";
  read_state: "read" | "unread" | "read_late" | "";
  read_duration: "shortest" | "longest" | "";
  min_read_seconds: string;
  max_read_seconds: string;
  sort: "read_asc" | "read_desc" | "";
  search: string;
};

export type PartReminderReadUnit = "seconds" | "minutes" | "hours";
export type PartReminderReportUnits = { minimum: PartReminderReadUnit; maximum: PartReminderReadUnit };

export type PartReminderSavedCriteria = Partial<Omit<PartReminderHistoryFilters, "min_read_seconds" | "max_read_seconds"> & {
  min_read_seconds: number;
  max_read_seconds: number;
  min_read_unit: PartReminderReadUnit;
  max_read_unit: PartReminderReadUnit;
}>;

export type PartReminderSavedFilter = {
  id: string;
  name: string;
  filters: PartReminderSavedCriteria;
  is_default: boolean;
  is_shared: boolean;
  is_owned: boolean;
  shared_by?: string;
  revision: number;
  source?: { name: string; status: "current" | "updated" | "unavailable" };
};

export type PartReminderFilterComparison = {
  personal: Pick<PartReminderSavedFilter, "name" | "filters" | "revision">;
  source: Pick<PartReminderSavedFilter, "name" | "filters" | "revision">;
};

export type PartReminderBatchHistory = {
  batches: PartReminderBatch[];
  next_before: string | null;
  next_before_work_order: string | null;
  senders: PartReminderSender[];
  technicians: PartReminderSender[];
  summary: PartReminderSummary | null;
  duration_filter_options: { shortest: number | null; longest: number | null } | null;
};

export type PartNotificationStatus = {
  receipt_id: string;
  created_at: string;
  state: "read" | "unread" | "unassigned" | "closed" | "superseded";
  read_at: string | null;
  read_by_name: string | null;
  reminders?: PartNotificationReminder[];
};

export type PartDeliveryImpact = { affected_parts: AffectedPartOrder[]; latest_arrival: string | null };

export type PartOrder = {
  id: string;
  work_order_id: string;
  part_id: string;
  sku: string;
  part_name: string;
  unit: string;
  supplier: string;
  quantity: string;
  expected_on: string;
  status: "ordered" | "received" | "cancelled";
  created_at: string;
  received_at: string | null;
  previous_expected_on?: string | null;
  schedule_version?: number;
};

export type WorkshopQueue = {
  workshop_date: string;
  orders: WorkshopQueueItem[];
  delivered_orders: WorkshopQueueItem[];
};

export type HandoverMaintenance = {
  title: string;
  due_date: string | null;
  due_mileage: number | null;
};

export type HandoverDetails = {
  service_summary: string | null;
  maintenance: HandoverMaintenance | null;
};

export type CustomerHandover = HandoverDetails & {
  work_order_code: string;
  vehicle_description: string;
  delivered_at: string;
};

export type WorkOrderHandover = {
  work_order_id: string;
  vehicle_code: string;
  vehicle_description: string;
  state: "await_repair" | "await_invoice" | "await_extra_approval" | "await_balance" | "ready_for_pickup" | "delivered";
  invoice_id: string | null;
  has_estimate: boolean;
  balance_due: string | null;
  currency: string | null;
  actions: string | null;
  delivered_at: string | null;
  delivered_by_name: string | null;
  photos: WorkOrderPhoto[];
  inspection?: InspectionReport | null;
  customer_handover?: CustomerHandover | null;
};

export type WorkOrderReviewFields = {
  mileage: number | null;
  dtc_codes: string[];
  symptoms: string | null;
  diagnosis: string | null;
  actions: string | null;
  result: string | null;
};

export type WorkOrderReview = {
  draft: WorkOrderReviewFields | null;
  revisions: { id: string; created_at: string; verified_fields: WorkOrderReviewFields }[];
};

export type ExtractionPreview = {
  provider: string;
  raw_text: string;
  dtc_codes: string[];
  dtc_details: DtcCode[];
  mileage: number | null;
  probable_fields: Record<string, unknown>;
  warnings: string[];
};

export type CaseSearchResult = {
  work_order: WorkOrder;
  vehicle: Vehicle;
  match_reason: string;
  similarity_score: number | null;
  search_method: "keyword" | "semantic" | "hybrid" | "dtc";
};

export type TranscriptionObdCandidate = {
  start: number;
  fragment: string;
  suffix: string;
  audio_range?: { start_seconds: number; end_seconds: number } | null;
  confirmation_token: string;
};

export type TranscriptionResult = {
  recording_id: string;
  transcript: string;
  language: string;
  language_probability: number;
  duration_seconds: number;
  provider: string;
  audio_retained: boolean;
  obd_candidates: TranscriptionObdCandidate[];
};

export type SpeechObdCorrection = {
  id: string;
  recording_id: string;
  candidate_start: number;
  original_fragment: string;
  original_suffix: string;
  confirmed_code: string;
  created_at: string;
};

export type AIRuntimeStatus = {
  embedding_model: string;
  embedding_loaded: boolean;
  embedding_error: string | null;
  whisper_model: string;
  whisper_loaded: boolean;
  whisper_error: string | null;
};

export type DashboardSummary = {
  total_vehicles: number;
  total_work_orders: number;
  open_work_orders: number;
  completed_work_orders: number;
  approved_cases: number;
  status_counts: Partial<Record<WorkOrderStatus, number>>;
  recent_work_orders: WorkOrder[];
};

export type AnalyticsMetric = {
  current: number | null;
  previous: number | null;
  change_percent: number | null;
  numerator: number | null;
  denominator: number | null;
};

export type AnalyticsSeriesPoint = {
  day: string;
  invoiced: string;
  collected: string;
  completed_orders: number;
};

export type AnalyticsCategory = { key: string; count: number };

export type AnalyticsOverview = {
  period_days: number;
  period_start: string;
  period_end: string;
  previous_start: string;
  previous_end: string;
  timezone: string;
  generated_at: string;
  invoiced: AnalyticsMetric;
  collected: AnalyticsMetric;
  completed_orders: AnalyticsMetric;
  average_turnaround_hours: AnalyticsMetric;
  estimate_approval_rate: AnalyticsMetric;
  appointment_no_show_rate: AnalyticsMetric;
  active_work_orders: number;
  low_stock_parts: number;
  overdue_reminders: number;
  inspection_average_health: number | null;
  unresolved_critical_findings: number;
  series: AnalyticsSeriesPoint[];
  work_order_statuses: AnalyticsCategory[];
  estimate_funnel: AnalyticsCategory[];
  top_services: AnalyticsCategory[];
};

export type StaffRole = "mechanic" | "advisor";
export type WorkshopRole = "owner" | StaffRole;
export type TeamMember = { id: string; full_name: string; email: string; role: StaffRole };
export type TeamInvite = { id: string; email: string; role: StaffRole; expires_at: string };
export type WorkOrderPhoto = {
  id: string;
  stage: "before" | "after";
  caption: string | null;
  inspection_item_id: string | null;
  inspection_item_label: string | null;
  created_at: string;
  shared_with_customer?: boolean;
};

export type AuthUser = {
  id: string;
  workshop_id: string | null;
  role: WorkshopRole;
  email: string;
  full_name: string;
  workshop_name: string | null;
  phone_country_code: string;
  phone_number: string;
  preferred_language: "tr" | "en";
  marketing_consent: boolean;
  created_at: string;
  privacy_accepted_at: string;
  terms_accepted_at: string;
};

export type ProfileUpdatePayload = {
  full_name: string;
  workshop_name: string | null;
  phone_country_code: string;
  phone_number: string;
  marketing_consent: boolean;
};

export type AuditEvent = {
  id: string;
  actor_name: string | null;
  event_type: string;
  entity_type: string | null;
  entity_id: string | null;
  event_data: Record<string, unknown>;
  created_at: string;
};

export type RegistrationPayload = {
  full_name: string;
  workshop_name: string | null;
  email: string;
  password: string;
  phone_country_code: string;
  phone_number: string;
  preferred_language: "tr" | "en";
  privacy_accepted: true;
  terms_accepted: true;
  marketing_consent: boolean;
};

export type AuthResponse = {
  user: AuthUser;
  mailpit_url?: string | null;
};

export type AuthMessage = {
  message: string;
  user?: AuthUser | null;
  retry_after?: number | null;
  mailpit_url?: string | null;
  local_code?: string | null;
  needs_password_setup: boolean;
};

export type InvoiceItemType = "part" | "labor" | "other";
export type InvoiceStatus = "issued" | "partially_paid" | "paid" | "cancelled";
export type PaymentMethod = "cash" | "card_pos" | "test_card" | "bank_transfer" | "other";
export type ManualDepositMethod = Extract<PaymentMethod, "cash" | "card_pos" | "bank_transfer">;
export type ManualDepositPayload = { amount: string; method: ManualDepositMethod; reference: string | null; note: string };

export type InvoiceLine = {
  id: string;
  inventory_part_id: string | null;
  item_type: InvoiceItemType;
  description: string;
  quantity: string;
  unit_price: string;
  line_total: string;
  tax_rate: string | null;
};

export type TaxBreakdown = { tax_rate: string; taxable_amount: string; tax_amount: string };

export type Payment = {
  id: string;
  amount: string;
  method: PaymentMethod;
  reference: string | null;
  notes: string | null;
  received_at: string;
  refund: DepositRefund | null;
};

export type Invoice = {
  id: string;
  work_order_id: string;
  invoice_number: string;
  status: InvoiceStatus;
  currency: string;
  subtotal: string;
  discount_amount: string;
  tax_rate: string;
  tax_amount: string;
  tax_breakdown: TaxBreakdown[];
  total_amount: string;
  paid_amount: string;
  balance_due: string;
  notes: string | null;
  issued_at: string;
  due_date: string | null;
  created_at: string;
  line_items: InvoiceLine[];
  payments: Payment[];
};

export type FinanceSummary = {
  invoiced_total: string;
  collected_total: string;
  outstanding_total: string;
  total_invoices: number;
  paid_invoices: number;
  partially_paid_invoices: number;
  overdue_invoices: number;
};

export type DailyCollectionMethod = Exclude<PaymentMethod, "test_card">;

export type DailyCollectionTotals = {
  collected: string;
  refunded: string;
  net: string;
};

type CollectionWorkOrder = {
  work_order_id: string;
  vehicle_id: string;
  vehicle_code: string;
  invoice_id: string | null;
};

export type DailyCollectionMovement = CollectionWorkOrder & {
  id: string;
  kind: "deposit" | "payment" | "refund";
  method: DailyCollectionMethod;
  amount: string;
  occurred_at: string;
  invoice_number: string | null;
  estimate_number: string | null;
  reference: string | null;
};

export type DailyCashCountInput = {
  opening_cash: string;
  counted_cash: string;
  note: string | null;
};

export type DailyCashCount = DailyCashCountInput & {
  net_cash: string;
  expected_cash: string;
  difference: string;
  updated_at: string;
};

export type DailyCollections = {
  day: string;
  totals: DailyCollectionTotals;
  by_method: Record<DailyCollectionMethod, DailyCollectionTotals>;
  movements: DailyCollectionMovement[];
  open_balances: Array<CollectionWorkOrder & {
    document_number: string;
    due_date: string | null;
    amount: string;
  }>;
  outstanding_total: string;
  cash_count: DailyCashCount | null;
};

export type InvoiceCreatePayload = {
  line_items: Array<{
    item_type: InvoiceItemType;
    inventory_part_id: string | null;
    description: string;
    quantity: string;
    unit_price: string;
    tax_rate: string;
  }>;
  discount_amount: string;
  notes: string | null;
  due_date: string | null;
};

export type PaymentCreatePayload = {
  amount: string;
  method: PaymentMethod;
  reference: string | null;
  notes: string | null;
};

export type InventoryPart = {
  id: string;
  sku: string;
  name: string;
  brand: string | null;
  category: string | null;
  unit: string;
  stock_quantity: string;
  reserved_quantity: string;
  available_quantity: string;
  low_stock_threshold: string;
  purchase_price: string;
  sale_price: string;
  active: boolean;
  is_low_stock: boolean;
  created_at: string;
  updated_at: string;
};

export type StockReservation = {
  estimate_id: string;
  estimate_number: string;
  work_order_id: string;
  vehicle_code: string;
  vehicle_brand: string;
  vehicle_model: string;
  quantity: string;
};

export type ReservedWorkOrderPart = Pick<InventoryPart, "sku" | "name" | "unit"> & {
  part_id: string;
  quantity: string;
};

export type StockMovementType = "initial" | "stock_in" | "stock_out" | "invoice_sale" | "reservation_created" | "reservation_released";
export type StockMovementFilterType = StockMovementType | "invoice_refund";
export type StockMovementFilters = {
  partId: string;
  startDate: string;
  endDate: string;
  movementType: StockMovementFilterType | "";
  workOrderId: string;
};

export type StockMovement = {
  id: string;
  part_id: string;
  movement_type: StockMovementType;
  quantity_delta: string;
  balance_after: string;
  reference_type: string | null;
  reference_id: string | null;
  reference_number: string | null;
  work_order_id: string | null;
  notes: string | null;
  created_at: string;
};

export type StockMovementPage = {
  items: (StockMovement & { part_sku: string; part_name: string; part_unit: string })[];
  next_offset: number | null;
  totals: StockMovementTotals[];
};

export type StockMovementTotals = {
  unit: string;
  incoming: string;
  outgoing: string;
  reserved: string;
  returned: string;
};

export type InventorySummary = {
  total_parts: number;
  low_stock_parts: number;
  out_of_stock_parts: number;
  inventory_cost_value: string;
  inventory_sale_value: string;
};

export type CardPaymentStartResult = {
  challenge_id: string;
  redirect_url: string;
  expires_at: string;
};

export type CardChallengeStatus = "pending" | "succeeded" | "failed" | "expired";

export type CardChallenge = {
  challenge_id: string;
  invoice_id: string | null;
  invoice_number: string;
  amount: string;
  currency: string;
  card_last4: string;
  status: CardChallengeStatus;
  expires_at: string;
  attempts_remaining: number;
};

export type CardChallengeVerifyResult = {
  status: CardChallengeStatus;
  message: string;
  attempts_remaining: number;
  redirect_url: string | null;
};

export type EvaluationMode = "keyword" | "semantic" | "hybrid";

export type EvidenceResponse = {
  summary: string;
  confidence: "insufficient" | "low" | "medium" | "high";
  confidence_score: number;
  suggested_checks: string[];
  limitations: string[];
  evidence: CaseSearchResult[];
};

export type AppointmentStatus =
  | "scheduled"
  | "confirmed"
  | "checked_in"
  | "in_service"
  | "completed"
  | "cancelled"
  | "no_show";

export type Appointment = {
  id: string;
  vehicle_id: string;
  work_order_id: string | null;
  maintenance_reminder_id: string | null;
  scheduled_start: string;
  scheduled_end: string;
  service_type: string;
  customer_complaint: string;
  status: AppointmentStatus;
  technician_id: string | null;
  assigned_technician: string | null;
  notes: string | null;
  created_at: string;
  updated_at: string;
};

export type AppointmentSlot = Pick<Appointment, "scheduled_start" | "scheduled_end">;

export type AppointmentSchedule = AppointmentSlot & Pick<Appointment, "technician_id" | "assigned_technician">;

export type AppointmentScheduleChange = {
  id: string;
  changed_at: string;
  actor_name: string | null;
  previous: AppointmentSchedule;
  current: AppointmentSchedule;
};

export type TechnicianWorkloadState = "available" | "busy" | "overloaded";

export type Technician = {
  id: string;
  full_name: string;
  specialty: string | null;
  phone: string | null;
  notification_user_id?: string | null;
  weekly_capacity_hours: string;
  color: string;
  active: boolean;
  scheduled_hours_next_7_days: string;
  active_work_orders: number;
  utilization_percent: number | null;
  workload_state: TechnicianWorkloadState;
  created_at: string;
  updated_at: string;
};

export type TechnicianSummary = {
  total_technicians: number;
  active_technicians: number;
  available_technicians: number;
  overloaded_technicians: number;
  scheduled_hours_next_7_days: string;
  unassigned_active_appointments: number;
  unassigned_active_work_orders: number;
};

export type ReminderStatus = "pending" | "completed" | "dismissed";
export type ReminderDueState = "overdue" | "due_soon" | "upcoming" | "completed" | "dismissed";

export type MaintenanceReminder = {
  id: string;
  vehicle_id: string;
  title: string;
  due_date: string | null;
  due_mileage: number | null;
  current_mileage: number | null;
  status: ReminderStatus;
  due_state: ReminderDueState;
  overdue_reason: "date" | "mileage" | "both" | null;
  notes: string | null;
  completed_at: string | null;
  completed_mileage: number | null;
  appointment: Appointment | null;
  created_at: string;
  updated_at: string;
};

export type ScheduleSummary = {
  today_appointments: number;
  upcoming_appointments: number;
  active_appointments: number;
  overdue_reminders: number;
  due_soon_reminders: number;
};

export type InspectionStatus = "draft" | "in_progress" | "completed";
export type InspectionCondition = "not_checked" | "good" | "attention" | "critical";

export type InspectionItem = {
  id: string;
  category: string;
  item_key: string;
  label: string;
  condition: InspectionCondition;
  measurement: string | null;
  notes: string | null;
  resolved: boolean;
  position: number;
};

export type InspectionReport = {
  id: string;
  work_order_id: string;
  status: InspectionStatus;
  odometer: number | null;
  technician_name: string | null;
  notes: string | null;
  mechanic_approved: boolean;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
  items: InspectionItem[];
  health_score: number;
  checked_count: number;
  total_count: number;
  attention_count: number;
  critical_count: number;
  unresolved_critical_count: number;
};

export type EstimateStatus = "draft" | "sent" | "approved" | "rejected" | "expired" | "converted" | "cancelled";

export type EstimateDecisionNotification = {
  id: string;
  estimate_id: string;
  estimate_number: string;
  decision: "approved" | "rejected";
  created_at: string;
};
export type DepositMode = "percent" | "fixed" | "full";
export type CustomerPaymentStage = "deposit" | "balance";

export type DepositRefund = { amount: string; reason: string; reference: string; created_at: string };

export type EstimateExtraInput = {
  item_type: InvoiceItemType;
  inventory_part_id: string | null;
  description: string;
  reason: string;
  quantity: string;
  unit_price: string;
  tax_rate: string;
};

export type EstimateExtra = Omit<EstimateExtraInput, "inventory_part_id" | "tax_rate"> & {
  id: string;
  tax_rate: string | null;
  line_total: string;
  charged_amount: string;
  status: "pending" | "approved" | "rejected" | "withdrawn";
  created_at: string;
  decided_at: string | null;
};

type EstimatePaymentSummary = {
  deposit_required: string;
  deposit_paid: string;
  deposit_state: "not_required" | "awaiting_approval" | "awaiting_payment" | "expired" | "paid" | "refunded";
  deposit_due_at: string | null;
  balance_due: string;
  balance_payment_available: boolean;
  revised_total: string;
  tax_breakdown: TaxBreakdown[];
  revised_tax_breakdown: TaxBreakdown[];
  extras: EstimateExtra[];
  refund: DepositRefund | null;
};

export type EstimateLine = {
  id: string;
  inventory_part_id: string | null;
  item_type: InvoiceItemType;
  description: string;
  quantity: string;
  unit_price: string;
  line_total: string;
  tax_rate: string | null;
  position: number;
};

export type Estimate = EstimatePaymentSummary & {
  can_request_extra: boolean;
  can_refund_deposit: boolean;
  deposit_payment?: Payment | null;
  id: string;
  work_order_id: string;
  converted_invoice_id: string | null;
  invoice_summary: Pick<Invoice, "status" | "total_amount" | "paid_amount" | "balance_due"> | null;
  estimate_number: string;
  version: number;
  status: EstimateStatus;
  currency: string;
  subtotal: string;
  discount_amount: string;
  tax_rate: string;
  tax_amount: string;
  total_amount: string;
  notes: string | null;
  valid_until: string;
  approval_expires_at: string | null;
  responded_at: string | null;
  response_note: string | null;
  created_at: string;
  updated_at: string;
  line_items: EstimateLine[];
};

export type EstimateSendResponse = {
  estimate: Estimate;
  approval_url: string;
  expires_at: string;
};

export type CustomerProgress = {
  status: Exclude<WorkOrderStatus, "draft"> | "received" | "delivered";
  next_action: "approve_estimate" | "pay_deposit" | "request_deposit_extension" | "review_extra"
    | "await_workshop" | "await_invoice" | "pay_balance" | "collect_vehicle" | null;
  expected_delivery_on: string | null;
  expected_delivery_time?: string | null;
  note: string | null;
  updated_at: string | null;
  milestones: {
    event: "opened" | "approved" | "deposit_paid" | "repair_completed" | "delivered" | "refunded";
    at: string;
  }[];
};

export type WorkOrderCustomerPhone = { customer_phone: string | null };

export type WorkOrderCustomerPhoneUpdate = WorkOrderCustomerPhone & { previous_phone: string | null };

export type CustomerNotification = {
  id: string;
  actor_name: string;
  notified_at: string;
};

export type DeliveryDelayShare = Pick<CustomerProgress, "expected_delivery_on" | "expected_delivery_time" | "note"> & {
  tracking_url: string;
  whatsapp_recipient?: string | null;
};

export type PublicWorkOrderTracking = {
  workshop_name: string;
  service_progress: CustomerProgress;
  pickup?: { work_order_code: string; vehicle_description: string } | null;
  handover?: CustomerHandover | null;
  photos?: WorkOrderPhoto[];
};

export type PublicEstimate = EstimatePaymentSummary & {
  id: string;
  estimate_number: string;
  status: EstimateStatus;
  workshop_name: string;
  vehicle_code: string;
  vehicle_description: string;
  complaint: string;
  currency: string;
  subtotal: string;
  discount_amount: string;
  tax_rate: string;
  tax_amount: string;
  total_amount: string;
  notes: string | null;
  valid_until: string;
  approval_expires_at: string | null;
  responded_at: string | null;
  response_note: string | null;
  line_items: EstimateLine[];
  service_progress: CustomerProgress | null;
  handover?: CustomerHandover | null;
};

