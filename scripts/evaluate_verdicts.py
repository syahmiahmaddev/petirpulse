"""Evaluate SIDANG MESIN trial verdicts against ground_truth.db (TR-QA-03, Prompt 9).

This script is one of the three modules permitted to read ``data/ground_truth.db``
(enforced by ``backend/tests/architecture/test_architecture.py``).
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
OPS_DB = REPO_ROOT / "data" / "petirpulse.db"
GT_DB = REPO_ROOT / "data" / "ground_truth.db"


def evaluate(ops_db: Path = OPS_DB, gt_db: Path = GT_DB) -> dict[str, float | int]:
    if not ops_db.exists() or not gt_db.exists():
        return {
            "trials_evaluated": 0,
            "agreement_rate": 0.0,
            "schema_validity_rate": 0.0,
            "evidence_id_validity_rate": 0.0,
        }

    gt_conn = sqlite3.connect(str(gt_db))
    ops_conn = sqlite3.connect(str(ops_db))
    try:
        gt_rows = gt_conn.execute("SELECT asset_id, true_cause FROM ground_truth").fetchall()
        gt_by_asset = {asset_id: cause for asset_id, cause in gt_rows}

        trials = ops_conn.execute(
            """
            SELECT i.asset_id, t.packet_json, t.verdict_json
            FROM trials t
            JOIN issues i ON i.id = t.issue_id
            """
        ).fetchall()

        total = len(trials)
        if total == 0:
            return {
                "trials_evaluated": 0,
                "agreement_rate": 0.0,
                "schema_validity_rate": 0.0,
                "evidence_id_validity_rate": 0.0,
            }

        agreed = 0
        schema_valid = 0
        evidence_valid = 0

        for asset_id, packet_raw, verdict_raw in trials:
            packet = json.loads(packet_raw) if isinstance(packet_raw, str) else (packet_raw or {})
            verdict = json.loads(verdict_raw) if isinstance(verdict_raw, str) else (verdict_raw or {})
            if isinstance(verdict, dict) and "cause" in verdict and "confidence" in verdict:
                schema_valid += 1
            if gt_by_asset.get(asset_id) == verdict.get("cause"):
                agreed += 1
            # Check that any cited evidence_ids exist in packet
            packet_str = json.dumps(packet)
            cited = verdict.get("evidence_ids") or []
            if all(str(eid) in packet_str for eid in cited):
                evidence_valid += 1

        return {
            "trials_evaluated": total,
            "agreement_rate": round(100.0 * agreed / total, 2),
            "schema_validity_rate": round(100.0 * schema_valid / total, 2),
            "evidence_id_validity_rate": round(100.0 * evidence_valid / total, 2),
        }
    finally:
        gt_conn.close()
        ops_conn.close()


def main() -> None:
    report = evaluate()
    sys.stdout.write(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
