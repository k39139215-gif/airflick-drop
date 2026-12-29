import csv
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scripts.benchmark import FIELDS


def test_benchmark_csv_headers_are_unique_case_insensitively():
    normalized = [field.casefold() for field in FIELDS]
    assert len(normalized) == len(set(normalized))


def test_checked_in_benchmark_csv_matches_current_schema():
    results = Path(__file__).resolve().parents[1] / "benchmark_results.csv"
    with results.open(newline="", encoding="utf-8") as source:
        reader = csv.DictReader(source)
        assert reader.fieldnames == FIELDS
        rows = list(reader)
    assert rows
    assert rows[-1]["verified"].lower() == "true"
