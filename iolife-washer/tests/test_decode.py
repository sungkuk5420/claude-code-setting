"""Decode real captured 0xDB cycles and check against what the app actually showed.

The drying-cycle fixture (from the protocol repo's data/, CC-BY-4.0) has an `app_state` column
recorded by watching the real IoLIFE app, so it is genuine ground truth: the decoder is checked
against the app, not against itself. The wash-cycle fixture's `state` column is itself the
byte-19 decode (the app was not watched for every row), so it is used only as a light
structural check, never as ground truth. Everything runs offline against fixed bytes — no
cloud, no network, no clock.
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from iolife.db import decode

FIX = Path(__file__).parent / "fixtures"


def _rows(name: str, *cols: str) -> list[tuple[str, ...]]:
    with (FIX / name).open(encoding="utf-8") as f:
        return [tuple(r[c].strip() for c in cols) for r in csv.DictReader(f)]


def _expected_state(app_state: str) -> str | None:
    """Map a watched app label (with its Japanese/English notes) to the state the decoder must
    report. Returns None for a label we have not mapped, so that row is skipped, not failed."""
    s = app_state.lower()
    # Composite labels exist, e.g. "finished, soft keep (ソフトキープ中)" when drying has ended but
    # the anti-crease tumble is still on. byte 19 decodes that to soft_keep, so soft_keep wins
    # whenever it appears, before the plain "finished"/"drying" prefixes.
    if "soft keep" in s:
        return "soft_keep"
    if s.startswith("drying"):
        return "drying"
    if s.startswith("finished"):  # includes "finished after unlock"
        return "finished"
    return None


DRY_ROWS = _rows("drying_cycle_2026-12-28.csv", "app_state", "body_hex")
WASH_ROWS = _rows("wash_cycle_2026-12-29.csv", "state", "body_hex")


@pytest.mark.parametrize("app_state,body_hex", DRY_ROWS)
def test_decoder_matches_what_the_app_showed(app_state: str, body_hex: str) -> None:
    expected = _expected_state(app_state)
    if expected is None:
        pytest.skip(f"unmapped app label: {app_state!r}")
    assert decode(bytes.fromhex(body_hex)).state == expected


def test_ground_truth_covers_the_whole_drying_capture() -> None:
    # Every row in the drying capture carries a label we can check (no silent gaps).
    assert all(_expected_state(a) is not None for a, _ in DRY_ROWS)
    mapped = {_expected_state(a) for a, _ in DRY_ROWS}
    assert mapped == {"drying", "soft_keep", "finished"}


@pytest.mark.parametrize("state,body_hex", WASH_ROWS)
def test_wash_rows_decode_to_a_known_state(state: str, body_hex: str) -> None:
    # Structural only (the `state` column is the decoder's own output): a real 47-byte body
    # must decode to a named state, never "other", with a sane or unknown remaining time.
    s = decode(bytes.fromhex(body_hex))
    assert s.state != "other"
    assert s.remaining_s is None or 0 <= s.remaining_s <= 24 * 3600
