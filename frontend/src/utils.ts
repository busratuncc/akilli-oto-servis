import type { AppointmentSlot, WorkOrderStatus } from "./types";

export function vehicleSearchKey(value: string) {
  return value.toLowerCase().normalize("NFD").replace(/\p{M}/gu, "").replaceAll("ı", "i").replace(/[^\p{L}\p{N}]/gu, "");
}

export const WORK_ORDER_STATUSES: WorkOrderStatus[] = [
  "draft",
  "inspection",
  "repairing",
  "waiting_parts",
  "completed",
  "cancelled",
];

export function formatDate(value: string, language: "tr" | "en" = "tr", timeZone?: string) {
  return new Intl.DateTimeFormat(language === "tr" ? "tr-TR" : "en-GB", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone,
  }).format(new Date(value));
}

export function localDateTimeInputValue(date: Date) {
  const pad = (value: number) => String(value).padStart(2, "0");
  const day = `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
  const time = `${pad(date.getHours())}:${pad(date.getMinutes())}`;
  return `${day}T${time}`;
}

export function formatAppointmentSlot(slot: AppointmentSlot, language: "tr" | "en") {
  return new Intl.DateTimeFormat(language === "tr" ? "tr-TR" : "en-GB", {
    dateStyle: "medium",
    timeStyle: "short",
  }).formatRange(new Date(slot.scheduled_start), new Date(slot.scheduled_end));
}

export function formatNumber(value: number | null | undefined, language: "tr" | "en" = "tr") {
  return value == null ? "—" : new Intl.NumberFormat(language === "tr" ? "tr-TR" : "en-GB").format(value);
}

export function formatCurrency(value: number | string, language: "tr" | "en" = "tr", currency = "TRY") {
  return new Intl.NumberFormat(language === "tr" ? "tr-TR" : "en-GB", {
    style: "currency",
    currency,
    minimumFractionDigits: 2,
  }).format(Number(value));
}

export function formatRepairDuration(seconds: number, language: "tr" | "en") {
  const hours = formatNumber(Math.floor(seconds / 3600), language);
  const minutes = String(Math.floor(seconds / 60) % 60).padStart(2, "0");
  const remainder = String(seconds % 60).padStart(2, "0");
  return `${hours}:${minutes}:${remainder}`;
}

export function formatDateOnly(value: string, language: "tr" | "en" = "tr") {
  return new Intl.DateTimeFormat(language === "tr" ? "tr-TR" : "en-GB", {
    dateStyle: "medium",
  }).format(new Date(`${value}T00:00:00`));
}

export function orderCode(id: string) {
  return `SE-${id.slice(0, 6).toUpperCase()}`;
}
