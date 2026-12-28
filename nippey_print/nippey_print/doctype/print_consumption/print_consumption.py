import frappe
from frappe.model.document import Document
from frappe.utils import escape_html

from nippey_print.filament import consume_spool, spool_details


class PrintConsumption(Document):
    def validate(self):
        before = self.get_doc_before_save()
        if not before:
            return
        if before.stock_entry:
            frappe.throw("Dieser Verbrauch ist bereits gebucht.")
        for field in ("observed_at", "spool", "grams", "print_job_id", "gcode_file", "comparison",
                      "suggestions", "status", "stock_entry"):
            if self.has_value_changed(field):
                frappe.throw("Die Messdaten dürfen nicht geändert werden.")


@frappe.whitelist(methods=["POST"])
def book(name):
    doc = frappe.get_doc("Print Consumption", name, for_update=True)
    doc.check_permission("write")
    if doc.stock_entry:
        return doc.stock_entry
    if not (doc.label and doc.purpose and doc.outcome):
        frappe.throw("Bitte Rolle, Verwendung und Verbrauchsart auswählen.")
    if doc.purchase_invoice:
        invoice = frappe.get_doc("Purchase Invoice", doc.purchase_invoice)
        invoice.check_permission("read")
        if invoice.docstatus != 1:
            frappe.throw("Bitte eine gebuchte Einkaufsrechnung auswählen.")
    details = spool_details(doc.label)
    result = consume_spool(doc.label, doc.grams, details["qty"], doc.purpose, doc.outcome,
                           note=f"{doc.name} | {doc.note or ''}")
    if doc.gcode_file:
        lines = [f"PrintJobHistory #{doc.print_job_id} · {doc.gcode_file}", doc.comparison]
        entry = frappe.get_doc("Stock Entry", result["stock_entry"])
        entry.add_comment("Comment", text="<br>".join(escape_html(line) for line in lines if line))
    doc.db_set({"stock_entry": result["stock_entry"], "status": "Gebucht"})
    return result["stock_entry"]
