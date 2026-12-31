from pathlib import Path
import json
import os

PROJECT_DIR = Path(__file__).resolve().parent
SOURCE_TYPES = {
    "SAP Item-wise Sales": "sap_item_sales",
    "SAP Export Sales": "sap_export_sales",
    "EDIS Shipping Bills": "edis_shipping_bills",
    "IRM Report": "irm_report",
    "Utilization Report": "utilization_report",
}

def _settings_dir() -> Path:
    """Keep machine-specific database location outside the public repository."""
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "ExportIntelligence"

SETTINGS_DIR = _settings_dir()
SETTINGS_FILE = SETTINGS_DIR / "settings.json"
DATABASE_DIR = None
DATABASE_PATH = None

def load_database_location():
    global DATABASE_DIR, DATABASE_PATH
    if not SETTINGS_FILE.exists():
        DATABASE_DIR = DATABASE_PATH = None
        return None
    try:
        settings = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        folder = Path(settings["database_folder"]).expanduser()
        if not folder.is_absolute():
            raise ValueError("Saved database folder must be an absolute path.")
        DATABASE_DIR = folder
        DATABASE_PATH = folder / "export_intelligence.db"
        return DATABASE_DIR
    except (OSError, ValueError, KeyError, json.JSONDecodeError):
        DATABASE_DIR = DATABASE_PATH = None
        return None

def set_database_location(folder: str):
    global DATABASE_DIR, DATABASE_PATH
    selected = Path(folder.strip().strip('"')).expanduser()
    if not selected.is_absolute():
        raise ValueError("Please enter an absolute folder path.")
    resolved = selected.resolve()
    project_root = PROJECT_DIR.resolve()
    try:
        resolved.relative_to(project_root)
        inside_repo = True
    except ValueError:
        inside_repo = False
    if inside_repo:
        raise ValueError(
            "Database folder must be outside the application/repository folder "
            f"({project_root}). Choose a separate folder."
        )
    selected.mkdir(parents=True, exist_ok=True)
    # Confirm that the selected location is writable before saving it.
    probe = selected / ".export_intelligence_write_test"
    probe.write_text("ok", encoding="utf-8")
    probe.unlink()
    SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(
        json.dumps({"database_folder": str(selected)}, indent=2),
        encoding="utf-8",
    )
    DATABASE_DIR = selected
    DATABASE_PATH = selected / "export_intelligence.db"
    return DATABASE_PATH

load_database_location()
