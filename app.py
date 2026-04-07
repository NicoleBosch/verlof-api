"""
Admono Makelaars — Verlof API
==============================
Kleine Flask-webservice die Verlofaanvragen uit Notion uitleest en als JSON
teruggeeft voor gebruik in het werkrooster (GitHub Pages).

Endpoints:
  GET /               → healthcheck
  GET /verlof         → lijst met alle goedgekeurde + aangevraagde verlofposten
  GET /verlof?all=1   → idem, inclusief afgekeurde

Vereist env var: NOTION_TOKEN
Optioneel env var: PORT (default 8080)
"""

import os
import logging
from datetime import datetime

import requests
from flask import Flask, jsonify, request
from flask_cors import CORS

# ============================================================
# CONFIGURATIE
# ============================================================

NOTION_TOKEN = os.environ.get("NOTION_TOKEN")
NOTION_VERSION = "2022-06-28"
BASE_URL = "https://api.notion.com/v1"

# Verlofaanvragen database (zie reference_notion_dbs.md)
DB_VERLOFAANVRAGEN = "1ab684c74cac80bf92d1e9f8f8b26e17"

# Mapping van Notion "Medewerker naam" → werkrooster `short` naam
NAME_MAP = {
    "Manon Lemstra - Lans": "Manon",
    "Gerben": "Gerben",
    "Henriëtte": "Henriëtte",
    "Hester van Laar": "Hester",
    "Kyra Willems": "Kyra",
    "Ellen van der Meulen Bosma": "Ellen",
    "Maurits": "Maurits",
    "Monika van Dam": "Monika",
    "Sjantien van Ommen": "Sjantien",
    "Lars de Vries": "Lars",
    "Alexander": "Alexander",
    "Bedrijfssluiting": "Bedrijfssluiting",
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("verlof_api")

app = Flask(__name__)
CORS(app)  # sta fetch vanaf GitHub Pages toe


# ============================================================
# NOTION HELPERS
# ============================================================

def notion_headers():
    return {
        "Authorization": f"Bearer {NOTION_TOKEN}",
        "Notion-Version": NOTION_VERSION,
        "Content-Type": "application/json",
    }


def query_database(database_id, filter_body=None):
    """Paginated query. Returns all results as list of pages."""
    url = f"{BASE_URL}/databases/{database_id}/query"
    results = []
    payload = {"page_size": 100}
    if filter_body:
        payload["filter"] = filter_body

    while True:
        r = requests.post(url, headers=notion_headers(), json=payload, timeout=30)
        if r.status_code != 200:
            log.error("Notion query failed: %s %s", r.status_code, r.text)
            r.raise_for_status()
        data = r.json()
        results.extend(data.get("results", []))
        if not data.get("has_more"):
            break
        payload["start_cursor"] = data.get("next_cursor")

    return results


def get_prop(page, name):
    return page.get("properties", {}).get(name, {})


def select_value(prop):
    v = prop.get("select")
    return v.get("name") if v else None


def date_value(prop):
    d = prop.get("date") or {}
    return d.get("start"), d.get("end")


def number_value(prop):
    return prop.get("number")


def text_value(prop):
    rt = prop.get("rich_text") or []
    return "".join(t.get("plain_text", "") for t in rt)


# ============================================================
# TRANSFORMATIE
# ============================================================

def page_to_verlof(page):
    props = page.get("properties", {})

    naam_raw = select_value(props.get("Medewerker naam", {}))
    medewerker = NAME_MAP.get(naam_raw, naam_raw)

    start, eind = date_value(props.get("Start datum", {}))
    eind2start, eind2end = date_value(props.get("Eind datum", {}))
    # Notion: "Start datum" is meestal enkel start, "Eind datum" is enkel start.
    einddatum = eind2start or eind or start

    verloftype = select_value(props.get("Verloftype", {})) or "Verlof"
    status = select_value(props.get("Status", {}))
    kantoor = select_value(props.get("Kantoor", {}))
    toelichting = text_value(props.get("Toelichting", {}))
    aantal = number_value(props.get("Aantal dagen", {}))

    return {
        "id": page.get("id"),
        "medewerker": medewerker,
        "medewerker_volledig": naam_raw,
        "start": start,
        "eind": einddatum,
        "type": verloftype,
        "status": status,
        "kantoor": kantoor,
        "toelichting": toelichting,
        "aantal_dagen": aantal,
    }


# ============================================================
# ROUTES
# ============================================================

@app.route("/")
def root():
    return jsonify({
        "service": "verlof-api",
        "status": "ok",
        "time": datetime.utcnow().isoformat() + "Z",
        "notion_configured": bool(NOTION_TOKEN),
    })


@app.route("/verlof")
def verlof():
    if not NOTION_TOKEN:
        return jsonify({"error": "NOTION_TOKEN niet ingesteld"}), 500

    include_all = request.args.get("all") in ("1", "true", "yes")

    # Alleen goedgekeurd + aangevraagd meenemen, tenzij ?all=1
    filter_body = None
    if not include_all:
        filter_body = {
            "or": [
                {"property": "Status", "select": {"equals": "Goedgekeurd"}},
                {"property": "Status", "select": {"equals": "Aangevraagd"}},
            ]
        }

    try:
        pages = query_database(DB_VERLOFAANVRAGEN, filter_body=filter_body)
    except Exception as e:
        log.exception("Kon Verlofaanvragen niet ophalen")
        return jsonify({"error": str(e)}), 502

    items = [page_to_verlof(p) for p in pages]
    # Filter alleen records met start + medewerker
    items = [i for i in items if i["start"] and i["medewerker"]]
    # Sorteer op startdatum
    items.sort(key=lambda x: x["start"])

    return jsonify({
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "count": len(items),
        "verlof": items,
    })


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
