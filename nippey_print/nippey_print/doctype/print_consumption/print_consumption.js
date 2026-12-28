frappe.ui.form.on("Print Consumption", {
    setup(frm) {
        frm.set_query("label", () => ({
            query: "nippey_print.nippey_print.doctype.print_consumption.print_consumption.matching_labels",
            filters: {consumption: frm.doc.name},
        }));
        frm.set_query("purchase_invoice", () => ({filters: {docstatus: 1}}));
    },
    async assignment(frm) {
        if (frm.doc.assignment !== "Erfasste Rolle") await frm.set_value("label", null);
        frm.trigger("show_booking_action");
    },
    refresh(frm) {
        for (const field of ["assignment", "label", "purchase_invoice", "purpose", "outcome", "note"]) {
            frm.set_df_property(field, "read_only", Boolean(frm.doc.stock_entry));
        }
        if (frm.doc.stock_entry) {
            frm.disable_save();
            return;
        }
        frm.trigger("show_booking_action");
    },
    show_booking_action(frm) {
        frm.remove_custom_button("Verbrauch buchen");
        frm.remove_custom_button("Zuordnung bestätigen");
        const unknown = frm.doc.assignment === "Unbekannte Rolle";
        const title = unknown ? "Zuordnung bestätigen" : "Verbrauch buchen";
        frm.add_custom_button(title, async () => {
            if (!unknown && !frm.doc.label) {
                frappe.msgprint("Bitte eine Rolle oder „Unbekannte Rolle“ auswählen.");
                return;
            }
            if (frm.is_dirty()) await frm.save();
            const {label, grams, purpose, outcome} = frm.doc;
            if (!unknown && (!purpose || !outcome)) {
                frappe.msgprint("Bitte Rolle, Verwendung und Verbrauchsart auswählen.");
                return;
            }
            frappe.confirm(
                unknown ? "Verbrauch mit unbekannter Rolle bestätigen? Der Bestand bleibt unverändert."
                    : `${grams} g von ${frappe.utils.escape_html(label)} abbuchen?`,
                async () => {
                    await frappe.call({
                        method: "nippey_print.nippey_print.doctype.print_consumption.print_consumption.book",
                        args: {name: frm.doc.name},
                        freeze: true,
                    });
                    await frm.reload_doc();
                }
            );
        });
    },
});
