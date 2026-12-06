"""Build source-matched retrieval pools without changing their source exports."""
from collections import Counter
from pathlib import Path

from audit_adaption import root_frame
from common import read_rows, write_rows

OUTPUTS = {
    "E1": Path("data/pool_e1.jsonl"),
    "E2": Path("data/pool_e2.jsonl"),
    "F": Path("data/pool_f.jsonl"),
    "G": Path("data/pool_g.jsonl"),
}


def index_rows(rows, label):
    """Index one source set and reject duplicate or missing scene identifiers."""
    indexed = {}
    for row in rows:
        scene_id = row.get("scene_id")
        if not scene_id or scene_id in indexed:
            raise ValueError(f"{label} has a missing or duplicate scene_id")
        indexed[scene_id] = row
    return indexed


def build_adapted_pool(seed_rows, adapted_rows):
    """Fill missing adapted IDs from the exact original source row."""
    seed = index_rows(seed_rows, "seed")
    adapted = index_rows(adapted_rows, "adapted rows")
    if not set(adapted) <= set(seed):
        raise ValueError("Adapted pool contains IDs outside the source seed")
    return [({**adapted[row["scene_id"]], "pool_origin": "adapted_verified"}
             if row["scene_id"] in adapted else {**row, "pool_origin": "original_fallback"})
            for row in seed.values()]


def build_fixed_pool(seed_rows, repaired_rows):
    """Validate the complete repair/fallback pool and bind repaired prompts to source intent."""
    seed = index_rows(seed_rows, "seed")
    repaired = index_rows(repaired_rows, "repaired pool")
    if set(repaired) != set(seed):
        raise ValueError("Repaired/fallback pool must contain every source ID exactly once")
    rows = []
    for scene_id, original in seed.items():
        row = {**repaired[scene_id]}
        origin = row.get("pool_origin")
        if origin not in {"adapted_verified", "adapted_repaired", "original_fallback"}:
            raise ValueError(f"Unexpected pool_origin for {scene_id}")
        if origin == "adapted_repaired":
            row["prompt"] = original["prompt"]
        rows.append(row)
    return rows


def build_fidelity_pool(seed_rows, pool_f_rows):
    """Fall back to source artwork for adapted SAgoge rows with changed frame or size."""
    seed = index_rows(seed_rows, "seed")
    pool_f = index_rows(pool_f_rows, "F pool")
    if set(pool_f) != set(seed):
        raise ValueError("Fidelity pool must contain every source ID exactly once")
    rows = []
    for scene_id, row in pool_f.items():
        original = seed[scene_id]
        is_sagoge = original.get("source") == "InternSVG/SAgoge" or scene_id.startswith("sagoge_")
        adapted = row.get("pool_origin") in {"adapted_verified", "adapted_repaired"}
        if is_sagoge and adapted and root_frame(original["completion"]) != root_frame(row["completion"]):
            rows.append({**original, "pool_origin": "original_fallback"})
        else:
            rows.append({**row})
    return rows


def main():
    for path in OUTPUTS.values():
        if path.exists():
            raise SystemExit(f"{path} exists; refusing to overwrite a pool")
    seed = list(read_rows("data/seed_original.jsonl"))
    e1 = build_adapted_pool(seed, read_rows("data/adapted_verified_v1fix.jsonl"))
    e2 = build_adapted_pool(seed, read_rows("data/adapted_verified_v2.jsonl"))
    pool_f = build_fixed_pool(seed, read_rows("data/adapted_repaired_fallback_v2.jsonl"))
    pool_g = build_fidelity_pool(seed, pool_f)
    for label, rows in (("E1", e1), ("E2", e2), ("F", pool_f), ("G", pool_g)):
        if len(rows) != len(seed) or len({row["scene_id"] for row in rows}) != len(seed):
            raise AssertionError(f"{label} pool failed the 1:1 source coverage check")
    for label, rows in (("E1", e1), ("E2", e2), ("F", pool_f), ("G", pool_g)):
        write_rows(OUTPUTS[label], rows)
        print(label, len(rows), dict(Counter(row["pool_origin"] for row in rows)), flush=True)


if __name__ == "__main__":
    main()
