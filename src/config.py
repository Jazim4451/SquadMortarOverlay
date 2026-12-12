# config.py
import json
import os
import shutil
import sys
from pathlib import Path

VERSION = "2.4.2"

DEFAULT_CONFIG = {
    "hotkey": "!",
    "coordinates_x": 700,
    "coordinates_y": 5,
    "font_size": 17,
    "coordinates_visible": True,
    "high_quality": False,
    "map_coordinates": {
        "top": 0,
        "left": 0,
        "bottom": 0,
        "right": 0
    }
}


def _get_config_directory():
    """Return a stable, writable per-user configuration directory."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        base = Path(appdata)
    else:
        base = Path.home() / "AppData" / "Roaming"
    return base / "SquadMortarOverlay" / "config"


CONFIG_DIR = _get_config_directory()
CONFIG_FILE_PATH = CONFIG_DIR / "config.json"


def _legacy_config_paths():
    """Locations used by older builds that stored config relative to CWD."""
    candidates = [
        Path.cwd() / "config" / "config.json",
    ]
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "config" / "config.json")
    else:
        candidates.append(Path(__file__).resolve().parent.parent / "config" / "config.json")
    # Keep order and remove duplicates.
    result = []
    for path in candidates:
        if path != CONFIG_FILE_PATH and path not in result:
            result.append(path)
    return result


def ensure_config_directory():
    """Create the user config directory and migrate an old config if present."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_FILE_PATH.exists():
        for old_path in _legacy_config_paths():
            if old_path.is_file():
                try:
                    shutil.copy2(old_path, CONFIG_FILE_PATH)
                    break
                except OSError:
                    # Fall back to defaults if an old config cannot be copied.
                    pass


def create_default_config():
    """Create a default configuration file if it does not exist."""
    ensure_config_directory()
    if not CONFIG_FILE_PATH.exists():
        CONFIG_FILE_PATH.write_text(
            json.dumps(DEFAULT_CONFIG, indent=4),
            encoding="utf-8"
        )


def _read_config_file():
    ensure_config_directory()
    create_default_config()
    try:
        with CONFIG_FILE_PATH.open("r", encoding="utf-8") as config_file:
            data = json.load(config_file)
        if not isinstance(data, dict):
            raise ValueError("Configuration root must be a JSON object")
        return data
    except (json.JSONDecodeError, OSError, ValueError):
        # Preserve a damaged file for troubleshooting, then restore defaults.
        try:
            if CONFIG_FILE_PATH.exists():
                backup = CONFIG_FILE_PATH.with_suffix(".json.broken")
                shutil.copy2(CONFIG_FILE_PATH, backup)
        except OSError:
            pass
        create_default_config()
        return dict(DEFAULT_CONFIG)


def _write_config_file(data):
    ensure_config_directory()
    temp_path = CONFIG_FILE_PATH.with_suffix(".json.tmp")
    with temp_path.open("w", encoding="utf-8") as config_file:
        json.dump(data, config_file, indent=4)
    temp_path.replace(CONFIG_FILE_PATH)


def save_map_coordinates(coordinates):
    """Save selected minimap coordinates."""
    existing_config = _read_config_file()
    existing_config["map_coordinates"] = coordinates
    _write_config_file(existing_config)


def get_map_coordinates():
    """Get selected minimap coordinates."""
    config_data = _read_config_file()
    return config_data.get("map_coordinates", DEFAULT_CONFIG["map_coordinates"])


def read_config(key):
    """Read one configuration value."""
    config_data = _read_config_file()
    return config_data.get(key, DEFAULT_CONFIG.get(key))


def save_config(key, value):
    """Save one configuration value."""
    existing_config = _read_config_file()
    existing_config[key] = value
    _write_config_file(existing_config)


def load_config():
    """Load the application settings, creating defaults on first launch."""
    config_data = _read_config_file()
    return {
        "hotkey": config_data.get("hotkey", DEFAULT_CONFIG["hotkey"]),
        "coordinates_x": config_data.get("coordinates_x", DEFAULT_CONFIG["coordinates_x"]),
        "coordinates_y": config_data.get("coordinates_y", DEFAULT_CONFIG["coordinates_y"]),
        "font_size": config_data.get("font_size", DEFAULT_CONFIG["font_size"]),
        "coordinates_visible": config_data.get("coordinates_visible", DEFAULT_CONFIG["coordinates_visible"]),
        "high_quality": config_data.get("high_quality", DEFAULT_CONFIG["high_quality"]),
    }


def get_icon_path():
    """Return the bundled application icon path."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        base_path = Path(sys._MEIPASS)
    else:
        base_path = Path(__file__).resolve().parent
    return str(base_path / "favicon.ico")
