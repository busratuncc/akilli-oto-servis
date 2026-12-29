from contextvars import ContextVar

from fastapi import HTTPException, Request
from fastapi.routing import APIRoute

actor_id = ContextVar("workshop_actor_id", default=None)

SHARED = {
    "current_user", "mobile_web_session", "logout", "update_user_preferences", "update_profile", "account_activity",
    "accept_team_invitation", "dashboard_summary", "list_vehicles", "get_vehicle", "vehicle_obd_history", "get_vehicle_history",
    "download_vehicle_history_pdf",
    "get_vehicle_intake_history",
    "list_work_orders", "get_work_order", "create_work_order", "update_work_order", "list_work_order_reserved_parts", "list_technicians",
    "get_work_order_review", "get_repair_timer", "inspection_template", "list_inspection_reports", "get_work_order_inspection",
    "preview_repeat_faults", "get_repeat_fault", "list_repeat_repair_quality", "export_repeat_repair_quality",
    "list_repeat_repair_quality_reviewers",
    "get_repair_warranty",
    "list_work_order_photos", "get_work_order_photo",
    "list_part_orders", "list_part_ready_notifications", "read_part_ready_notification", "list_work_order_part_notifications",
}
MECHANIC = {
    "change_repair_timer",
    "save_repeat_fault_review",
    "upload_work_order_photo", "create_inspection_report", "update_inspection_report",
    "preview_extraction", "transcribe_audio", "ai_runtime_status", "search_cases", "evidence_based_assistance",
    "list_speech_evaluations", "save_speech_evaluation", "create_evaluation_query", "list_evaluation_queries",
    "list_speech_obd_corrections", "save_speech_obd_correction", "export_speech_obd_corrections",
    "delete_evaluation_query", "run_evaluation", "list_evaluation_runs", "evaluation_summary", "export_evaluation_run",
}
ADVISOR = {
    "save_repair_warranty", "save_return_warranty",
    "create_vehicle", "update_vehicle", "set_vehicle_archived", "deliver_work_order", "update_customer_progress", "get_delivery_delay_share", "technician_summary",
    "get_work_order_customer_phone", "update_work_order_customer_phone",
    "get_work_order_customer_email", "update_work_order_customer_email",
    "update_repair_delay",
    "suggest_delivery_duration",
    "list_work_order_customer_notifications", "record_work_order_customer_notification",
    "list_workshop_queue", "get_work_order_handover", "create_part_order", "update_part_order",
    "reschedule_part_order", "get_part_delivery_impact", "remind_part_ready_notification",
    "list_part_reminder_batches", "send_part_reminder_batch", "export_part_reminder_batches", "download_part_reminder_batches_pdf",
    "list_part_reminder_saved_filters", "create_part_reminder_saved_filter",
    "update_part_reminder_saved_filter", "delete_part_reminder_saved_filter",
    "set_part_reminder_default_filter",
    "set_part_reminder_saved_filter_sharing",
    "refresh_part_reminder_saved_filter",
    "preview_part_reminder_saved_filter_source",
    "download_handover_receipt", "handover_tracking_link",
    "create_appointment", "list_appointments", "update_appointment", "list_appointment_history", "create_maintenance_reminder",
    "list_appointment_intake", "create_appointment_intake",
    "list_maintenance_reminders", "update_maintenance_reminder", "schedule_summary",
    "create_estimate", "list_estimates", "update_estimate", "send_estimate_for_approval",
    "list_estimate_decision_notifications", "read_estimate_decision_notification",
    "request_estimate_extra", "withdraw_estimate_extra", "convert_estimate_to_invoice",
    "list_inventory_parts", "inventory_summary", "list_stock_movements", "list_stock_reservations",
    "list_stock_movement_page", "export_stock_movements", "download_stock_movements_pdf",
    "list_invoices", "get_invoice", "finance_summary", "set_work_order_photo_visibility", "create_invoice",
    "get_daily_collections",
    "download_estimate_pdf", "download_invoice_pdf",
}


class WorkshopRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()
        role_routes = {"mechanic": SHARED | MECHANIC, "advisor": SHARED | ADVISOR}

        async def enforce(request: Request):
            role = getattr(request.state, "role", None)
            if role is not None and role != "owner" and self.name not in role_routes.get(role, set()):
                raise HTTPException(status_code=403, detail="Bu işlem için yetkiniz yok")
            return await handler(request)

        return enforce
