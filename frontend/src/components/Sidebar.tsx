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
  FlaskConical,
  CalendarDays,
  ClipboardCheck,
  FileCheck2,
  ChartNoAxesCombined,
  UsersRound,
} from "lucide-react";
import { NavLink } from "react-router-dom";
import { canOpenPage } from "../access";
import { useI18n } from "../i18n";
import type { WorkshopRole } from "../types";

const links = [
  { to: "/", label: "nav.dashboard", icon: Gauge, end: true },
  { to: "/vehicles", label: "nav.vehicles", icon: CarFront },
  { to: "/work-orders", label: "nav.orders", icon: ClipboardList },
  { to: "/workshop-queue", label: "queue.title", icon: ListTodo },
  { to: "/appointments", label: "nav.appointments", icon: CalendarDays },
  { to: "/technicians", label: "nav.technicians", icon: UsersRound },
  { to: "/analytics", label: "nav.analytics", icon: ChartNoAxesCombined },
  { to: "/inspections", label: "nav.inspections", icon: ClipboardCheck },
  { to: "/estimates", label: "nav.estimates", icon: FileCheck2 },
  { to: "/inventory", label: "nav.inventory", icon: Warehouse },
  { to: "/finance", label: "nav.finance", icon: ReceiptText },
  { to: "/assistant", label: "nav.assistant", icon: Bot },
  { to: "/evaluation", label: "nav.evaluation", icon: FlaskConical },
  { to: "/speech-evaluation", label: "speech.title", icon: FlaskConical },
  { to: "/settings", label: "nav.settings", icon: Settings },
  { to: "/team", label: "team.title", icon: UsersRound },
];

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
        {links.filter(({ to }) => canOpenPage(role, to)).map(({ to, label, icon: Icon, end }) => (
          <NavLink key={to} to={to} end={end} className={({ isActive }) => isActive ? "nav-link active" : "nav-link"}>
            <Icon size={19} />
            <span>{t(label)}</span>
          </NavLink>
        ))}
      </nav>

    </aside>
  );
}
