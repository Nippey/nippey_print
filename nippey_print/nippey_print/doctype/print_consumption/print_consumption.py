import frappe
from frappe.model.document import Document
from frappe.utils import escape_html

from nippey_print.filament import consume_spool, inventory_overview, spool_details
from nippey_print.octoprint import compatible_material, profile_material

UNKNOWN = "Unbekannte Rolle"
KNOWN = "Erfasste Rolle"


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
        if self.assignment == UNKNOWN and self.label:
            frappe.throw("Bitte entweder eine Rolle oder „Unbekannte Rolle“ auswählen.")
        if self.label:
            self.assignment = KNOWN
            self.check_material(spool_details(self.label))
        if self.assignment != UNKNOWN and before.status == "Rolle unbekannt":
            self.status = "Zur Prüfung"

    def check_material(self, details):
        material = profile_material(self.gcode_file)
        if not compatible_material(details["material"], material):
            frappe.throw(f"Die Rolle passt nicht zum Filamentprofil {material}.")


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def matching_labels(doctype, txt, searchfield, start, page_len, filters):
    doc = frappe.get_doc("Print Consumption", filters["consumption"])
    doc.check_permission("read")
    material = profile_material(doc.gcode_file)
    matches = []
    for row in inventory_overview()["rows"]:
        if row["qty"] <= 0 or not compatible_material(row["material"], material):
            continue
        description = f'{row["material"]} · {row["manufacturer"]} · {row["colour"]} · {row["qty"]:g} g'
        if txt.casefold() in f'{row["label"]} {description}'.casefold():
            matches.append((row["label"], description))
    return matches[start:start + page_len]


@frappe.whitelist(methods=["POST"])
def book(name):
    doc = frappe.get_doc("Print Consumption", name, for_update=True)
    doc.check_permission("write")
    if doc.stock_entry:
        return doc.stock_entry
    if doc.assignment == UNKNOWN:
        if doc.label:
            frappe.throw("Bitte die Rollenzuordnung prüfen.")
        if doc.status != "Rolle unbekannt":
            doc.db_set("status", "Rolle unbekannt")
        return None
    if not doc.label:
        frappe.throw("Bitte eine Rolle oder „Unbekannte Rolle“ auswählen.")
    if not (doc.purpose and doc.outcome):
        frappe.throw("Bitte Rolle, Verwendung und Verbrauchsart auswählen.")
    if doc.purchase_invoice:
        invoice = frappe.get_doc("Purchase Invoice", doc.purchase_invoice)
        invoice.check_permission("read")
        if invoice.docstatus != 1:
            frappe.throw("Bitte eine gebuchte Einkaufsrechnung auswählen.")
    details = spool_details(doc.label)
    doc.check_material(details)
    result = consume_spool(doc.label, doc.grams, details["qty"], doc.purpose, doc.outcome,
                           note=f"{doc.name} | {doc.note or ''}")
    if doc.gcode_file:
        lines = [f"PrintJobHistory #{doc.print_job_id} · {doc.gcode_file}", doc.comparison]
        entry = frappe.get_doc("Stock Entry", result["stock_entry"])
        entry.add_comment("Comment", text="<br>".join(escape_html(line) for line in lines if line))
    doc.db_set({"stock_entry": result["stock_entry"], "status": "Gebucht"})
    return result["stock_entry"]
