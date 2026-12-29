"""One home for everything about each type of data.

Adding a type means adding one entry here. If an entry is missing a
piece, importing this module fails with a clear message instead of
that piece being silently skipped later.
"""

from collections.abc import Callable
from dataclasses import dataclass

from parsers import (
    parse_currency,
    parse_equipment,
    parse_item,
    parse_student,
    should_include_item,
)

IMAGE_KINDS = {"icon", "student", "none"}


@dataclass(frozen=True)
class Dataset:
    name: str
    filename: str
    output: str
    parser: Callable
    include: Callable | None = None  # extra filter, e.g. items only
    apply_localization: bool = (
        False  # student only: translate fields via localization.py
    )
    images: str = "none"  # "icon", "student", or "none"


DATASETS: dict[str, Dataset] = {
    "item": Dataset(
        name="item",
        filename="items.min.json",
        output="data/items.json",
        parser=parse_item,
        include=should_include_item,
        images="icon",
    ),
    "student": Dataset(
        name="student",
        filename="students.min.json",
        output="data/students.json",
        parser=parse_student,
        apply_localization=True,
        images="student",
    ),
    "equipment": Dataset(
        name="equipment",
        filename="equipment.min.json",
        output="data/equipment.json",
        parser=parse_equipment,
        images="icon",
    ),
    "currency": Dataset(
        name="currency",
        filename="currency.min.json",
        output="data/currency.json",
        parser=parse_currency,
        images="none",
    ),
}


def _validate(datasets: dict[str, Dataset]) -> None:
    outputs = set()
    for key, dataset in datasets.items():
        problems = []
        if dataset.name != key:
            problems.append(f"registered as {key!r} but name is {dataset.name!r}")
        if not dataset.filename:
            problems.append("missing filename")
        if not dataset.output:
            problems.append("missing output file")
        if not callable(dataset.parser):
            problems.append("missing parser")
        if dataset.include is not None and not callable(dataset.include):
            problems.append("include filter is not callable")
        if dataset.images not in IMAGE_KINDS:
            problems.append(
                f"images must be one of {sorted(IMAGE_KINDS)}, got {dataset.images!r}"
            )
        if dataset.output in outputs:
            problems.append(
                f"output file {dataset.output!r} already used by another type"
            )
        outputs.add(dataset.output)
        if problems:
            raise ValueError(
                f"Dataset {key!r} is not fully set up: {'; '.join(problems)}"
            )


_validate(DATASETS)
