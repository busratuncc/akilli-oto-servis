import type { WorkshopRole } from "./types";

const advisorPages = new Set(["/appointments", "/technicians", "/estimates", "/inventory", "/finance", "/workshop-queue"]);
const mechanicPages = new Set(["/assistant", "/evaluation", "/speech-evaluation"]);

export function canOpenPage(role: WorkshopRole, path: string): boolean {
  if (role === "owner") return true;
  const normalized = path.toLowerCase().replace(/\/+$/, "") || "/";
  if (advisorPages.has(normalized)) return role === "advisor";
  if (mechanicPages.has(normalized)) return role === "mechanic";
  if (normalized === "/analytics" || normalized.startsWith("/finance/") || normalized === "/team") return false;
  return true;
}
