"""Collect Filament Manager counter changes for review, without posting stock."""
import json
import math
import re
from pathlib import Path

import frappe
import requests
from frappe.utils import now_datetime

from .filament import inventory_overview

SETTINGS = "Nippey Print Settings"


def _get(config, endpoint):
    url = config["url"].rstrip("/") + "/plugin/filamentmanager/" + endpoint
    with requests.get(url, headers={"X-Api-Key": config["api_key"]},
                      timeout=8, allow_redirects=False) as response:
        response.raise_for_status()
        return response.json()[endpoint]


def _snapshot(spool):
    profile = spool["profile"]
    used = float(spool["used"])
    if not math.isfinite(used) or used < 0:
        raise ValueError("Invalid filament counter")
    return dict(id=spool["id"], name=spool["name"], material=profile["material"],
                vendor=profile["vendor"], used=used)


def _words(text):
    return set(re.findall(r"\w+", (text or "").casefold()))


def _suggestions(spool, rows):
    words = _words(spool["name"]) - _words(spool["material"])
    for group in ({"white", "weiß", "weiss"}, {"grey", "gray", "grau"},
                  {"red", "rot"}, {"black", "schwarz"}, {"anthracite", "anthrazit"}):
        if words & group:
            words |= group
    candidates = []
    for row in rows:
        if row["qty"] <= 0 or row["material"].casefold() not in _words(spool["material"]):
            continue
        colour = _words(row["colour"]) | _words(row["manufacturer_color"]) | _words(row["ral"])
        if "aluminium" in colour and "aluminium" not in words:
            continue
        if not words & colour:
            continue
        same_vendor = (row["manufacturer"] or "").casefold() == (spool["vendor"] or "").casefold()
        candidates.append((same_vendor, row))
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    return "\n".join(
        f'{row["label"]} · {row["manufacturer"]} · {row["colour"]} · {row["qty"]:g} g'
        for _, row in candidates
    ) or "Keine passende Rolle gefunden"


def _changes(previous, current, spools):
    for key, old in previous.items():
        new = current.get(key) or spools.get(key)
        if not new or any(old[k] != new[k] for k in ("name", "vendor", "material")):
            continue
        delta = round(new["used"] - old["used"], 3)
        if delta > 0:
            yield new, delta
        elif new["used"] >= old["used"] and key in current:
            # Keep sub-milligram increments until they can be booked.
            new["used"] = old["used"]


def poll():
    path = Path(frappe.get_site_path(".octoprint.json"))
    if not path.is_file():
        return
    config = json.loads(path.read_text())
    # Serialize reads and writes, including the first poll on a new site.
    frappe.db.get_value("DocType", SETTINGS, "name", for_update=True)
    state = json.loads(frappe.db.get_single_value(SETTINGS, "octoprint_state", cache=False) or "{}")
    previous = state.get("active", {}) if state.get("url") == config["url"] else {}
    current = {str(s["spool"]["id"]): _snapshot(s["spool"])
               for s in _get(config, "selections") if s.get("spool")}
    # A spool may have been changed immediately after the print ended.
    missing = previous.keys() - current.keys()
    spools = {str(s["id"]): _snapshot(s) for s in _get(config, "spools")
              if str(s["id"]) in missing} if missing else {}
    changes = list(_changes(previous, current, spools))
    rows = inventory_overview()["rows"] if changes else []
    for spool, grams in changes:
        frappe.get_doc(dict(doctype="Print Consumption", observed_at=now_datetime(),
                            spool=f'{spool["name"]} · {spool["vendor"]} (#{spool["id"]})',
                            grams=grams, suggestions=_suggestions(spool, rows))).insert(
                                ignore_permissions=True)
    new_state = dict(url=config["url"], active=current)
    if new_state != state:
        frappe.db.set_single_value(SETTINGS, "octoprint_state", json.dumps(new_state))
    return len(changes)
