"""Small evidence checks without a compiler, archives or a benchmark run."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from matrix.common import STATS, normal_rejection, order
from matrix.prepare import checked_patch
from matrix.report import check_cell, summary


class MatrixTests(unittest.TestCase):
    def test_signals_are_never_refusals(self):
        self.assertTrue(normal_rejection("bad input\nDecoder wait status 256"))
        for status in (0, 9, 11, 132, 139, 65536):
            self.assertFalse(normal_rejection(f"Decoder wait status {status}"))
        self.assertFalse(normal_rejection("Decoder wait status 256\nother failure"))

    def test_empty_and_one_byte_windows(self):
        plain = bytes.fromhex("d6 c3 c4 00 00 00 05 00 00 00 00 00 00 07 01 00 01 01 00 61 02")
        checked = bytes.fromhex("d6 c3 c4 00 00 04 09 00 00 00 00 00 00 00 00 01 "
                                "04 0b 01 00 01 01 00 00 62 00 62 61 02")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "patch").write_bytes(plain)
            (folder / "target").write_bytes(b"a")
            result = bytearray()
            checked_patch(folder, result.extend)
            self.assertEqual(result, checked)

    def test_paired_ratios_are_not_ratios_of_medians(self):
        def rows(times):
            return [dict.fromkeys(STATS, 0) | {"ms": n} for n in times]
        result = summary(rows([2, 5, 8]), rows([4, 1, 10]), rows([1])[0])
        self.assertEqual(result["paired_median_ratio"], .8)
        self.assertEqual(result["ratio_of_medians"], 1.25)
        self.assertEqual(result["rattle_wins"], 1)
        self.assertEqual(result["sampled_anon_KiB"], "")

    def test_missing_duplicate_wrong_output_and_cache_claims(self):
        cell = ("inputs/pairs", "plain", "off", "single", "disk", "cold")
        names = ["rattle", "xdelta3"]
        meta = dict(plan=dict(programs=names, rounds=1, fsync=False), page_size=4096,
                    inputs={"inputs/pairs/plain": dict(source_bytes=1, patch_bytes=2, target_sha256="ok")})
        rows = [dict.fromkeys(STATS, 0) | dict(cell=cell, program=name, order=i, round=n,
                resident=0, total=2, status="ok", sha256="ok", ms=1, thp_disabled=1)
                for n in [0, 1, -1] for i, name in enumerate(order(cell, n, names))]

        def check(data):
            return check_cell(meta, cell, map(json.dumps, data))

        times, _, _ = check(rows)
        self.assertEqual([len(times[k]) for k in names], [1, 1])
        for wrong in (rows[:-1], rows[:1] + rows):
            with self.assertRaises(ValueError):
                check(wrong)
        for change in [dict(sha256="wrong"), dict(resident=1), dict(thp_disabled=0),
                       dict(samples=2), dict(ms=float("nan")), dict(status="wrong_size")]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                check(rows[:2] + [rows[2] | change] + rows[3:])


if __name__ == "__main__":
    unittest.main()
