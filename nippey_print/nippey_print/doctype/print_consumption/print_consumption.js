frappe.ui.form.on("Print Consumption", {
    setup(frm) {
        frm.set_query("label", () => ({filters: {status: "Active"}}));
        frm.set_query("purchase_invoice", () => ({filters: {docstatus: 1}}));
    },
    refresh(frm) {
        if (frm.doc.stock_entry) {
            frm.disable_save();
            for (const field of ["label", "purchase_invoice", "purpose", "outcome", "note"]) {
                frm.set_df_property(field, "read_only", 1);
            }
            return;
        }
        frm.add_custom_button("Verbrauch buchen", async () => {
            if (frm.is_dirty()) await frm.save();
            const {label, grams, purpose, outcome} = frm.doc;
            if (!label || !purpose || !outcome) {
                frappe.msgprint("Bitte Rolle, Verwendung und Verbrauchsart auswählen.");
                return;
            }
            frappe.confirm(
                `${grams} g von ${frappe.utils.escape_html(label)} abbuchen?`,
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
