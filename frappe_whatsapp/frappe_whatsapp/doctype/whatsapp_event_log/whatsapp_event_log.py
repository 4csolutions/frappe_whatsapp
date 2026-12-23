# Copyright (c) 2026, Shridhar Patil and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.query_builder import Interval
from frappe.query_builder.functions import Now


class WhatsAppEventLog(Document):
    @staticmethod
    def clear_old_logs(days=7):
        table = frappe.qb.DocType("WhatsApp Event Log")
        cutoff = Now() - Interval(days=days)
        batch_size = 10000

        while True:
            names = (
                frappe.qb.from_(table)
                .select(table.name)
                .where(table.creation < cutoff)
                .limit(batch_size)
                .run(pluck=True)
            )
            if not names:
                break
            frappe.qb.from_(table).delete().where(table.name.isin(names)).run()
            frappe.db.commit()
