"""Compare the cloud test against the local models on the same clips.

Reads the newest result per engine and mode from results/raw and prints a short
table: word error rate over all clips, and for near-live runs how long after the
end of speech the final text arrived (only the cloud engine records this).

    python -m src.cloud_compare --engines deepgram-nova3 whisper-large-v3-turbo-q5
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path
from typing import Any

from .paths import project_path

PRICE_PER_MINUTE_USD = {"deepgram": 0.0048}


def newest_runs(raw_dir: Path, engines: list[str], session: str | None) -> dict[tuple[str, str], dict[str, Any]]:
    newest: dict[tuple[str, str], dict[str, Any]] = {}
    for path in raw_dir.glob("*.json"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            run = payload["run"]
        except (OSError, ValueError, KeyError):
            continue
        if run.get("engine") not in engines or int(run.get("concurrency", 1)) != 1:
            continue
        if session and run.get("session") != session:
            continue
        key = (run["engine"], run["mode"])
        if key not in newest or run["started_at"] > newest[key]["run"]["started_at"]:
            newest[key] = payload
    return newest


def summarize(payload: dict[str, Any]) -> dict[str, Any]:
    records = [r for r in payload.get("records", []) if r.get("exit_status") == "ok"]
    words = sum(int(r.get("reference_words", 0)) for r in records)
    errors = sum(
        int(r.get("substitutions", 0)) + int(r.get("deletions", 0)) + int(r.get("insertions", 0))
        for r in records
    )
    lags = [
        float(event["lag_seconds"])
        for r in records
        for event in r.get("partial_events", [])
        if event.get("kind") == "final" and "lag_seconds" in event
    ]
    first_partial = [
        float(event["lag_seconds"])
        for r in records
        for event in r.get("partial_events", [])
        if event.get("kind") == "partial" and "lag_seconds" in event
    ]
    audio_seconds = sum(float(r.get("audio_seconds", 0.0)) for r in records)
    return {
        "clips": len(records),
        "failed": len(payload.get("records", [])) - len(records),
        "wer": errors / words if words else None,
        "final_lag_median": statistics.median(lags) if lags else None,
        "final_lag_p95": sorted(lags)[int(0.95 * (len(lags) - 1))] if lags else None,
        "partial_lag_median": statistics.median(first_partial) if first_partial else None,
        "audio_minutes": audio_seconds / 60.0,
    }


def _fmt(value: float | None, pattern: str) -> str:
    return "—" if value is None else pattern.format(value)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Vergelijk cloud met lokaal op dezelfde clips.")
    parser.add_argument("--engines", nargs="+", required=True)
    parser.add_argument("--raw-dir", default="results/raw")
    parser.add_argument("--session", default=None)
    args = parser.parse_args(argv)

    runs = newest_runs(project_path(args.raw_dir), args.engines, args.session)
    if not runs:
        print("Geen resultaten gevonden voor deze engines.")
        return 1
    print("| Engine | Modus | Clips | WER | Tekst klaar na spraak (mediaan / p95) | Grijze woorden (mediaan) |")
    print("| --- | --- | ---: | ---: | ---: | ---: |")
    for (engine, mode), payload in sorted(runs.items()):
        s = summarize(payload)
        lag = (
            f"{_fmt(s['final_lag_median'], '{:.2f}')} s / {_fmt(s['final_lag_p95'], '{:.2f}')} s"
            if s["final_lag_median"] is not None
            else "—"
        )
        print(
            f"| {engine} | {mode} | {s['clips']} ({s['failed']} fout) | "
            f"{_fmt(s['wer'] * 100 if s['wer'] is not None else None, '{:.1f}%')} | {lag} | "
            f"{_fmt(s['partial_lag_median'], '{:.2f} s')} |"
        )
        kind = payload.get("model", {}).get("kind")
        if kind in PRICE_PER_MINUTE_USD:
            cost = s["audio_minutes"] * PRICE_PER_MINUTE_USD[kind]
            print(f"|  ↳ kosten deze run | | | | ≈ ${cost:.3f} voor {s['audio_minutes']:.1f} min | |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
