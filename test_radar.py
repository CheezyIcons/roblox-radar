#!/usr/bin/env python3
"""Test suite for Undervisited Radar (main.py).

Verifies:
  1. Synthetic behavioral tests (sustained growth vs spike, flat games,
     25,000 visit cutoff boundary, no-breakout empty list, near-cutoff
     sustained grower ranked first, max-10 cap).
  2. Both I/O interfaces: stdin-to-stdout and make.fun program/v1 file mode
     (MAKEFUN_INPUT_DIR / MAKEFUN_OUTPUT_DIR), plus determinism.
  3. All 13 make.fun kit examples (ex1, p01-p12) graded by the kit's checker.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
MAIN_PY = os.path.join(ROOT, "main.py")
TESTS_DIR = os.path.join(ROOT, "tests")
DEFAULT_KIT = "/content/makefun-kit/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4-kit"
KIT_DIR = os.environ.get("MAKEFUN_KIT_DIR", DEFAULT_KIT)
PYTHON = sys.executable


def run_stdin(snapshot_bytes: bytes) -> tuple[bytes, float]:
    t0 = time.perf_counter()
    env = {k: v for k, v in os.environ.items() if k not in ("MAKEFUN_INPUT_DIR", "MAKEFUN_OUTPUT_DIR")}
    r = subprocess.run([PYTHON, MAIN_PY], input=snapshot_bytes, capture_output=True, env=env, check=True)
    return r.stdout, (time.perf_counter() - t0) * 1000.0


def run_kit_file_mode(case_id: str, snapshot_bytes: bytes) -> tuple[bytes, float]:
    tmp = tempfile.mkdtemp(prefix="radar_test_")
    try:
        in_dir = os.path.join(tmp, "input")
        out_dir = os.path.join(tmp, "output")
        os.makedirs(in_dir)
        os.makedirs(out_dir)
        with open(os.path.join(in_dir, f"{case_id}.in"), "wb") as f:
            f.write(snapshot_bytes)
        env = dict(os.environ)
        env["MAKEFUN_INPUT_DIR"] = in_dir
        env["MAKEFUN_OUTPUT_DIR"] = out_dir
        t0 = time.perf_counter()
        subprocess.run(
            [PYTHON, MAIN_PY],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            env=env,
            check=True,
        )
        dt = (time.perf_counter() - t0) * 1000.0
        with open(os.path.join(out_dir, f"{case_id}.out"), "rb") as f:
            return f.read(), dt
    finally:
        shutil.rmtree(tmp)


def validate_output(snapshot: dict, raw: bytes) -> list[str]:
    data = json.loads(raw.decode("utf-8"))
    assert isinstance(data, dict) and isinstance(data.get("ranked"), list), f"Bad JSON shape: {data}"
    ranked = data["ranked"]
    assert len(ranked) <= 10, f"More than 10 picks: {len(ranked)}"
    assert len(set(ranked)) == len(ranked), f"Duplicate picks: {ranked}"
    visits = {g["id"]: g["visits"] for g in snapshot["games"]}
    for gid in ranked:
        assert isinstance(gid, str), f"Non-string id: {gid!r}"
        assert gid in visits, f"Unknown game id: {gid}"
        assert visits[gid] < 25000, f"Ineligible game (>=25000 visits) picked: {gid} ({visits[gid]})"
    return ranked


def run_synthetic_tests() -> list[tuple[str, bool, str]]:
    results = []

    def check(name: str, filename: str, predicate):
        path = os.path.join(TESTS_DIR, filename)
        raw_in = open(path, "rb").read()
        snap = json.loads(raw_in.decode("utf-8"))
        try:
            out_stdin, ms1 = run_stdin(raw_in)
            out_file, ms2 = run_kit_file_mode(name, raw_in)
            out_repeat, _ = run_stdin(raw_in)
            assert out_stdin == out_file, f"stdin/file mismatch: {out_stdin!r} vs {out_file!r}"
            assert out_stdin == out_repeat, "non-deterministic output"
            ranked = validate_output(snap, out_stdin)
            ok, detail = predicate(ranked)
            results.append((name, ok, f"{detail} | ranked={ranked} ({ms1:.0f}ms stdin, {ms2:.0f}ms file)"))
        except Exception as e:
            results.append((name, False, f"ERROR: {e}"))

    # 1. Sustained growth ranks above single-day spikes
    def pred_spike(ranked: list[str]):
        if not ranked or ranked[0] != "g101":
            return False, f"expected g101 first, got {ranked}"
        for sp_id in ("g102", "g103"):
            if sp_id in ranked and ranked.index(sp_id) <= ranked.index("g101"):
                return False, f"spike {sp_id} not below sustained g101"
        return True, "sustained g101 ranked #1 above single-day spikes"

    check("sustained_vs_spike", "sustained_vs_spike.json", pred_spike)

    # 2. Flat games rank low or are omitted
    def pred_flat(ranked: list[str]):
        if not ranked or ranked[0] != "g201":
            return False, f"expected grower g201 first, got {ranked}"
        flat_present = [g for g in ("g202", "g203", "g204") if g in ranked]
        if flat_present:
            return False, f"flat games should be omitted, found {flat_present}"
        return True, "grower g201 #1 and all flat games omitted"

    check("flat_games", "flat_games.json", pred_flat)

    # 3. 25,000 cutoff excludes >=25000 and allows 24999
    def pred_cutoff(ranked: list[str]):
        for bad in ("g301", "g302", "g303"):
            if bad in ranked:
                return False, f"ineligible {bad} appeared"
        if not ranked or ranked[0] != "g304":
            return False, f"expected 24999-visit g304 first, got {ranked}"
        return True, "25000+ excluded, 24999 game g304 allowed and ranked #1"

    check("cutoff_25000", "cutoff_25000.json", pred_cutoff)

    # 4. Snapshot with no plausible breakout returns empty list
    def pred_empty(ranked: list[str]):
        if ranked != []:
            return False, f"expected [], got {ranked}"
        return True, "empty ranked list returned as expected"

    check("no_breakout", "no_breakout.json", pred_empty)

    # 5. Strong sustained grower near cutoff ranked first
    def pred_near_cutoff(ranked: list[str]):
        if "g505" in ranked:
            return False, "ineligible 25000-visit g505 appeared"
        if not ranked or ranked[0] != "g501":
            return False, f"expected near-cutoff grower g501 first, got {ranked}"
        return True, "strong near-cutoff grower g501 ranked #1"

    check("near_cutoff_grower", "near_cutoff_grower.json", pred_near_cutoff)

    # 6. Cap at 10 picks max
    def pred_cap10(ranked: list[str]):
        if len(ranked) != 10:
            return False, f"expected 10 picks (capped), got {len(ranked)}"
        if ranked[0] != "g601":
            return False, f"expected strongest grower g601 first, got {ranked[0]}"
        return True, "capped at 10 picks with strongest grower first"

    check("cap_10_picks", "cap_10_picks.json", pred_cap10)

    # 7. Duplicate id: an ineligible first copy must not shadow an eligible
    #    later copy of the same id (regression test for the duplicate-id fix).
    def pred_dup(ranked: list[str]):
        if not ranked or ranked[0] != "g701":
            return False, f"expected eligible duplicate g701 first, got {ranked}"
        if len(ranked) != 1:
            return False, f"expected only g701, got {ranked}"
        return True, "eligible second copy of duplicate id ranked, flat game omitted"

    check("duplicate_id", "duplicate_id.json", pred_dup)

    return results


def run_kit_tests() -> list[tuple[str, bool, str]]:
    results = []
    ref_dir = os.path.join(KIT_DIR, "examples", "reference")
    checker = os.path.join(ref_dir, "checker", "pack", "main.ts")
    manifest_path = os.path.join(ref_dir, "manifest.json")
    if not os.path.isfile(manifest_path):
        return [("kit_examples", False, f"kit not found at {KIT_DIR}")]

    manifest = json.load(open(manifest_path, "r", encoding="utf-8"))
    for case in manifest["cases"]:
        cid = case["id"]
        in_path = os.path.join(ref_dir, f"{cid}.in")
        exp_path = os.path.join(ref_dir, f"{cid}.out")
        raw_in = open(in_path, "rb").read()
        snap = json.loads(raw_in.decode("utf-8"))
        try:
            out_file, ms_file = run_kit_file_mode(cid, raw_in)
            out_stdin, ms_stdin = run_stdin(raw_in)
            assert out_file == out_stdin, "kit file mode and stdin mode differed"
            ranked = validate_output(snap, out_file)
            with tempfile.NamedTemporaryFile("wb", suffix=".out", delete=False) as tf:
                tf.write(out_file)
                tmp_out = tf.name
            try:
                chk = subprocess.run(
                    ["node", checker, in_path, exp_path, tmp_out],
                    capture_output=True,
                    text=True,
                )
                msg = chk.stdout.strip() or chk.stderr.strip()
                ok = chk.returncode == 0
                results.append(
                    (f"kit:{cid}", ok, f"{msg} | K={len(ranked)} ({ms_file:.0f}ms file, {ms_stdin:.0f}ms stdin)")
                )
            finally:
                os.unlink(tmp_out)
        except Exception as e:
            results.append((f"kit:{cid}", False, f"ERROR: {e}"))
    return results


def main() -> int:
    syn = run_synthetic_tests()
    kit = run_kit_tests()
    all_res = syn + kit
    print("=== SYNTHETIC TESTS ===")
    for name, ok, detail in syn:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name:20s} {detail}")
    print("\n=== KIT EXAMPLES (file mode + stdin mode + official checker) ===")
    for name, ok, detail in kit:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name:20s} {detail}")
    passed = sum(1 for _, ok, _ in all_res if ok)
    total = len(all_res)
    print(f"\nSUMMARY: {passed}/{total} passed")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
