frappe.listview_settings["Print Consumption"] = {
    add_fields: ["gcode_file"],
    onload(listview) {
        const renderRow = listview.get_list_row_html.bind(listview);
        listview.get_list_row_html = (doc, options) => {
            const template = document.createElement("template");
            template.innerHTML = renderRow(doc, options);
            const row = template.content.querySelector(".list-row");
            const filename = document.createElement("a");
            filename.href = listview.get_form_link(doc);
            filename.textContent = doc.gcode_file || "Keine G-Code-Datei zugeordnet";
            filename.title = filename.textContent;
            filename.className = "text-muted small";
            filename.style.cssText = "display:block;white-space:nowrap;overflow-x:auto;padding:0 0 8px 28px";
            row.style.borderBottom = "none";
            filename.style.borderBottom = "1px solid var(--border-color)";
            row.after(filename);
            return template.innerHTML;
        };
    },
};
