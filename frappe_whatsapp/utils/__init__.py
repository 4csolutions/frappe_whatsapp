"""Run on each event."""
import frappe

from frappe.core.doctype.server_script.server_script_utils import EVENT_MAP
from frappe.utils import cast


def _has_value_changed(doc, fieldname):
    """Return True if fieldname changed compared to doc_before_save (works for save and db_set)."""
    if not fieldname or doc.is_new():
        return False

    df = doc.meta.get_field(fieldname)
    if not df:
        return False

    doc_before_save = doc.get_doc_before_save()
    old_val = doc_before_save.get(fieldname) if doc_before_save else None
    new_val = doc.get(fieldname)

    return cast(df.fieldtype, new_val) != cast(df.fieldtype, old_val)


def run_server_script_for_doc_event(doc, event, *args, **kwargs):
    """Run WhatsApp Notifications for document events (including Value Change & Method)."""
    if frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_uninstall:
        return

    doctype_map = get_notifications_map().get(doc.doctype)
    if not doctype_map:
        return

    if doc.flags.wa_notifications_executed is None:
        doc.flags.wa_notifications_executed = set()

    def _schedule_once(notification_name):
        if notification_name in doc.flags.wa_notifications_executed:
            return
        doc.flags.wa_notifications_executed.add(notification_name)
        _schedule_whatsapp_notification(notification_name, doc)

    # 1. Value Change (fires on on_change, including db_set / frappe.db.set_value)
    if event == "on_change":
        if not doc.flags.in_insert and not doc.flags.in_delete:
            for item in doctype_map.get("Value Change", []):
                if _has_value_changed(doc, item.get("value_changed")):
                    _schedule_once(item["name"])

    # 2. Standard mapped DocType events (After Save, After Insert, After Submit, etc.)
    mapped_event = EVENT_MAP.get(event)
    if mapped_event:
        for notification_name in doctype_map.get(mapped_event, []):
            _schedule_once(notification_name)

    # 3. Custom Method triggers (e.g. on_payment_authorized, before_print, or explicit calls)
    method_map = doctype_map.get("Method", {})
    for notification_name in method_map.get(event, []):
        _schedule_once(notification_name)


def _schedule_whatsapp_notification(notification_name, doc):
    """Schedule WhatsApp notification to run after commit.

    Frappe v16 disallows frappe.db.commit() in doc hooks, so we defer
    the API call to after the transaction commits. This ensures share
    keys (for document print attachments) are persisted before the
    WhatsApp message containing their URL is sent to Meta.

    On Frappe v14/v15, after_commit is not available, so we call directly.
    """
    if hasattr(frappe.db, "after_commit"):
        # Frappe v16+: run after the doc-event transaction commits so that
        # share keys / set-property-after-alert writes are visible to Meta,
        # and commit our own writes (WhatsApp Message + Notification Log)
        # since we are outside the request's auto-commit scope.
        frappe.db.after_commit.add(
            lambda: _send_whatsapp_notification(
                notification_name, doc.doctype, doc.name, commit=True
            )
        )
    else:
        # Frappe v14/v15
        _send_whatsapp_notification(notification_name, doc.doctype, doc.name)


def _send_whatsapp_notification(notification_name, doctype, docname, commit=False):
    """Send WhatsApp notification."""
    try:
        doc = frappe.get_doc(doctype, docname)
        frappe.get_doc(
            "WhatsApp Notification",
            notification_name
        ).send_template_message(doc)
        if commit:
            # nosemgrep: frappe-manual-commit -- runs in after_commit callback outside request scope; WhatsApp Message + Notification Log rows rely on this to persist
            frappe.db.commit()
    except Exception:
        if commit:
            frappe.db.rollback()
        frappe.log_error(
            title=f"WhatsApp Notification failed: {notification_name}"
        )


def get_notifications_map():
    """Get cached mapping of enabled DocType Event WhatsApp Notifications."""
    if frappe.flags.in_patch and not frappe.db.table_exists("WhatsApp Notification"):
        return {}

    cached = frappe.cache().get_value("whatsapp_notification_map")
    if cached is not None:
        return cached

    fields = ["name", "reference_doctype", "doctype_event", "notification_type"]
    has_value_changed = frappe.db.has_column("WhatsApp Notification", "value_changed")
    has_method = frappe.db.has_column("WhatsApp Notification", "method")
    if has_value_changed:
        fields.append("value_changed")
    if has_method:
        fields.append("method")

    notification_map = {}
    enabled_whatsapp_notifications = frappe.get_all(
        "WhatsApp Notification",
        fields=fields,
        filters={"disabled": 0, "notification_type": "DocType Event"},
    )
    for notification in enabled_whatsapp_notifications:
        dt_map = notification_map.setdefault(notification.reference_doctype, {})
        event = notification.doctype_event
        if event == "Value Change":
            dt_map.setdefault("Value Change", []).append({
                "name": notification.name,
                "value_changed": notification.get("value_changed"),
            })
        elif event == "Method":
            method_name = notification.get("method")
            if method_name:
                dt_map.setdefault("Method", {}).setdefault(method_name, []).append(notification.name)
        elif event not in ("Days Before", "Days After", "Minutes Before", "Minutes After", "Custom"):
            dt_map.setdefault(event, []).append(notification.name)

    frappe.cache().set_value("whatsapp_notification_map", notification_map)

    return notification_map


def trigger_whatsapp_notifications_all():
    """Run all."""
    trigger_whatsapp_notifications("All")


def trigger_whatsapp_notifications_hourly():
    """Run hourly."""
    trigger_whatsapp_notifications("Hourly")


def trigger_whatsapp_notifications_daily():
    """Run daily."""
    trigger_whatsapp_notifications("Daily")


def trigger_whatsapp_notifications_weekly():
    """Trigger notification."""
    trigger_whatsapp_notifications("Weekly")


def trigger_whatsapp_notifications_monthly():
    """Trigger notification."""
    trigger_whatsapp_notifications("Monthly")


def trigger_whatsapp_notifications_yearly():
    """Trigger notification."""
    trigger_whatsapp_notifications("Yearly")


def trigger_whatsapp_notifications_hourly_long():
    """Trigger notification."""
    trigger_whatsapp_notifications("Hourly Long")


def trigger_whatsapp_notifications_daily_long():
    """Trigger notification."""
    trigger_whatsapp_notifications("Daily Long")


def trigger_whatsapp_notifications_weekly_long():
    """Trigger notification."""
    trigger_whatsapp_notifications("Weekly Long")


def trigger_whatsapp_notifications_monthly_long():
    """Trigger notification."""
    trigger_whatsapp_notifications("Monthly Long")


def trigger_whatsapp_notifications(event):
    """Run cron."""
    wa_notify_list = frappe.get_list(
        "WhatsApp Notification",
        filters={
            "event_frequency": event,
            "disabled": 0,
        }
    )

    for wa in wa_notify_list:
        frappe.get_doc(
            "WhatsApp Notification",
            wa.name,
        ).send_scheduled_message()

def get_whatsapp_account(phone_id=None, account_type='incoming'):
    """map whatsapp account with message"""
    if phone_id:
        account_name = frappe.db.get_value('WhatsApp Account', {'phone_id': phone_id}, 'name')
        if account_name:
            return frappe.get_doc("WhatsApp Account", account_name)

    account_field_type = 'is_default_incoming' if account_type =='incoming' else 'is_default_outgoing' 
    default_account_name = frappe.db.get_value('WhatsApp Account', {account_field_type: 1}, 'name')
    if default_account_name:
        return frappe.get_doc("WhatsApp Account", default_account_name)

    return None

def format_number(number):
    """Format number."""
    if number.startswith("+"):
        number = number[1 : len(number)]

    return number