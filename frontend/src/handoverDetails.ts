import type { HandoverDetails } from "./types";

export const emptyMaintenance = { title: "", date: "", mileage: "" };

export function handoverDetails(summary: string, fields: typeof emptyMaintenance): HandoverDetails | null {
  const title = fields.title.trim();
  const mileage = fields.mileage.trim();
  const validMileage = mileage === "" || (/^\d{1,7}$/.test(mileage) && Number(mileage) <= 5000000);
  const date = new Date(`${fields.date}T00:00:00Z`);
  const validDate = fields.date === "" || (Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === fields.date
    && !fields.date.startsWith("0000"));
  if (!validMileage || !validDate || ((title || fields.date || mileage) && title.length < 2)) return null;
  const service_summary = summary.trim() || null;
  return {
    service_summary,
    maintenance: title ? {
      title, due_date: fields.date || null, due_mileage: mileage === "" ? null : Number(mileage),
    } : null,
  };
}
