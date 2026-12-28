"""Collect Filament Manager counter changes for review, without posting stock."""
import json
import math
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import frappe
import requests
from frappe.utils import now_datetime

from .filament import inventory_overview

SETTINGS = "Nippey Print Settings"


def _get(config, endpoint):
    return _request(config, "/plugin/filamentmanager/" + endpoint)[endpoint]


def _request(config, path):
    url = config["url"].rstrip("/") + path
    with requests.get(url, headers={"X-Api-Key": config["api_key"]},
                      timeout=8, allow_redirects=False) as response:
        response.raise_for_status()
        return response.json()


def _snapshot(spool):
    profile = spool["profile"]
    used = float(spool["used"])
    if not math.isfinite(used) or used < 0:
        raise ValueError("Invalid filament counter")
    return dict(id=spool["id"], name=spool["name"], material=profile["material"],
                vendor=profile["vendor"], used=used)


def _words(text):
    return set(re.findall(r"\w+", (text or "").casefold()))


def profile_material(filename):
    # Printer, filament profile and layer height precede the model name.
    parts = (filename or "").replace("\\", "/").rsplit("/", 1)[-1].split("_")
    if len(parts) < 3:
        return None
    match = re.match(r"^(ASA|ABS|PLA|PETG)", parts[1], re.IGNORECASE)
    return match[1].upper() if match else None


def compatible_material(material, expected):
    if not expected:
        return True
    aliases = {"ASA", "ABS"}
    actual = (material or "").upper()
    return actual == expected or (actual in aliases and expected in aliases)


def _suggestions(spool, rows, filename=None):
    material = profile_material(filename)
    if not material:
        material = next((word.upper() for word in _words(spool["material"])
                         if word in {"asa", "abs", "pla", "petg"}), None)
    words = _words(spool["name"]) - _words(spool["material"])
    for group in ({"white", "weiß", "weiss"}, {"grey", "gray", "grau"},
                  {"red", "rot"}, {"black", "schwarz"}, {"anthracite", "anthrazit"}):
        if words & group:
            words |= group
    candidates = []
    for row in rows:
        if row["qty"] <= 0 or not compatible_material(row["material"], material):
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


def _duration(seconds):
    hours, seconds = divmod(abs(seconds), 3600)
    minutes, seconds = divmod(seconds, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}"


def _grams(value):
    return f"{value:.2f}".replace(".", ",") + " g"


def comparison(filename, duration, grams):
    match = re.search(
        r"(?:^|[_ -])(?:(\d+)h(\d{1,2})m?|(\d+)m)_(\d+(?:[.,]\d+)?)g\.gcode$",
        filename, re.IGNORECASE,
    )
    if not match:
        return ""
    hours, minutes, only_minutes, weight = match.groups()
    planned_grams = float(weight.replace(",", "."))
    diff = grams - planned_grams
    sign = "+" if diff > 0 else ""
    lines = []
    if duration is not None and int(minutes or 0) < 60:
        planned = (int(hours or 0) * 60 + int(minutes or only_minutes)) * 60
        delta = int(duration) - planned
        sign_time = "+" if delta > 0 else "-" if delta < 0 else ""
        lines.append(f"Druckzeit: Soll {_duration(planned)} · Ist {_duration(int(duration))}"
                     f" · Abweichung {sign_time}{_duration(delta)}")
    lines.append(f"Verbrauch: Soll {_grams(planned_grams)} · Ist {_grams(grams)}"
                 f" · Abweichung {sign}{_grams(diff)}")
    return "\n".join(lines)


def _history(config, cursor):
    jobs = []
    offset = 0
    while True:
        page = _request(config, "/plugin/PrintJobHistory/loadPrintJobHistoryByQuery"
                        f"?from={offset}&to=30&sortColumn=printStartDateTime&sortOrder=desc&filterName=all")
        batch = page["allPrintJobs"]
        if not batch:
            break
        jobs.extend(job for job in batch if job["databaseId"] > (cursor or 0))
        offset += len(batch)
        if not cursor or min(j["databaseId"] for j in batch) <= cursor or offset >= page["totalItemCount"]:
            break
    return sorted(jobs, key=lambda job: job["databaseId"])


def _identity(spool):
    return spool["name"], spool["vendor"], spool["material"]


def _job_spool(job):
    total = job["filamentModels"]["total"]
    return dict(name=total["spoolName"], vendor=total["vendor"], material=total["material"])


def _records(changes, jobs):
    # Only use a filename if the recorded jobs explain the complete counter increase.
    grouped = defaultdict(list)
    for job in jobs:
        total = job.get("filamentModels", {}).get("total", {})
        if total.get("usedWeight") and float(total["usedWeight"]) > 0:
            grouped[_identity(_job_spool(job))].append(job)
    for spool, grams in changes:
        matches = grouped.pop(_identity(spool), [])
        weights = [float(job["filamentModels"]["total"]["usedWeight"]) for job in matches]
        if matches and abs(sum(weights) - grams) <= 0.005 * len(matches) + 0.001:
            for job, weight in zip(matches, weights):
                filename = job["fileName"]
                yield spool, dict(
                    print_job_id=str(job["databaseId"]), gcode_file=filename, grams=weight,
                    observed_at=datetime.strptime(job["printEndDateTimeFormatted"], "%d.%m.%Y %H:%M"),
                    comparison=comparison(filename, job.get("duration"), weight),
                )
        else:
            yield spool, dict(grams=grams, observed_at=now_datetime())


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
    same_printer = state.get("url") == config["url"]
    cursor = state.get("last_job") if same_printer else None
    pending = state.get("pending", []) if same_printer else []
    new_state = dict(url=config["url"], active=current, last_job=cursor)
    if changes or pending or cursor is None:
        # The history plugin may finish writing after the counter has changed.
        # Wait one poll, keeping the previous history cursor until the batch is resolved.
        if changes and not pending:
            new_state["pending"] = changes
            records = []
        else:
            combined = {}
            for spool, grams in pending + changes:
                key = (spool["id"], _identity(spool))
                combined[key] = (spool, round(combined.get(key, (None, 0))[1] + grams, 3))
            try:
                jobs = _history(config, cursor)
            except (requests.RequestException, KeyError, ValueError):
                jobs = []
            if jobs:
                new_state["last_job"] = jobs[-1]["databaseId"]
            records = list(_records(combined.values(), jobs if cursor else []))
    else:
        records = []
    rows = inventory_overview()["rows"] if records else []
    for spool, fields in records:
        frappe.get_doc(dict(doctype="Print Consumption",
                            spool=f'{spool["name"]} · {spool["vendor"]} (#{spool["id"]})',
                            suggestions=_suggestions(spool, rows, fields.get("gcode_file")), **fields)).insert(
                                ignore_permissions=True)
    if new_state != state:
        frappe.db.set_single_value(SETTINGS, "octoprint_state", json.dumps(new_state))
    return len(records)
