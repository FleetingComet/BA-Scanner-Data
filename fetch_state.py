"""Remember what SchaleDB last sent, so unchanged files aren't re-downloaded."""

import json

import requests

from utils import _root_path, write_json_if_changed

STATE_FILE = "data/fetch_state.json"


def load_state(path: str = STATE_FILE) -> dict:
    try:
        data = json.loads(_root_path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state: dict, path: str = STATE_FILE) -> None:
    write_json_if_changed(path, state)


def conditional_get(url: str, entry: dict):
    """GET url, asking first if it changed. Returns (response|None, new entry).

    None means the server said 304 Not Modified — nothing new to download.
    If the server sends no ETag/Last-Modified, this is a plain full GET.
    """
    headers = {}
    if entry.get("etag"):
        headers["If-None-Match"] = entry["etag"]
    if entry.get("last_modified"):
        headers["If-Modified-Since"] = entry["last_modified"]

    response = requests.get(url, headers=headers, timeout=30)
    if response.status_code == 304:
        return None, entry
    response.raise_for_status()

    new_entry = {}
    if response.headers.get("ETag"):
        new_entry["etag"] = response.headers["ETag"]
    if response.headers.get("Last-Modified"):
        new_entry["last_modified"] = response.headers["Last-Modified"]
    return response, new_entry
