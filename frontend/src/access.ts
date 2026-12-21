import type { WorkshopRole } from "./types";

const advisorPages = new Set(["/appointments", "/technicians", "/estimates", "/inventory", "/finance", "/finance/daily-collections", "/workshop-queue"]);

export function canOpenPage(role: WorkshopRole, path: string): boolean {
  if (role === "owner") return true;
  const normalized = path.toLowerCase().replace(/\/+$/, "") || "/";
  if (advisorPages.has(normalized) || /^\/work-orders\/[^/]+\/(handover|delivery-plan)$/.test(normalized)) return role === "advisor";
  if (normalized === "/assistant") return role === "mechanic";
  if (normalized === "/analytics" || normalized.startsWith("/finance/") || normalized === "/team") return false;
  return true;
}
