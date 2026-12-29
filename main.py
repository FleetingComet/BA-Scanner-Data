import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

from constant import (
    CN_DATA_BASE,
    DEFAULT_DATA_BASE,
    JP_DATA_BASE,
    LOCALIZATION_CONFIG,
    STUDENT_TRANSLATION_FIELDS,
)
from datasets import DATASETS, Dataset
from fetch_state import STATE_FILE, conditional_get, load_state, save_state
from image_download import download_images
from localization import fetch_localization, load_localization, translate_data
from schale_names import load_existing_names, merge_names, parse_names
from utils import _root_path, write_json_if_changed


def process_json(data: dict | list, dataset) -> list:
    if not isinstance(data, (dict, list)):
        raise TypeError(f"Expected JSON object or array for {dataset.name}")

    items_iterator = data.values() if isinstance(data, dict) else data
    processed = []

    for item in items_iterator:
        try:
            if not isinstance(item, dict):
                raise TypeError("Entry must be a JSON object")

            if dataset.include is not None and not dataset.include(item):
                continue

            processed.append(dataset.parser(item))
        except (KeyError, ValueError, TypeError) as exc:
            print(f"[{dataset.name}] Skipping entry: {exc}")

    if not processed:
        raise ValueError(f"No valid {dataset.name} entries; existing output preserved")
    return processed


def fetch_and_process(
    dataset: Dataset,
    url: str,
    output_file: str,
    translations: dict | None = None,
    jp_url: str | None = None,
    cn_url: str | None = None,
    state_file: str = STATE_FILE,
) -> bool:
    try:
        state = load_state(state_file)
        pending = dict(state)
        output_exists = _root_path(output_file).is_file()

        en_entry = state.get(url, {})
        localization_hash = None
        if dataset.apply_localization and translations:
            localization_hash = hashlib.sha256(
                json.dumps(translations, sort_keys=True, ensure_ascii=False).encode(
                    "utf-8"
                )
            ).hexdigest()
            if localization_hash != state.get("__localization__", {}).get("sha256"):
                en_entry = {}  # translations changed: refetch EN and rebuild
        response, en_new_entry = conditional_get(url, en_entry)
        if response is None and output_exists:
            print(f"[{dataset.name}] EN unchanged, skipping JP/CN")
            return True
        if response is None:  # unchanged upstream but output file is missing
            response, en_new_entry = conditional_get(url, {})

        fingerprint_input = response.content or b""
        if dataset.apply_localization and translations:
            fingerprint_input += json.dumps(
                translations, sort_keys=True, ensure_ascii=False
            ).encode("utf-8")
        fingerprint = hashlib.sha256(fingerprint_input).hexdigest()
        pending[url] = {**en_new_entry, "sha256": fingerprint}
        if localization_hash:
            pending["__localization__"] = {"sha256": localization_hash}
        if output_exists and en_entry.get("sha256") == fingerprint:
            print(f"[{dataset.name}] EN content unchanged, skipping JP/CN")
            save_state(pending, state_file)
            return True

        processed = process_json(response.json(), dataset)

        def resolve_names(names_url: str, field: str, label: str) -> dict:
            entry = state.get(names_url, {})
            names_response, new_entry = conditional_get(names_url, entry)
            if names_response is None:
                existing = load_existing_names(output_file, field)
                if existing:
                    print(f"[{dataset.name}] {label} unchanged, reusing saved names")
                    return existing
                names_response, new_entry = conditional_get(names_url, {})
            pending[names_url] = new_entry
            return parse_names(names_response.json())

        for names_url, field, label in (
            (jp_url, "name_jp", "JP"),
            (cn_url, "name_cn", "CN"),
        ):
            if not names_url:
                continue
            names = resolve_names(names_url, field, label)
            processed = merge_names(processed, names, field)
            matched = sum(getattr(entry, field) is not None for entry in processed)
            print(f"[{dataset.name}] Merged {matched}/{len(processed)} {label} names")

        if translations:
            processed = translate_data(processed, dataset, translations)
        changed = write_json_if_changed(output_file, processed)
        save_state(pending, state_file)
    except (requests.RequestException, ValueError, OSError) as exc:
        print(f"[{dataset.name}] Failed: {exc}")
        return False
    print(
        f"[{dataset.name}] {len(processed)} entries -> {output_file}"
        f"{' (unchanged)' if not changed else ''}"
    )
    return True


def main():
    parser = argparse.ArgumentParser(description="Process SchaleDB data")
    parser.add_argument(
        "-t",
        "--type",
        choices=list(DATASETS.keys()),
        help="Only process one dataset, Type of data to process. Leave empty to process all default types.",
    )
    parser.add_argument("-u", "--url", help="Override fetch URL.")
    parser.add_argument("-o", "--output", help="Override output JSON filepath.")
    parser.add_argument(
        "-l",
        "--update-localization",
        action="store_true",
        help="Download and update the local localization file.",
    )
    parser.add_argument(
        "--no-translate",
        action="store_true",
        help="Skip translation even if localization file exists.",
    )
    parser.add_argument(
        "--skip-images",
        action="store_true",
        help="Skip SchaleDB image asset downloads.",
    )
    args = parser.parse_args()

    if args.update_localization:
        url = f"{DEFAULT_DATA_BASE}/{LOCALIZATION_CONFIG['filename']}"
        translations = fetch_localization(url, LOCALIZATION_CONFIG["output"])

    translations = {} if args.no_translate else load_localization()

    if translations:
        available_fields = set(translations.keys())
        missing_fields = STUDENT_TRANSLATION_FIELDS - available_fields
        print(f"[localization] Loaded {len(translations)} fields")
        if missing_fields:
            print(f"[localization] Missing fields: {', '.join(missing_fields)}")
        else:
            print("[localization] No translations available - skipping")

    if args.type:
        dataset = DATASETS[args.type]
        output = args.output or dataset.output
        url = args.url or f"{DEFAULT_DATA_BASE}/{dataset.filename}"
        if not fetch_and_process(
            dataset,
            url,
            output,
            translations,
            jp_url=f"{JP_DATA_BASE}/{dataset.filename}",
            cn_url=f"{CN_DATA_BASE}/{dataset.filename}",
        ):
            return 1
        # With a custom output path, the image downloader cannot know where to read it.
        if not args.skip_images and not args.output and not download_images(args.type):
            return 1
        return 0

    print("Running batch update for all datasets concurrently...")
    # One download at a time: be gentle with SchaleDB, and it keeps the
    # shared fetch-state file safe from concurrent writes.
    with ThreadPoolExecutor(max_workers=1) as executor:
        tasks = {
            executor.submit(
                fetch_and_process,
                dataset,
                f"{DEFAULT_DATA_BASE}/{dataset.filename}",
                dataset.output,
                translations,
                jp_url=f"{JP_DATA_BASE}/{dataset.filename}",
                cn_url=f"{CN_DATA_BASE}/{dataset.filename}",
            ): dataset.name
            for dataset in DATASETS.values()
        }

        results = {tasks[future]: future.result() for future in as_completed(tasks)}

    if not all(results.values()):
        print("[main] One or more datasets failed; skipping image downloads")
        return 1

    if not args.skip_images and not download_images():
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
