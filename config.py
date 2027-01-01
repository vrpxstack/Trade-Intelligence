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

SQLITE_EXTENSIONS = {".db", ".sqlite", ".sqlite3"}


def load_database_location():
    global DATABASE_DIR, DATABASE_PATH
    if not SETTINGS_FILE.exists():
        DATABASE_DIR = DATABASE_PATH = None
        return None
    try:
        settings = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        if settings.get("database_file"):
            db_file = Path(settings["database_file"]).expanduser()
            if not db_file.is_absolute():
                raise ValueError("Saved database file must be an absolute path.")
            DATABASE_DIR = db_file.parent
            DATABASE_PATH = db_file
            return DATABASE_DIR
        folder = Path(settings["database_folder"]).expanduser()
        if not folder.is_absolute():
            raise ValueError("Saved database folder must be an absolute path.")
        DATABASE_DIR = folder
        DATABASE_PATH = folder / "export_intelligence.db"
        return DATABASE_DIR
    except (OSError, ValueError, KeyError, json.JSONDecodeError):
        DATABASE_DIR = DATABASE_PATH = None
        return None

def set_database_location(location: str):
    """Configure either a folder (creates export_intelligence.db) or an exact .sqlite3/.db file."""
    global DATABASE_DIR, DATABASE_PATH
    selected = Path(location.strip().strip('"')).expanduser()
    if not selected.is_absolute():
        raise ValueError("Please enter an absolute folder or database file path.")
    is_db_file = selected.suffix.lower() in SQLITE_EXTENSIONS
    target_dir = selected.parent if is_db_file else selected
    target_path = selected if is_db_file else (selected / "export_intelligence.db")
    resolved_dir = target_dir.resolve()
    project_root = PROJECT_DIR.resolve()
    try:
        resolved_dir.relative_to(project_root)
        inside_repo = True
    except ValueError:
        inside_repo = False
    if inside_repo:
        raise ValueError(
            "Database folder must be outside the application/repository folder "
            f"({project_root}). Choose a separate folder."
        )
    target_dir.mkdir(parents=True, exist_ok=True)
    # Confirm that the selected location is writable before saving it.
    probe = target_dir / ".export_intelligence_write_test"
    probe.write_text("ok", encoding="utf-8")
    probe.unlink()
    SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
    payload = (
        {"database_file": str(target_path), "database_folder": str(target_dir)}
        if is_db_file
        else {"database_folder": str(target_dir)}
    )
    SETTINGS_FILE.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    DATABASE_DIR = target_dir
    DATABASE_PATH = target_path
    return DATABASE_PATH

load_database_location()
