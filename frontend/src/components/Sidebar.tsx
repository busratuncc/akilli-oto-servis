import {
  Bot,
  CarFront,
  ClipboardList,
  ListTodo,
  Gauge,
  ReceiptText,
  Settings,
  Wrench,
  Warehouse,
  CalendarDays,
  ClipboardCheck,
  FileCheck2,
  ChartNoAxesCombined,
  UsersRound,
  ShieldCheck,
} from "lucide-react";
import { NavLink } from "react-router-dom";
import { canOpenPage } from "../access";
import { useI18n } from "../i18n";
import { workshopPages } from "../navigation";
import type { WorkshopRole } from "../types";

const icons = {
  "/": Gauge, "/vehicles": CarFront, "/work-orders": ClipboardList, "/workshop-queue": ListTodo,
  "/appointments": CalendarDays, "/technicians": UsersRound, "/analytics": ChartNoAxesCombined,
  "/quality": ShieldCheck,
  "/inspections": ClipboardCheck, "/estimates": FileCheck2, "/inventory": Warehouse,
  "/finance": ReceiptText, "/assistant": Bot, "/settings": Settings, "/team": UsersRound,
};

export function Sidebar({ role }: { role: WorkshopRole }) {
  const { t } = useI18n();
  return (
    <aside className="sidebar">
      <div className="brand">
        <span className="brand-mark"><Wrench size={22} /></span>
        <div>
          <strong>{t("app.name")}</strong>
          <small>{t("app.workshop")}</small>
        </div>
      </div>

      <nav className="navigation" aria-label={t("nav.menu")}>
        {workshopPages.filter(({ path }) => canOpenPage(role, path)).map(({ path, title }) => {
          const Icon = icons[path];
          return <NavLink key={path} to={path} end={path === "/"} className={({ isActive }) => isActive ? "nav-link active" : "nav-link"}>
            <Icon size={19} />
            <span>{t(title)}</span>
          </NavLink>;
        })}
      </nav>

    </aside>
  );
}
