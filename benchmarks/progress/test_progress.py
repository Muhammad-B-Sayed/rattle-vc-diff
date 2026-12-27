"""Run with Python -B on one allowed CPU. Only inputs/pairs is decoded."""
import gzip
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import run


class Smoke(unittest.TestCase):
    def test_series(self):
        with TemporaryDirectory(dir=Path(__file__).resolve().parent) as directory:
            root = Path(directory)
            report = root / "results"
            sha = run.pins("0" * 64)["r2"]
            cmd = [sys.executable, "-B", run.__file__, "--cases", "inputs/pairs",
                   "--candidate", run.BASE / "r2/verified/scalar", "--sha256", sha,
                   "--rounds", "1", "--affinity", "single", "--output", report,
                   "--disk-dir", root]
            subprocess.run(cmd, check=True)
            subprocess.run([sys.executable, "-B", run.__file__, "--check", report,
                            "--sha256", sha, "--csv", root / "copy.csv"], check=True)
            self.assertEqual((root / "copy.csv").read_bytes(), (report / "summary.csv").read_bytes())
            with self.assertRaisesRegex(ValueError, "binary pin"):
                run.check(report, "0" * 64, None)

            # Check the records themselves even if someone recomputes the file digests.
            raw = report / run.RAW[1]
            with gzip.open(raw, "rt") as f:
                rows = list(map(json.loads, f))
            self.assertEqual(len(rows), 16)
            for change, reason in [
                (rows[:-1], "missing run"),
                (rows + rows[:1], "extra run"),
                ([rows[1], rows[0], *rows[2:]], "wrong order"),
                ([rows[0] | {"sha256": "0" * 64}, *rows[1:]], "wrong output"),
                ([rows[0] | {"thp_disabled": 0}, *rows[1:]], "wrong CPU"),
                ([rows[0] | {"ms": float("nan")}, *rows[1:]], "invalid measurement"),
            ]:
                with gzip.open(raw, "wt") as f:
                    for row in change:
                        f.write(json.dumps(row) + "\n")
                (report / "complete").write_text("".join(run.digest(report / n) + "\n" for n in run.RAW))
                with self.assertRaisesRegex(ValueError, reason):
                    run.check(report, sha, None)


if __name__ == "__main__":
    unittest.main()
