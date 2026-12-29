import dataclasses
import json

import requests

from utils import _root_path


def parse_names(data) -> dict[int, str]:
    """Map Id -> Name from a SchaleDB payload (dict or list), any language."""
    if not isinstance(data, (dict, list)):
        raise TypeError("Expected JSON object or array")

    entries = data.values() if isinstance(data, dict) else data
    names: dict[int, str] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        name = entry.get("Name")
        if not isinstance(name, str) or not name:
            continue
        try:
            entry_id = int(entry["Id"])
        except (KeyError, TypeError, ValueError):
            continue
        names[entry_id] = name

    if not names:
        raise ValueError("No valid names found")
    return names


def fetch_names(url: str) -> dict[int, str]:
    response = requests.get(url, timeout=30)
    response.raise_for_status()
    return parse_names(response.json())


def load_existing_names(output_file: str, field: str) -> dict[int, str]:
    """Names already saved in a previous output file, e.g. {id: name_jp}."""
    try:
        data = json.loads(_root_path(output_file).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, (dict, list)):
        return {}
    entries = data.values() if isinstance(data, dict) else data
    names: dict[int, str] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        name = entry.get(field)
        if not isinstance(name, str) or not name:
            continue
        try:
            names[int(entry.get("id", entry.get("Id")))] = name
        except (TypeError, ValueError):
            continue
    return names


def merge_names(processed: list, names: dict[int, str], field: str) -> list:
    """Set `field` (name_jp/name_cn) on each entry whose id has a match."""
    return [
        (
            dataclasses.replace(entry, **{field: names[entry.id]})
            if entry.id in names
            else entry
        )
        for entry in processed
    ]
