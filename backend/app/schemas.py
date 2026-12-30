import uuid
from datetime import date, datetime, time, timezone
from decimal import Decimal
from typing import Annotated, Literal

import re

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, SecretStr, StringConstraints, field_validator, model_validator

from app.scheduling import DeliveryState, ReminderOverdueReason


def to_utc(value: datetime) -> datetime:
    return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


UtcTimestamp = Annotated[datetime, AfterValidator(to_utc)]


WorkOrderStatus = Literal[
    "draft",
    "inspection",
    "repairing",
    "waiting_parts",
    "completed",
    "cancelled",
]
RepairWaitReason = Literal["parts", "customer_approval", "other_job", "other"]
RepairTimerAction = Literal["start", "pause", "resume", "finish"]


class RepairTimerChange(BaseModel):
    action: RepairTimerAction
    revision: int = Field(ge=0)
    reason: RepairWaitReason | None = None

    @model_validator(mode="after")
    def validate_reason(self):
        if (self.action == "pause") != (self.reason is not None):
            raise ValueError("Duraklatırken bir bekleme nedeni seçin")
        return self


class RepairTimerRead(BaseModel):
    revision: int
    state: Literal["idle", "active", "waiting"]
    active_seconds: int
    waiting_seconds: int
    wait_reason: RepairWaitReason | None
    work_order_status: WorkOrderStatus
    can_change: bool


CostAmount = Annotated[Decimal, Field(ge=0, le=100_000_000, decimal_places=2)]


class WorkOrderPartCostUpdate(BaseModel):
    line_id: uuid.UUID
    unit_cost: CostAmount
    previous_unit_cost: CostAmount | None = None


class WorkOrderCostsUpdate(BaseModel):
    hourly_labor_cost: CostAmount | None = None
    previous_hourly_labor_cost: CostAmount | None = None
    part_costs: list[WorkOrderPartCostUpdate] = Field(default_factory=list, max_length=100)


class WorkOrderPartCostRead(BaseModel):
    line_id: uuid.UUID
    description: str
    quantity: Decimal
    unit_cost: Decimal | None


class WorkOrderProfitRead(BaseModel):
    invoice_state: Literal["missing", "cancelled", "issued"]
    currency: str
    provisional: bool
    invoice_net: Decimal | None
    part_cost: Decimal | None
    active_seconds: int | None
    hourly_labor_cost: Decimal | None
    labor_cost: Decimal | None
    gross_profit: Decimal | None
    parts: list[WorkOrderPartCostRead]


AppointmentStatus = Literal[
    "scheduled",
    "confirmed",
    "checked_in",
    "in_service",
    "completed",
    "cancelled",
    "no_show",
]
ReminderStatus = Literal["pending", "completed", "dismissed"]
ReminderDueState = Literal["overdue", "due_soon", "upcoming", "completed", "dismissed"]
InspectionStatus = Literal["draft", "in_progress", "completed"]
InspectionCondition = Literal["not_checked", "good", "attention", "critical"]
Language = Literal["tr", "en"]
AccountPassword = Annotated[SecretStr, Field(min_length=8, max_length=128)]


class RegistrationRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    workshop_name: str | None = Field(default=None, max_length=160)
    email: EmailStr
    password: AccountPassword
    phone_country_code: str = Field(pattern=r"^\+[0-9]{1,4}$")
    phone_number: str = Field(min_length=6, max_length=15, pattern=r"^[0-9]+$")
    preferred_language: Language = "tr"
    privacy_accepted: Literal[True]
    terms_accepted: Literal[True]
    marketing_consent: bool = False

    @field_validator("full_name")
    @classmethod
    def strip_full_name(cls, value: str) -> str:
        normalized = value.strip()
        if len(normalized) < 2:
            raise ValueError("Ad soyad en az iki karakter olmalıdır")
        return normalized

    @field_validator("workshop_name")
    @classmethod
    def strip_workshop_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None


class OTPRequest(BaseModel):
    email: EmailStr
    password: AccountPassword
    language: Language = "tr"


class OTPVerify(OTPRequest):
    code: str = Field(pattern=r"^\d{6}$")


class PasswordResetRequest(BaseModel):
    email: EmailStr
    language: Language = "tr"


class PasswordResetConfirm(PasswordResetRequest):
    code: str = Field(pattern=r"^[0-9]{6}$")
    password: AccountPassword


StaffRole = Literal["mechanic", "advisor"]
WorkshopRole = Literal["owner", "mechanic", "advisor"]


class AuthUser(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    role: WorkshopRole = "owner"
    workshop_id: uuid.UUID | None = None
    email: EmailStr
    full_name: str
    workshop_name: str | None
    phone_country_code: str
    phone_number: str
    preferred_language: Language
    marketing_consent: bool
    created_at: datetime
    privacy_accepted_at: datetime
    terms_accepted_at: datetime


class AuthResponse(BaseModel):
    user: AuthUser
    mailpit_url: str | None = None


class TeamInviteCreate(BaseModel):
    email: EmailStr
    role: StaffRole


class TeamInviteRead(BaseModel):
    id: uuid.UUID
    email: EmailStr
    role: StaffRole
    expires_at: datetime


class TeamInviteCreated(TeamInviteRead):
    url: str


class TeamInviteAccept(BaseModel):
    token: str = Field(min_length=40, max_length=200)


class TeamMemberRead(BaseModel):
    id: uuid.UUID
    full_name: str
    email: EmailStr
    role: StaffRole


class TeamRoleChange(BaseModel):
    role: StaffRole


class AuthMessage(BaseModel):
    message: str
    user: AuthUser | None = None
    retry_after: int | None = None
    mailpit_url: str | None = None
    local_code: str | None = None
    needs_password_setup: bool = False


class UserPreferencesUpdate(BaseModel):
    preferred_language: Language


class UserProfileUpdate(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    workshop_name: str | None = Field(default=None, max_length=160)
    phone_country_code: str = Field(pattern=r"^\+[0-9]{1,4}$")
    phone_number: str = Field(min_length=6, max_length=15, pattern=r"^[0-9]+$")
    marketing_consent: bool = False

    @field_validator("full_name")
    @classmethod
    def normalize_profile_name(cls, value: str) -> str:
        normalized = value.strip()
        if len(normalized) < 2:
            raise ValueError("Ad soyad en az iki karakter olmalıdır")
        return normalized

    @field_validator("workshop_name")
    @classmethod
    def normalize_profile_workshop(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None


class AuditEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    actor_name: str | None = None
    event_type: str
    entity_type: str | None
    entity_id: uuid.UUID | None
    event_data: dict
    created_at: datetime


class VehicleCreate(BaseModel):
    anonymous_code: str = Field(min_length=3, max_length=32)
    brand: str = Field(min_length=1, max_length=80)
    model: str = Field(min_length=1, max_length=80)
    model_year: int | None = Field(default=None, ge=1950, le=2100)
    engine: str | None = Field(default=None, max_length=120)
    fuel_type: str | None = Field(default=None, max_length=40)
    mileage: int | None = Field(default=None, ge=0, le=5_000_000)


class VehicleRead(VehicleCreate):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    archived_at: datetime | None
    has_history: bool = False


class VehicleArchiveUpdate(BaseModel):
    archived: bool


class VehicleUpdate(BaseModel):
    brand: str | None = Field(default=None, min_length=1, max_length=80)
    model: str | None = Field(default=None, min_length=1, max_length=80)
    model_year: int | None = Field(default=None, ge=1950, le=2100)
    engine: str | None = Field(default=None, max_length=120)
    fuel_type: str | None = Field(default=None, max_length=40)
    mileage: int | None = Field(default=None, ge=0, le=5_000_000)

    @field_validator("brand", "model", mode="before")
    @classmethod
    def require_vehicle_name(cls, value: str | None) -> str:
        if value is None or (isinstance(value, str) and not value.strip()):
            raise ValueError("Marka ve model boş bırakılamaz")
        return value.strip() if isinstance(value, str) else value


class DtcCodeCreate(BaseModel):
    code: str = Field(min_length=5, max_length=8)
    description: str | None = None

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not re.fullmatch(r"[PBCU][0-3][0-9A-F]{3}", normalized):
            raise ValueError("OBD-II kodu P0299 benzeri beş karakterli olmalıdır")
        return normalized


class DtcCodeRead(DtcCodeCreate):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID


def normalize_customer_phone(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    phone = re.sub(r"[ \t().-]", "", value.strip())
    if phone.startswith("00"):
        phone = "+" + phone[2:]
    elif re.fullmatch(r"0?[2-9][0-9]{9}", phone):
        phone = "+90" + phone[-10:]
    elif re.fullmatch(r"90[2-9][0-9]{9}", phone):
        phone = "+" + phone
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}", phone) or (
        phone.startswith("+90") and not re.fullmatch(r"\+90[2-9][0-9]{9}", phone)
    ):
        raise ValueError("Geçerli bir müşteri telefonu girin")
    return phone


CustomerPhone = Annotated[str | None, Field(max_length=40), AfterValidator(normalize_customer_phone)]
CustomerEmail = Annotated[EmailStr, AfterValidator(str.casefold)]


class WorkOrderCustomerPhone(BaseModel):
    customer_phone: CustomerPhone


class WorkOrderCustomerPhoneUpdate(WorkOrderCustomerPhone):
    model_config = ConfigDict(extra="forbid")

    previous_phone: CustomerPhone


class WorkOrderCustomerEmail(BaseModel):
    customer_email: CustomerEmail | None


class WorkOrderCustomerEmailUpdate(WorkOrderCustomerEmail):
    model_config = ConfigDict(extra="forbid")

    previous_email: CustomerEmail | None


class WorkOrderCreate(BaseModel):
    vehicle_id: uuid.UUID
    client_request_id: uuid.UUID | None = None
    planned_delivery_minutes: int | None = Field(default=None, ge=1, le=525_600)
    technician_id: uuid.UUID | None = None
    estimated_labor_hours: Decimal | None = Field(default=None, ge=0, le=10_000, decimal_places=2)
    actual_labor_hours: Decimal | None = Field(default=None, ge=0, le=10_000, decimal_places=2)
    customer_complaint: str = Field(min_length=3)
    customer_phone: CustomerPhone = None
    customer_email: CustomerEmail | None = None
    mileage: int | None = Field(default=None, ge=0, le=5_000_000)
    symptoms: str | None = None
    diagnosis: str | None = None
    actions: str | None = None
    result: str | None = None
    status: WorkOrderStatus = "draft"
    approved_by_mechanic: bool = False
    voice_transcript: str | None = None
    dtc_codes: list[DtcCodeCreate] = Field(default_factory=list)


class DeliverySuggestionRequest(BaseModel):
    vehicle_id: uuid.UUID
    customer_complaint: str = Field(default="", max_length=4000)
    symptoms: str = Field(default="", max_length=4000)
    dtc_codes: list[DtcCodeCreate] = Field(default_factory=list, max_length=50)


class DeliverySuggestion(BaseModel):
    sample_count: int
    median_minutes: int | None = None


class WorkOrderUpdate(BaseModel):
    technician_id: uuid.UUID | None = None
    estimated_labor_hours: Decimal | None = Field(default=None, ge=0, le=10_000, decimal_places=2)
    actual_labor_hours: Decimal | None = Field(default=None, ge=0, le=10_000, decimal_places=2)
    customer_complaint: str | None = Field(default=None, min_length=3)
    mileage: int | None = Field(default=None, ge=0, le=5_000_000)
    review_version: datetime | None = None
    symptoms: str | None = None
    diagnosis: str | None = None
    actions: str | None = None
    result: str | None = None
    status: WorkOrderStatus | None = None
    approved_by_mechanic: bool | None = None
    voice_transcript: str | None = None
    dtc_codes: list[DtcCodeCreate] | None = None


class WorkOrderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    vehicle_id: uuid.UUID
    technician_id: uuid.UUID | None
    estimated_labor_hours: Decimal | None
    actual_labor_hours: Decimal | None
    customer_complaint: str
    mileage: int | None
    symptoms: str | None
    diagnosis: str | None
    actions: str | None
    result: str | None
    status: WorkOrderStatus
    approved_by_mechanic: bool
    voice_transcript: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None
    delivered_at: UtcTimestamp | None
    delivered_by_name: str | None = None
    expected_delivery_on: date | None
    expected_delivery_time: time | None = None
    initial_delivery_on: date | None = None
    initial_delivery_time: time | None = None
    delivery_plan_revision: int = 0
    delivery_delay_reason: str | None = None
    repair_delay_reason: str | None = None
    customer_update_note: str | None
    customer_show_delivery_date: bool = True
    customer_show_delivery_time: bool = False
    customer_show_note: bool = True
    customer_updated_at: UtcTimestamp | None
    dtc_codes: list[DtcCodeRead]


class CustomerProgressUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_delivery_on: date | None
    expected_delivery_time: time | None = None
    customer_update_note: str | None = Field(max_length=600)
    delivery_delay_reason: str | None = Field(default=None, max_length=600)
    customer_show_delivery_date: bool = True
    customer_show_delivery_time: bool = False
    customer_show_note: bool = True
    version: UtcTimestamp | None

    @model_validator(mode="after")
    def validate_delivery_time(self) -> "CustomerProgressUpdate":
        if self.expected_delivery_time is not None:
            if self.expected_delivery_on is None:
                raise ValueError("Teslim saati için teslim tarihi seçin")
            if self.expected_delivery_time.tzinfo is not None or self.expected_delivery_time.second or self.expected_delivery_time.microsecond:
                raise ValueError("Teslim saatini saat ve dakika olarak girin")
        if self.delivery_delay_reason and self.delivery_delay_reason.strip() and self.expected_delivery_time is None:
            raise ValueError("Gecikme kaydı için yeni teslim tarihi ve saati girin")
        return self


class RepairDelayUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(max_length=600)
    previous_reason: str | None = Field(max_length=600)
    completed_at: UtcTimestamp


WorkshopAction = Literal[
    "send_estimate", "renew_estimate", "await_approval", "await_deposit", "renew_deposit",
    "await_extra_approval", "waiting_parts", "parts_received", "create_invoice", "await_balance", "ready_for_pickup",
    "in_workshop", "delivered",
]


class AffectedPartOrder(BaseModel):
    id: uuid.UUID
    part_name: str
    sku: str
    previous_expected_on: date | None
    expected_on: date


class PendingPartOrder(AffectedPartOrder):
    quantity: Decimal
    unit: str


class PartReadyNotificationRead(BaseModel):
    receipt_id: uuid.UUID
    work_order_id: uuid.UUID
    vehicle_code: str
    vehicle_description: str
    created_at: UtcTimestamp
    reminded_at: UtcTimestamp | None = None


class PartNotificationReminderCreate(BaseModel):
    request_id: uuid.UUID
    overdue_only: bool = False


class PartNotificationReminderRead(BaseModel):
    id: uuid.UUID
    actor_name: str | None
    reminded_at: UtcTimestamp


class WorkshopPartReminder(PartNotificationReminderRead):
    can_remind_at: UtcTimestamp


class PartReminderBatchTarget(BaseModel):
    work_order_id: uuid.UUID
    receipt_id: uuid.UUID


class PartReminderBatchCreate(BaseModel):
    request_id: uuid.UUID
    targets: list[PartReminderBatchTarget] | None = Field(default=None, min_length=1)
    retry_of: uuid.UUID | None = None

    @model_validator(mode="after")
    def validate_targets(self):
        if (self.targets is None) == (self.retry_of is None):
            raise ValueError("İş emirlerini veya tekrar denenecek toplu gönderimi seçin")
        if self.targets and len({target.work_order_id for target in self.targets}) != len(self.targets):
            raise ValueError("Her iş emri yalnızca bir kez seçilebilir")
        return self


PartReminderResultStatus = Literal["sent", "skipped", "failed"]
PartReminderReadState = Literal["read", "unread", "unavailable", "reader_unknown", "other_reader", "not_sent"]
PartReminderReadFilter = Literal["read", "unread", "read_late"]
PartReminderDurationFilter = Literal["shortest", "longest"]
PartReminderReadUnit = Literal["seconds", "minutes", "hours"]
PartReminderReadSort = Literal["read_asc", "read_desc"]


class PartReminderSavedCriteria(BaseModel):
    start_date: date | None = None
    end_date: date | None = None
    sender_id: uuid.UUID | None = None
    technician_id: uuid.UUID | None = None
    outcome: PartReminderResultStatus | None = None
    read_state: PartReminderReadFilter | None = None
    read_duration: PartReminderDurationFilter | None = None
    min_read_seconds: int | None = Field(default=None, ge=0, le=315537897599)
    max_read_seconds: int | None = Field(default=None, ge=0, le=315537897599)
    min_read_unit: PartReminderReadUnit | None = None
    max_read_unit: PartReminderReadUnit | None = None
    sort: PartReminderReadSort | None = None
    search: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] | None = None


class PartReminderSavedFilterCreate(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    filters: PartReminderSavedCriteria


class PartReminderFilterSourceReference(BaseModel):
    id: uuid.UUID
    revision: int = Field(ge=1)


class PartReminderSavedFilterSave(PartReminderSavedFilterCreate):
    source: PartReminderFilterSourceReference | None = None


class PartReminderFilterSourceRead(BaseModel):
    name: str
    status: Literal["current", "updated", "unavailable"]


class PartReminderFilterSnapshot(PartReminderSavedFilterCreate):
    model_config = ConfigDict(from_attributes=True)

    revision: int


class PartReminderFilterComparison(BaseModel):
    personal: PartReminderFilterSnapshot
    source: PartReminderFilterSnapshot


PartReminderFilterField = Literal[
    "start_date", "end_date", "sender_id", "technician_id", "outcome", "read_state",
    "read_duration", "min_read_seconds", "max_read_seconds", "sort", "search",
]


class PartReminderFilterRefresh(BaseModel):
    copy_revision: int = Field(ge=1)
    source_revision: int = Field(ge=1)
    fields: set[PartReminderFilterField] | None = None


class PartReminderSavedFilterRead(PartReminderSavedFilterCreate):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    is_default: bool
    is_shared: bool
    is_owned: bool = True
    shared_by: str | None = None
    revision: int
    source: PartReminderFilterSourceRead | None = None


class PartReminderSavedFilterDefault(BaseModel):
    is_default: bool


class PartReminderSavedFilterSharing(BaseModel):
    is_shared: bool


class PartReminderBatchResult(PartReminderBatchTarget):
    vehicle_code: str | None = None
    vehicle_description: str | None = None
    technician_id: uuid.UUID | None = None
    technician_name: str | None = None
    status: PartReminderResultStatus
    reason: str | None = None


class PartReminderBatchResultRead(PartReminderBatchResult):
    read_state: PartReminderReadState
    read_at: UtcTimestamp | None = None
    read_by_name: str | None = None
    read_delay_seconds: int | None = None


class PartReminderBatchRead(BaseModel):
    id: uuid.UUID
    actor_name: str
    created_at: UtcTimestamp
    retry_of: uuid.UUID | None
    can_retry: bool
    results: list[PartReminderBatchResultRead]


class PartReminderSender(BaseModel):
    id: uuid.UUID
    name: str


class PartReminderSummary(BaseModel):
    sent: int = 0
    skipped: int = 0
    failed: int = 0
    read: int = 0
    unread: int = 0
    read_late: int = 0
    average_read_delay_seconds: int | None = None
    shortest_read_delay_seconds: int | None = None
    longest_read_delay_seconds: int | None = None


class PartReminderDurationRange(BaseModel):
    shortest: int | None
    longest: int | None


class PartReminderBatchHistory(BaseModel):
    batches: list[PartReminderBatchRead]
    next_before: uuid.UUID | None = None
    next_before_work_order: uuid.UUID | None = None
    senders: list[PartReminderSender]
    technicians: list[PartReminderSender] = Field(default_factory=list)
    summary: PartReminderSummary | None = None
    duration_filter_options: PartReminderDurationRange | None = None


class PartNotificationStatus(BaseModel):
    receipt_id: uuid.UUID
    created_at: UtcTimestamp
    state: Literal["read", "unread", "unassigned", "closed", "superseded"]
    read_at: UtcTimestamp | None
    read_by_name: str | None
    reminders: list[PartNotificationReminderRead] = Field(default_factory=list)


class PartDeliveryImpact(BaseModel):
    affected_parts: list[AffectedPartOrder]
    latest_arrival: date | None


class WorkshopQueueItem(BaseModel):
    work_order_id: uuid.UUID
    vehicle_code: str
    vehicle_description: str
    technician_id: uuid.UUID | None
    technician_name: str | None
    status: WorkOrderStatus
    action: WorkshopAction
    expected_delivery_on: date | None
    expected_delivery_time: time | None
    initial_delivery_on: date | None = None
    initial_delivery_time: time | None = None
    completed_at: UtcTimestamp | None = None
    repair_vs_initial_seconds: int | None = None
    repair_vs_current_seconds: int | None = None
    handover_vs_current_seconds: int | None = None
    delivery_delay_reason: str | None = None
    repair_delay_reason: str | None = None
    repair_timer: RepairTimerRead | None = None
    delivery_state: DeliveryState
    customer_notification_state: Literal["pending", "notified", "renotify"] | None = None
    customer_notified_at: UtcTimestamp | None = None
    invoice_id: uuid.UUID | None
    has_estimate: bool
    balance_due: Decimal | None
    ordered_parts_count: int = 0
    parts_expected_on: date | None = None
    pending_parts: list[PendingPartOrder] = Field(default_factory=list)
    affected_parts: list[AffectedPartOrder] = Field(default_factory=list)
    parts_delivery_conflict: bool = False
    part_notification: PartNotificationStatus | None = None
    last_part_reminder: WorkshopPartReminder | None = None
    delivered_at: UtcTimestamp | None = None
    delivered_by_name: str | None = None


class WorkshopQueueRead(BaseModel):
    workshop_date: date
    orders: list[WorkshopQueueItem]
    delivered_orders: list[WorkshopQueueItem]


class WorkOrderReviewFields(BaseModel):
    mileage: int | None = None
    dtc_codes: list[str] = Field(default_factory=list)
    symptoms: str | None = None
    diagnosis: str | None = None
    actions: str | None = None
    result: str | None = None


class WorkOrderReviewRevision(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    verified_fields: WorkOrderReviewFields


class WorkOrderReviewRead(BaseModel):
    draft: WorkOrderReviewFields | None
    revisions: list[WorkOrderReviewRevision]


RepeatFaultDecision = Literal["confirmed", "separate"]


class RepeatFaultCandidate(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    completed_at: UtcTimestamp
    mileage: int | None
    customer_complaint: str
    diagnosis: str | None
    actions: str | None
    result: str | None
    matched_codes: list[str]


class RepeatFaultReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    previous_order_id: uuid.UUID
    decision: RepeatFaultDecision
    version: UtcTimestamp | None
    repeat_reason: str | None = Field(default=None, max_length=2000)


class RepeatFaultReviewRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    previous_order_id: uuid.UUID
    decision: RepeatFaultDecision
    matched_codes: list[str]
    repeat_reason: str | None
    reviewed_at: UtcTimestamp


class RepeatFaultRead(BaseModel):
    candidates: list[RepeatFaultCandidate]
    review: RepeatFaultReviewRead | None


WarrantyStatus = Literal["covered", "partial", "not_covered", "under_review"]
WarrantyStatusFilter = Literal[WarrantyStatus, "unrecorded"]
WarrantyText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]


class RepairWarrantyTerms(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    part_valid_until: date | None = None
    part_terms: WarrantyText | None = None
    labor_valid_until: date | None = None
    labor_terms: WarrantyText | None = None
    revision: int = Field(default=0, ge=0)


class ReturnWarrantyInput(BaseModel):
    previous_order_id: uuid.UUID
    repeat_review_version: UtcTimestamp
    terms_revision: int = Field(ge=0)
    revision: int = Field(ge=0)
    status: WarrantyStatus
    reason: Annotated[WarrantyText, StringConstraints(min_length=3)]


class ReturnWarrantyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    status: WarrantyStatus
    reason: str
    decided_by_name: str
    decided_at: UtcTimestamp
    terms_revision: int
    revision: int


class RepeatRepairQualityRow(BaseModel):
    work_order_id: uuid.UUID
    vehicle_code: str
    vehicle_description: str
    returned_at: UtcTimestamp
    current_complaint: str
    previous_order_id: uuid.UUID
    previous_complaint: str
    previous_diagnosis: str | None
    previous_actions: str | None
    previous_result: str | None
    previous_completed_at: UtcTimestamp | None
    previous_delivered_at: UtcTimestamp | None
    days_to_return: int | None
    return_clock: Literal["delivery", "repair_completion"] | None
    repeat_reason: str | None
    reviewer_name: str | None = None
    reason_recorded_at: UtcTimestamp | None = None
    warranty_terms: RepairWarrantyTerms | None = None
    warranty_decision: ReturnWarrantyRead | None = None
    repeat_review_version: UtcTimestamp | None = None


RepeatRepairReasonStatus = Literal["recorded", "missing"]


class RepeatRepairQualitySummary(BaseModel):
    vehicle_count: int
    average_days_to_return: float | None
    measured_returns: int
    reason_recorded_count: int
    reason_missing_count: int
    warranty_counts: dict[WarrantyStatusFilter, int]


class RepeatRepairQualityReviewer(BaseModel):
    id: uuid.UUID
    name: str


class RepeatRepairQualityPage(BaseModel):
    rows: list[RepeatRepairQualityRow]
    has_more: bool
    summary: RepeatRepairQualitySummary


class WorkOrderPhotoRead(BaseModel):
    id: uuid.UUID
    stage: Literal["before", "after"]
    caption: str | None
    inspection_item_id: uuid.UUID | None
    inspection_item_label: str | None
    created_at: datetime


class InternalWorkOrderPhotoRead(WorkOrderPhotoRead):
    shared_with_customer: bool


HandoverState = Literal[
    "await_repair", "await_invoice", "await_extra_approval", "await_balance", "ready_for_pickup", "delivered",
]


class HandoverMaintenance(BaseModel):
    title: str = Field(min_length=2, max_length=160)
    due_date: date | None = None
    due_mileage: int | None = Field(default=None, ge=0, le=5_000_000)

    @field_validator("title", mode="before")
    @classmethod
    def trim_title(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class HandoverDetails(BaseModel):
    service_summary: str | None = Field(default=None, max_length=2000)
    maintenance: HandoverMaintenance | None = None

    @field_validator("service_summary")
    @classmethod
    def trim_summary(cls, value: str | None) -> str | None:
        return (value or "").strip() or None


class CustomerHandover(HandoverDetails):
    work_order_code: str
    vehicle_description: str
    delivered_at: UtcTimestamp


class WorkOrderHandoverRead(BaseModel):
    work_order_id: uuid.UUID
    vehicle_code: str
    vehicle_description: str
    state: HandoverState
    invoice_id: uuid.UUID | None
    has_estimate: bool
    balance_due: Decimal | None
    currency: str | None
    actions: str | None
    delivered_at: UtcTimestamp | None
    delivered_by_name: str | None
    photos: list[InternalWorkOrderPhotoRead]
    inspection: "InspectionReportRead | None"
    customer_handover: CustomerHandover | None


class PhotoVisibilityUpdate(BaseModel):
    shared_with_customer: bool


TechnicianWorkloadState = Literal["available", "busy", "overloaded"]


class TechnicianCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    specialty: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=24, pattern=r"^[0-9+() -]*$")
    weekly_capacity_hours: Decimal = Field(default=Decimal("40"), gt=0, le=168, decimal_places=2)
    color: str = Field(default="#3468D4", pattern=r"^#[0-9A-Fa-f]{6}$")


class TechnicianUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    specialty: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=24, pattern=r"^[0-9+() -]*$")
    weekly_capacity_hours: Decimal | None = Field(default=None, gt=0, le=168, decimal_places=2)
    color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    active: bool | None = None
    notification_user_id: uuid.UUID | None = None


class TechnicianRead(BaseModel):
    id: uuid.UUID
    full_name: str
    specialty: str | None
    phone: str | None
    notification_user_id: uuid.UUID | None
    weekly_capacity_hours: Decimal
    color: str
    active: bool
    scheduled_hours_next_7_days: Decimal
    active_work_orders: int
    utilization_percent: float | None
    workload_state: TechnicianWorkloadState
    created_at: datetime
    updated_at: datetime


class TechnicianSummary(BaseModel):
    total_technicians: int
    active_technicians: int
    available_technicians: int
    overloaded_technicians: int
    scheduled_hours_next_7_days: Decimal
    unassigned_active_appointments: int
    unassigned_active_work_orders: int


class AppointmentCreate(BaseModel):
    vehicle_id: uuid.UUID
    work_order_id: uuid.UUID | None = None
    maintenance_reminder_id: uuid.UUID | None = None
    scheduled_start: datetime
    scheduled_end: datetime
    service_type: str = Field(min_length=2, max_length=120)
    customer_complaint: str = Field(min_length=3, max_length=2_000)
    status: AppointmentStatus = "scheduled"
    technician_id: uuid.UUID | None = None
    assigned_technician: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=2_000)

    @model_validator(mode="after")
    def validate_interval(self) -> "AppointmentCreate":
        both_aware = self.scheduled_start.tzinfo is not None and self.scheduled_end.tzinfo is not None
        both_naive = self.scheduled_start.tzinfo is None and self.scheduled_end.tzinfo is None
        if (both_aware or both_naive) and self.scheduled_end <= self.scheduled_start:
            raise ValueError("Randevu bitiş saati başlangıç saatinden sonra olmalıdır")
        return self


class AppointmentUpdate(BaseModel):
    expected_updated_at: UtcTimestamp | None = None
    vehicle_id: uuid.UUID | None = None
    scheduled_start: datetime | None = None
    scheduled_end: datetime | None = None
    service_type: str | None = Field(default=None, min_length=2, max_length=120)
    customer_complaint: str | None = Field(default=None, min_length=3, max_length=2_000)
    status: AppointmentStatus | None = None
    technician_id: uuid.UUID | None = None
    assigned_technician: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=2_000)


class AppointmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    vehicle_id: uuid.UUID
    work_order_id: uuid.UUID | None
    maintenance_reminder_id: uuid.UUID | None
    scheduled_start: UtcTimestamp
    scheduled_end: UtcTimestamp
    service_type: str
    customer_complaint: str
    status: AppointmentStatus
    technician_id: uuid.UUID | None
    assigned_technician: str | None
    notes: str | None
    created_at: UtcTimestamp
    updated_at: UtcTimestamp


class AppointmentSlot(BaseModel):
    scheduled_start: UtcTimestamp
    scheduled_end: UtcTimestamp


class AppointmentSchedule(AppointmentSlot):
    technician_id: uuid.UUID | None
    assigned_technician: str | None


class AppointmentScheduleChange(BaseModel):
    id: uuid.UUID
    changed_at: UtcTimestamp
    actor_name: str | None
    previous: AppointmentSchedule
    current: AppointmentSchedule


class MaintenanceReminderCreate(BaseModel):
    vehicle_id: uuid.UUID
    title: str = Field(min_length=2, max_length=160)
    due_date: date | None = None
    due_mileage: int | None = Field(default=None, ge=0, le=5_000_000)
    notes: str | None = Field(default=None, max_length=2_000)

    @model_validator(mode="after")
    def validate_due_target(self) -> "MaintenanceReminderCreate":
        if self.due_date is None and self.due_mileage is None:
            raise ValueError("Bakım hatırlatması için tarih veya kilometre girilmelidir")
        return self


class NextMaintenance(BaseModel):
    due_date: date | None = None
    due_mileage: int | None = Field(default=None, ge=0, le=5_000_000)

    @model_validator(mode="after")
    def validate_target(self) -> "NextMaintenance":
        if self.due_date is None and self.due_mileage is None:
            raise ValueError("Sonraki bakım için tarih veya kilometre girin")
        return self


class MaintenanceReminderUpdate(BaseModel):
    vehicle_id: uuid.UUID | None = None
    title: str | None = Field(default=None, min_length=2, max_length=160)
    due_date: date | None = None
    due_mileage: int | None = Field(default=None, ge=0, le=5_000_000)
    status: ReminderStatus | None = None
    notes: str | None = Field(default=None, max_length=2_000)
    completed_mileage: int | None = Field(default=None, ge=0, le=5_000_000)
    next_service: NextMaintenance | None = None


class MaintenanceReminderRead(BaseModel):
    id: uuid.UUID
    vehicle_id: uuid.UUID
    title: str
    due_date: date | None
    due_mileage: int | None
    current_mileage: int | None
    status: ReminderStatus
    due_state: ReminderDueState
    overdue_reason: ReminderOverdueReason | None
    notes: str | None
    completed_at: datetime | None
    completed_mileage: int | None
    appointment: AppointmentRead | None = None
    created_at: datetime
    updated_at: datetime


class ScheduleSummary(BaseModel):
    today_appointments: int
    upcoming_appointments: int
    active_appointments: int
    overdue_reminders: int
    due_soon_reminders: int


class InspectionTemplateItemRead(BaseModel):
    category: str
    item_key: str
    label: str
    position: int


class InspectionItemUpdate(BaseModel):
    item_key: str = Field(min_length=2, max_length=80)
    condition: InspectionCondition
    measurement: str | None = Field(default=None, max_length=80)
    notes: str | None = Field(default=None, max_length=1_000)
    resolved: bool = False


class InspectionReportUpdate(BaseModel):
    status: InspectionStatus | None = None
    odometer: int | None = Field(default=None, ge=0, le=5_000_000)
    technician_name: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=2_000)
    mechanic_approved: bool | None = None
    items: list[InspectionItemUpdate] | None = None

    @field_validator("items")
    @classmethod
    def unique_item_keys(
        cls, value: list[InspectionItemUpdate] | None
    ) -> list[InspectionItemUpdate] | None:
        if value is not None and len({item.item_key for item in value}) != len(value):
            raise ValueError("Aynı kontrol maddesi birden fazla kez gönderilemez")
        return value


class InspectionItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    category: str
    item_key: str
    label: str
    condition: InspectionCondition
    measurement: str | None
    notes: str | None
    resolved: bool
    position: int


class InspectionReportRead(BaseModel):
    id: uuid.UUID
    work_order_id: uuid.UUID
    status: InspectionStatus
    odometer: int | None
    technician_name: str | None
    notes: str | None
    mechanic_approved: bool
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    items: list[InspectionItemRead]
    health_score: int
    checked_count: int
    total_count: int
    attention_count: int
    critical_count: int
    unresolved_critical_count: int


class ExtractionRequest(BaseModel):
    text: str = Field(min_length=5)


class ExtractionPreview(BaseModel):
    provider: str
    raw_text: str
    dtc_codes: list[str]
    dtc_details: list[DtcCodeCreate] = Field(default_factory=list)
    mileage: int | None
    probable_fields: dict[str, str | int | list[str] | None]
    warnings: list[str]


class CaseSearchRequest(BaseModel):
    query: str = Field(min_length=2)
    dtc_code: str | None = None
    limit: int = Field(default=5, ge=1, le=20)
    search_mode: Literal["hybrid", "keyword", "semantic"] = "hybrid"
    approved_only: bool = False


class CaseSearchResult(BaseModel):
    work_order: WorkOrderRead
    vehicle: VehicleRead
    match_reason: str
    similarity_score: float | None = Field(default=None, ge=0, le=1)
    search_method: Literal["keyword", "semantic", "hybrid", "dtc"] = "keyword"


EvaluationMode = Literal["keyword", "semantic", "hybrid"]


class EvidenceRequest(BaseModel):
    query: str = Field(min_length=3, max_length=2000)
    dtc_code: str | None = Field(default=None, max_length=8)
    search_mode: EvaluationMode = "hybrid"


class EvidenceResponse(BaseModel):
    summary: str
    confidence: Literal["insufficient", "low", "medium", "high"]
    confidence_score: float = Field(ge=0, le=1)
    suggested_checks: list[str]
    limitations: list[str]
    evidence: list[CaseSearchResult]


class SpeechEvaluationCreate(BaseModel):
    sample_label: str = Field(min_length=1, max_length=100)
    environment: Literal["quiet", "noisy"]
    provider: str = Field(min_length=1, max_length=120)
    reference: str = Field(min_length=1, max_length=3000)
    transcript: str = Field(min_length=1, max_length=3000)
    work_order_id: uuid.UUID | None = None


class SpeechMetrics(BaseModel):
    word_errors: int
    reference_words: int
    character_errors: int
    reference_characters: int
    matched_codes: list[str]
    missing_codes: list[str]
    extra_codes: list[str]
    reference_mileage: int | None = None
    extracted_mileage: int | None = None
    matched_symptoms: list[str] = Field(default_factory=list)
    missing_symptoms: list[str] = Field(default_factory=list)
    extra_symptoms: list[str] = Field(default_factory=list)


class SpeechEvaluationRead(SpeechEvaluationCreate):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    metrics: SpeechMetrics
    corrected_fields: list[str] | None


EvaluationQueryKind = Literal["general", "colloquial", "typo"]


class EvaluationQueryCreate(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    query_text: str = Field(min_length=3, max_length=2000)
    query_kind: EvaluationQueryKind = "general"
    dtc_code: str | None = Field(default=None, max_length=8)
    expected_work_order_id: uuid.UUID
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("name", "query_text")
    @classmethod
    def normalize_evaluation_text(cls, value: str) -> str:
        return value.strip()

    @field_validator("dtc_code")
    @classmethod
    def normalize_evaluation_dtc(cls, value: str | None) -> str | None:
        if not value:
            return None
        normalized = value.strip().upper()
        if not re.fullmatch(r"[PBCU][0-3][0-9A-F]{3}", normalized):
            raise ValueError("OBD-II kodu P0299 benzeri beş karakterli olmalıdır")
        return normalized


class EvaluationQueryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    query_text: str
    query_kind: EvaluationQueryKind
    dtc_code: str | None
    expected_work_order_id: uuid.UUID
    notes: str | None
    created_at: datetime


class EvaluationRunRequest(BaseModel):
    modes: list[EvaluationMode] = Field(min_length=1, max_length=3)
    top_k: int = Field(default=5, ge=1, le=10)

    @field_validator("modes")
    @classmethod
    def unique_modes(cls, value: list[EvaluationMode]) -> list[EvaluationMode]:
        return list(dict.fromkeys(value))


class EvaluationModeMetrics(BaseModel):
    mode: EvaluationMode
    hit_rate: float = Field(ge=0, le=1)
    mrr: float = Field(ge=0, le=1)
    avg_latency_ms: float = Field(ge=0)
    hits: int = Field(ge=0)
    query_count: int = Field(ge=0)


class EvaluationDetail(BaseModel):
    query_id: uuid.UUID
    query_name: str
    query_text: str | None = None
    query_kind: EvaluationQueryKind | None = None
    dtc_code: str | None = None
    expected_work_order_id: uuid.UUID
    mode: EvaluationMode
    rank: int | None
    reciprocal_rank: float = Field(ge=0, le=1)
    latency_ms: float = Field(ge=0)
    result_work_order_ids: list[uuid.UUID]


class EvaluationRunRead(BaseModel):
    id: uuid.UUID
    modes: list[EvaluationMode]
    top_k: int
    query_count: int
    metrics: list[EvaluationModeMetrics]
    details: list[EvaluationDetail]
    best_mode: EvaluationMode | None
    created_at: datetime


class EvaluationSummary(BaseModel):
    query_count: int
    run_count: int
    best_mode: EvaluationMode | None
    best_hit_rate: float = Field(ge=0, le=1)
    latest_run_at: datetime | None


class TranscriptionAudioRange(BaseModel):
    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(gt=0)


class TranscriptionObdCandidate(BaseModel):
    start: int = Field(ge=0)
    fragment: str
    suffix: str = Field(pattern=r"^[0-3][0-9A-F]{3}$")
    audio_range: TranscriptionAudioRange | None = None
    confirmation_token: str


class SpeechObdCorrectionCreate(BaseModel):
    recording_id: uuid.UUID
    candidate_start: int = Field(ge=0)
    original_fragment: str = Field(min_length=1)
    original_suffix: str = Field(pattern=r"^[0-3][0-9A-F]{3}$")
    confirmed_code: str = Field(pattern=r"^[PBCU][0-3][0-9A-F]{3}$")
    confirmation_token: str = Field(pattern=r"^[0-9a-f]{64}$")


class SpeechObdCorrectionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    recording_id: uuid.UUID
    candidate_start: int
    original_fragment: str
    original_suffix: str
    confirmed_code: str
    created_at: UtcTimestamp


class TranscriptionResponse(BaseModel):
    recording_id: uuid.UUID
    transcript: str
    language: str
    language_probability: float = Field(ge=0, le=1)
    duration_seconds: float = Field(ge=0)
    provider: str
    audio_retained: bool
    obd_candidates: list[TranscriptionObdCandidate] = Field(default_factory=list)


class AIRuntimeStatus(BaseModel):
    embedding_model: str
    embedding_loaded: bool
    embedding_error: str | None
    whisper_model: str
    whisper_loaded: bool
    whisper_error: str | None


class DashboardSummary(BaseModel):
    total_vehicles: int
    total_work_orders: int
    open_work_orders: int
    completed_work_orders: int
    approved_cases: int
    status_counts: dict[str, int]
    recent_work_orders: list[WorkOrderRead]


class AnalyticsMetric(BaseModel):
    current: float | None
    previous: float | None
    change_percent: float | None
    numerator: int | None = None
    denominator: int | None = None


class AnalyticsSeriesPoint(BaseModel):
    day: date
    invoiced: Decimal
    collected: Decimal
    completed_orders: int


class AnalyticsCategory(BaseModel):
    key: str
    count: int


class AnalyticsOverview(BaseModel):
    period_days: int
    period_start: datetime
    period_end: datetime
    previous_start: datetime
    previous_end: datetime
    timezone: str
    generated_at: datetime
    invoiced: AnalyticsMetric
    collected: AnalyticsMetric
    completed_orders: AnalyticsMetric
    average_turnaround_hours: AnalyticsMetric
    estimate_approval_rate: AnalyticsMetric
    appointment_no_show_rate: AnalyticsMetric
    active_work_orders: int
    low_stock_parts: int
    overdue_reminders: int
    inspection_average_health: float | None
    unresolved_critical_findings: int
    series: list[AnalyticsSeriesPoint]
    work_order_statuses: list[AnalyticsCategory]
    estimate_funnel: list[AnalyticsCategory]
    top_services: list[AnalyticsCategory]


InvoiceItemType = Literal["part", "labor", "other"]
InvoiceStatus = Literal["issued", "partially_paid", "paid", "cancelled"]
PaymentMethod = Literal["cash", "card_pos", "test_card", "bank_transfer", "other"]
ManualDepositMethod = Literal["cash", "card_pos", "bank_transfer"]
EstimateStatus = Literal["draft", "sent", "approved", "rejected", "expired", "converted", "cancelled"]


class EstimateDecisionNotification(BaseModel):
    id: uuid.UUID
    estimate_id: uuid.UUID
    estimate_number: str
    decision: Literal["approved", "rejected"]
    created_at: UtcTimestamp




class InvoiceLineCreate(BaseModel):
    item_type: InvoiceItemType
    inventory_part_id: uuid.UUID | None = None
    description: str = Field(min_length=2, max_length=240)
    quantity: Decimal = Field(gt=0, le=100_000, decimal_places=2)
    unit_price: Decimal = Field(ge=0, le=100_000_000, decimal_places=2)
    tax_rate: Decimal | None = Field(default=None, ge=0, le=100, decimal_places=2)


class TaxBreakdown(BaseModel):
    tax_rate: Decimal
    taxable_amount: Decimal
    tax_amount: Decimal


DepositMode = Literal["percent", "fixed", "full"]
DepositState = Literal["not_required", "awaiting_approval", "awaiting_payment", "expired", "paid", "refunded"]


class EstimateCreate(BaseModel):
    line_items: list[InvoiceLineCreate] = Field(min_length=1, max_length=100)
    discount_amount: Decimal = Field(default=Decimal("0"), ge=0, le=100_000_000, decimal_places=2)
    tax_rate: Decimal = Field(default=Decimal("20"), ge=0, le=100, decimal_places=2)
    notes: str | None = Field(default=None, max_length=2000)
    valid_until: date
    deposit_mode: DepositMode = "percent"
    deposit_value: Decimal = Field(default=Decimal("20"), ge=0, le=100_000_000, decimal_places=2)


class EstimateUpdate(BaseModel):
    line_items: list[InvoiceLineCreate] | None = Field(default=None, min_length=1, max_length=100)
    discount_amount: Decimal | None = Field(default=None, ge=0, le=100_000_000, decimal_places=2)
    tax_rate: Decimal | None = Field(default=None, ge=0, le=100, decimal_places=2)
    notes: str | None = Field(default=None, max_length=2000)
    valid_until: date | None = None
    deposit_mode: DepositMode | None = None
    deposit_value: Decimal | None = Field(default=None, ge=0, le=100_000_000, decimal_places=2)


class EstimateLineRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    inventory_part_id: uuid.UUID | None
    item_type: InvoiceItemType
    description: str
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal
    tax_rate: Decimal | None
    position: int


class EstimateExtraCreate(InvoiceLineCreate):
    reason: str = Field(min_length=3, max_length=1000)


class EstimateExtraRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    item_type: InvoiceItemType
    description: str
    reason: str
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal
    tax_rate: Decimal | None
    charged_amount: Decimal
    status: Literal["pending", "approved", "rejected", "withdrawn"]
    created_at: datetime
    decided_at: datetime | None


class DepositRefundCreate(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)
    return_unused_parts: bool = False
    manual_refund_confirmed: bool = False


class DepositRefundRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    amount: Decimal
    reason: str
    reference: str
    created_at: datetime


class EstimatePaymentSummary(BaseModel):
    deposit_required: Decimal
    deposit_paid: Decimal
    deposit_state: DepositState
    deposit_due_at: datetime | None
    balance_due: Decimal
    balance_payment_available: bool = False
    revised_total: Decimal
    tax_breakdown: list[TaxBreakdown]
    revised_tax_breakdown: list[TaxBreakdown]
    extras: list[EstimateExtraRead]
    refund: DepositRefundRead | None


class EstimateInvoiceSummary(BaseModel):
    status: InvoiceStatus
    total_amount: Decimal
    paid_amount: Decimal
    balance_due: Decimal


class EstimateRead(EstimatePaymentSummary):
    can_request_extra: bool
    can_refund_deposit: bool
    deposit_payment: "PaymentRead | None" = None
    id: uuid.UUID
    work_order_id: uuid.UUID
    converted_invoice_id: uuid.UUID | None
    invoice_summary: EstimateInvoiceSummary | None = None
    estimate_number: str
    version: int
    status: EstimateStatus
    currency: str
    subtotal: Decimal
    discount_amount: Decimal
    tax_rate: Decimal
    tax_amount: Decimal
    total_amount: Decimal
    notes: str | None
    valid_until: date
    approval_expires_at: datetime | None
    responded_at: UtcTimestamp | None
    response_note: str | None
    created_at: datetime
    updated_at: datetime
    line_items: list[EstimateLineRead]


class EstimateSendResponse(BaseModel):
    estimate: EstimateRead
    approval_url: str
    expires_at: datetime


class EstimatePublicAccess(BaseModel):
    token: str | None = Field(default=None, min_length=32, max_length=200)


class EstimatePublicDecision(EstimatePublicAccess):
    decision: Literal["approved", "rejected"]
    note: str | None = Field(default=None, max_length=1000)


class CustomerProgressMilestone(BaseModel):
    event: Literal["opened", "approved", "deposit_paid", "repair_completed", "delivered", "refunded"]
    at: UtcTimestamp


class CustomerDeliveryUpdate(BaseModel):
    expected_delivery_on: date | None
    expected_delivery_time: time | None = None
    note: str | None
    updated_at: UtcTimestamp | None


class DeliveryDelayShare(CustomerDeliveryUpdate):
    tracking_url: str
    whatsapp_recipient: str | None = None


class CustomerNotificationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: uuid.UUID
    delivery_plan_revision: int | None = Field(default=None, ge=0)


class CustomerNotificationRead(BaseModel):
    id: uuid.UUID
    actor_name: str
    notified_at: UtcTimestamp


CustomerNextAction = Literal[
    "approve_estimate", "pay_deposit", "request_deposit_extension", "review_extra",
    "await_workshop", "await_invoice", "pay_balance", "collect_vehicle",
]


CustomerServiceStatus = Literal["received", "inspection", "repairing", "waiting_parts", "completed", "delivered", "cancelled"]


class CustomerProgressRead(CustomerDeliveryUpdate):
    status: CustomerServiceStatus
    next_action: CustomerNextAction | None
    milestones: list[CustomerProgressMilestone]


class CustomerPickupDetails(BaseModel):
    work_order_code: str
    vehicle_description: str


class PublicWorkOrderTracking(BaseModel):
    workshop_name: str
    service_progress: CustomerProgressRead
    pickup: CustomerPickupDetails | None = None
    handover: CustomerHandover | None
    photos: list[WorkOrderPhotoRead]


class EstimatePublicRead(EstimatePaymentSummary):
    id: uuid.UUID
    estimate_number: str
    status: EstimateStatus
    workshop_name: str
    handover: CustomerHandover | None
    vehicle_code: str
    vehicle_description: str
    complaint: str
    currency: str
    subtotal: Decimal
    discount_amount: Decimal
    tax_rate: Decimal
    tax_amount: Decimal
    total_amount: Decimal
    notes: str | None
    valid_until: date
    approval_expires_at: datetime | None
    responded_at: UtcTimestamp | None
    response_note: str | None
    line_items: list[EstimateLineRead]
    service_progress: CustomerProgressRead | None


class EstimateConvertRequest(BaseModel):
    due_date: date | None = None


class CashDepositRequest(BaseModel):
    note: str = Field(min_length=3, max_length=1000)


class ManualDepositRequest(CashDepositRequest):
    amount: Decimal = Field(gt=0, le=100_000_000, decimal_places=2)
    method: ManualDepositMethod
    reference: str | None = Field(default=None, max_length=120)


class CustomerPaymentStart(EstimatePublicAccess):
    stage: Literal["deposit", "balance"]


class InvoiceCreate(BaseModel):
    line_items: list[InvoiceLineCreate] = Field(min_length=1, max_length=100)
    discount_amount: Decimal = Field(default=Decimal("0"), ge=0, le=100_000_000, decimal_places=2)
    tax_rate: Decimal = Field(default=Decimal("20"), ge=0, le=100, decimal_places=2)
    notes: str | None = Field(default=None, max_length=2000)
    due_date: date | None = None


class InvoiceLineRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    inventory_part_id: uuid.UUID | None
    item_type: InvoiceItemType
    description: str
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal
    tax_rate: Decimal | None


class PaymentCreate(BaseModel):
    amount: Decimal = Field(gt=0, le=100_000_000, decimal_places=2)
    method: Literal["cash", "card_pos", "bank_transfer", "other"]
    reference: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=1000)


class PaymentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    amount: Decimal
    method: PaymentMethod
    reference: str | None
    notes: str | None
    received_at: datetime
    refund: DepositRefundRead | None = None


class InvoiceRead(BaseModel):
    id: uuid.UUID
    work_order_id: uuid.UUID
    invoice_number: str
    status: InvoiceStatus
    currency: str
    subtotal: Decimal
    discount_amount: Decimal
    tax_rate: Decimal
    tax_amount: Decimal
    tax_breakdown: list[TaxBreakdown]
    total_amount: Decimal
    paid_amount: Decimal
    balance_due: Decimal
    notes: str | None
    issued_at: datetime
    due_date: date | None
    created_at: datetime
    line_items: list[InvoiceLineRead]
    payments: list[PaymentRead]


class VehicleHistoryOrder(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: WorkOrderStatus
    customer_complaint: str
    diagnosis: str | None
    actions: str | None
    result: str | None
    mileage: int | None
    created_at: UtcTimestamp
    completed_at: UtcTimestamp | None
    delivered_at: UtcTimestamp | None
    dtc_codes: list[DtcCodeRead]


class VehicleServiceEvent(BaseModel):
    id: uuid.UUID
    kind: Literal["appointment", "inspection", "reminder", "repair_completed", "delivered"]
    occurred_at: UtcTimestamp
    work_order_id: uuid.UUID | None = None
    title: str | None = None
    status: str | None = None
    mileage: int | None = None


class VehicleHistoryInvoice(BaseModel):
    id: uuid.UUID
    work_order_id: uuid.UUID
    invoice_number: str
    status: InvoiceStatus
    currency: str
    issued_at: UtcTimestamp
    total_amount: Decimal
    paid_amount: Decimal
    balance_due: Decimal


class VehicleHistoryRead(BaseModel):
    vehicle: VehicleRead
    events: list[VehicleServiceEvent]
    work_orders: list[VehicleHistoryOrder]
    invoices: list[VehicleHistoryInvoice] | None


class IntakeVehicle(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    anonymous_code: str
    brand: str
    model: str
    mileage: int | None


class IntakeMaintenance(BaseModel):
    title: str
    completed_at: UtcTimestamp
    mileage: int | None


class IntakeOpenOrder(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: WorkOrderStatus
    customer_complaint: str
    created_at: UtcTimestamp


class IntakeVehicleHistory(BaseModel):
    vehicle: IntakeVehicle
    last_maintenance: IntakeMaintenance | None
    open_orders: list[IntakeOpenOrder]


class IntakeAppointment(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    vehicle_id: uuid.UUID
    work_order_id: uuid.UUID | None
    scheduled_start: UtcTimestamp
    service_type: str
    customer_complaint: str
    status: AppointmentStatus


class AppointmentIntakeContext(BaseModel):
    appointments: list[IntakeAppointment]
    histories: list[IntakeVehicleHistory]


class AppointmentIntakeResult(BaseModel):
    order: WorkOrderRead
    already_linked: bool = False


class FinanceSummary(BaseModel):
    invoiced_total: Decimal
    collected_total: Decimal
    outstanding_total: Decimal
    total_invoices: int
    paid_invoices: int
    partially_paid_invoices: int
    overdue_invoices: int


DailyPaymentMethod = Literal["cash", "bank_transfer", "card_pos", "other"]


class DailyCollectionTotals(BaseModel):
    collected: Decimal
    refunded: Decimal
    net: Decimal


class DailyCollectionMovement(BaseModel):
    id: uuid.UUID
    kind: Literal["deposit", "payment", "refund"]
    method: DailyPaymentMethod
    amount: Decimal
    occurred_at: UtcTimestamp
    work_order_id: uuid.UUID
    vehicle_id: uuid.UUID
    vehicle_code: str
    invoice_id: uuid.UUID | None
    invoice_number: str | None
    estimate_number: str | None
    reference: str | None


class OpenBalance(BaseModel):
    work_order_id: uuid.UUID
    vehicle_id: uuid.UUID
    vehicle_code: str
    invoice_id: uuid.UUID | None
    document_number: str
    due_date: date | None
    amount: Decimal


CashCountAmount = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]


class DailyCashCountSave(BaseModel):
    opening_cash: CashCountAmount
    counted_cash: CashCountAmount
    observed_net_cash: Decimal = Field(max_digits=16, decimal_places=2)
    note: str | None = Field(default=None, max_length=1000)
    version: UtcTimestamp | None


class DailyCashCountRead(BaseModel):
    opening_cash: Decimal
    counted_cash: Decimal
    net_cash: Decimal
    expected_cash: Decimal
    difference: Decimal
    note: str | None
    updated_at: UtcTimestamp


class DailyCollections(BaseModel):
    day: date
    totals: DailyCollectionTotals
    by_method: dict[DailyPaymentMethod, DailyCollectionTotals]
    movements: list[DailyCollectionMovement]
    open_balances: list[OpenBalance]
    outstanding_total: Decimal
    cash_count: DailyCashCountRead | None


CardChallengeStatus = Literal["pending", "succeeded", "failed", "expired"]


class CardPaymentStart(BaseModel):
    amount: Decimal = Field(gt=0, le=100_000_000, decimal_places=2)
    card_last4: str = Field(pattern=r"^\d{4}$")


class CardPaymentStartResponse(BaseModel):
    challenge_id: uuid.UUID
    redirect_url: str
    expires_at: datetime


class CardChallengeAccess(BaseModel):
    token: str = Field(min_length=40, max_length=200)


class CardChallengeVerify(CardChallengeAccess):
    code: str = Field(pattern=r"^\d{6}$")


class CardChallengeRead(BaseModel):
    challenge_id: uuid.UUID
    invoice_id: uuid.UUID | None
    invoice_number: str
    amount: Decimal
    currency: str
    card_last4: str
    status: CardChallengeStatus
    expires_at: datetime
    attempts_remaining: int


class CardChallengeVerifyResponse(BaseModel):
    status: CardChallengeStatus
    message: str
    attempts_remaining: int
    redirect_url: str | None = None


class CustomerChallengeAccess(EstimatePublicAccess):
    challenge_token: str = Field(min_length=40, max_length=200)


class CustomerChallengeVerify(CustomerChallengeAccess):
    code: str = Field(pattern=r"^\d{6}$")


StockMovementType = Literal["initial", "stock_in", "stock_out", "invoice_sale", "reservation_created", "reservation_released"]
StockMovementFilterType = Literal[
    "initial", "stock_in", "stock_out", "invoice_sale", "reservation_created", "reservation_released", "invoice_refund",
]


class InventoryPartCreate(BaseModel):
    sku: str = Field(min_length=2, max_length=48, pattern=r"^[A-Za-z0-9._/-]+$")
    name: str = Field(min_length=2, max_length=160)
    brand: str | None = Field(default=None, max_length=100)
    category: str | None = Field(default=None, max_length=80)
    unit: str = Field(default="piece", min_length=1, max_length=20)
    initial_quantity: Decimal = Field(default=Decimal("0"), ge=0, le=100_000_000, decimal_places=2)
    low_stock_threshold: Decimal = Field(default=Decimal("1"), ge=0, le=100_000_000, decimal_places=2)
    purchase_price: Decimal = Field(default=Decimal("0"), ge=0, le=100_000_000, decimal_places=2)
    sale_price: Decimal = Field(default=Decimal("0"), ge=0, le=100_000_000, decimal_places=2)

    @field_validator("sku", mode="before")
    @classmethod
    def normalize_sku(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator("name", "unit")
    @classmethod
    def strip_required_inventory_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Alan boş bırakılamaz")
        return normalized

    @field_validator("brand", "category")
    @classmethod
    def strip_optional_inventory_text(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None


class InventoryPartUpdate(BaseModel):
    sku: str | None = Field(default=None, min_length=2, max_length=48, pattern=r"^[A-Za-z0-9._/-]+$")
    name: str | None = Field(default=None, min_length=2, max_length=160)
    brand: str | None = Field(default=None, max_length=100)
    category: str | None = Field(default=None, max_length=80)
    unit: str | None = Field(default=None, min_length=1, max_length=20)
    low_stock_threshold: Decimal | None = Field(default=None, ge=0, le=100_000_000, decimal_places=2)
    purchase_price: Decimal | None = Field(default=None, ge=0, le=100_000_000, decimal_places=2)
    sale_price: Decimal | None = Field(default=None, ge=0, le=100_000_000, decimal_places=2)
    active: bool | None = None

    @field_validator("sku", mode="before")
    @classmethod
    def normalize_optional_sku(cls, value: str | None) -> str | None:
        return value.strip().upper() if value is not None else None

    @field_validator("name", "unit")
    @classmethod
    def strip_optional_required_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("Alan boş bırakılamaz")
        return normalized

    @field_validator("brand", "category")
    @classmethod
    def strip_optional_part_text(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None


class InventoryPartRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    sku: str
    name: str
    brand: str | None
    category: str | None
    unit: str
    stock_quantity: Decimal
    reserved_quantity: Decimal
    available_quantity: Decimal
    low_stock_threshold: Decimal
    purchase_price: Decimal
    sale_price: Decimal
    active: bool
    is_low_stock: bool
    created_at: datetime
    updated_at: datetime


class StockReservationRead(BaseModel):
    estimate_id: uuid.UUID
    estimate_number: str
    work_order_id: uuid.UUID
    vehicle_code: str
    vehicle_brand: str
    vehicle_model: str
    quantity: Decimal


class ReservedWorkOrderPart(BaseModel):
    part_id: uuid.UUID
    sku: str
    name: str
    unit: str
    quantity: Decimal


class PartOrderCreate(BaseModel):
    part_id: uuid.UUID
    supplier: str = Field(min_length=2, max_length=120)
    expected_on: date
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=2)

    @field_validator("supplier", mode="before")
    @classmethod
    def trim_supplier(cls, value):
        return value.strip() if isinstance(value, str) else value


class PartOrderUpdate(BaseModel):
    status: Literal["received", "cancelled"]


class PartOrderReschedule(BaseModel):
    expected_on: date
    version: int = Field(ge=0)


class PartOrderRead(PartOrderCreate):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    work_order_id: uuid.UUID
    sku: str
    part_name: str
    unit: str
    status: Literal["ordered", "received", "cancelled"]
    created_at: UtcTimestamp
    received_at: UtcTimestamp | None
    previous_expected_on: date | None
    schedule_version: int


class StockMovementCreate(BaseModel):
    movement_type: Literal["stock_in", "stock_out"]
    quantity: Decimal = Field(gt=0, le=100_000_000, decimal_places=2)
    notes: str | None = Field(default=None, max_length=1000)


class StockMovementRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    part_id: uuid.UUID
    movement_type: StockMovementType
    quantity_delta: Decimal
    balance_after: Decimal
    reference_type: str | None
    reference_id: uuid.UUID | None
    reference_number: str | None = None
    work_order_id: uuid.UUID | None = None
    notes: str | None
    created_at: UtcTimestamp


class StockMovementWithPart(StockMovementRead):
    part_sku: str
    part_name: str
    part_unit: str


class StockMovementTotals(BaseModel):
    unit: str
    incoming: Decimal = Decimal("0")
    outgoing: Decimal = Decimal("0")
    reserved: Decimal = Decimal("0")
    returned: Decimal = Decimal("0")


class StockMovementPage(BaseModel):
    items: list[StockMovementWithPart]
    next_offset: int | None
    totals: list[StockMovementTotals]


class InventorySummary(BaseModel):
    total_parts: int
    low_stock_parts: int
    out_of_stock_parts: int
    inventory_cost_value: Decimal
    inventory_sale_value: Decimal

