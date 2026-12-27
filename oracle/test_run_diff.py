"""Focused regression checks that run without Rattle or external decoders."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from oracle import run_diff as oracle


class IntegerTests(unittest.TestCase):
    def test_value_and_next_offset(self):
        for wire, value in [
            ("00", 0), ("7f", 127), ("81 00", 128), ("ff 7f", 16383),
            ("81 80 00", 16384), ("ba ef 9a 15", 123456789),
            ("8f ff ff ff 7f", 0xFFFFFFFF), ("80 00", 0),
            ("80 80 80 80 80 01", 1), ("80 8f ff ff ff 7f", 0xFFFFFFFF),
        ]:
            with self.subTest(wire=wire):
                digits = bytes.fromhex(wire)
                buf = b"!" + digits + b"suffix"
                self.assertEqual(oracle.decode_varint(buf, 1), (value, 1 + len(digits)))

    def test_overflow_requires_another_digit(self):
        for wire in ("", "80", "90 80 80 80", "8f ff ff ff ff", "80 80 80 80 80"):
            with self.subTest(wire=wire), self.assertRaises(oracle.VcdiffError) as caught:
                oracle.decode_varint(bytes.fromhex(wire), 0)
            self.assertEqual(caught.exception.code, "TruncatedVarint")
        for wire in ("90 80 80 80 00", "90 80 80 80 80", "8f ff ff ff ff 00"):
            with self.subTest(wire=wire), self.assertRaises(oracle.VcdiffError) as caught:
                oracle.decode_varint(bytes.fromhex(wire), 0)
            self.assertEqual(caught.exception.code, "IntegerOverflow")


class FixtureTests(unittest.TestCase):
    def test_profiles_share_the_original_inputs(self):
        legacy = {c["id"]: (s, p, c["expected"]) for c, s, p in oracle.read_cases(oracle.BUNDLED)}
        changed = set()
        seen = set()
        for c, s, p in oracle.read_cases(oracle.BUNDLED, profile="v02"):
            name = c["id"]
            seen.add(name)
            with self.subTest(name=name):
                self.assertEqual(oracle.python_result(s, p, profile="v02"), c["expected"])
                if name in legacy:
                    self.assertEqual(legacy[name][:2], (s, p))
                    if legacy[name][2] != c["expected"]:
                        changed.add(name)
                        self.assertEqual(oracle.python_result(s, p), {"err": "UnsupportedFeature"})
                        self.assertEqual(c["expected"], {"ok": "YQ=="})
        self.assertEqual(changed, {"app_header", "adler32"})
        self.assertTrue(legacy.keys() <= seen)
        self.assertTrue({"xdelta3_extensions", "xdelta3_bad_checksum", "xdelta3_bad_literal"} <= seen)

    def test_checked_window_error_order(self):
        # Checked ADD of 'a', stored checksum zero. The following flags are invalid.
        patch = bytes.fromhex("d6 c3 c4 00 00 04 0b 01 00 01 01 00 00 00 00 00 61 02 ff")
        for capacity, data, error in [
            (0, patch[:-2], "Truncated"),
            (0, patch[:9] + b"\x02" + patch[10:], "InvalidWindowBounds"),
            (0, patch, "OutputTooSmall"),
            (1, patch[:-2] + b"\x03\xff", "SizeMismatch"),
            (1, patch, "ChecksumMismatch"),
            (1, patch[:12] + bytes.fromhex("00 62 00 62") + patch[16:], "UnsupportedFeature"),
        ]:
            with self.subTest(error=error):
                self.assertEqual(oracle.python_result(b"", data, profile="v02", capacity=capacity),
                                 {"err": error})

    def test_empty_patch(self):
        self.assertEqual(oracle.python_result(b"", b""), {"err": "Truncated"})

    def test_cache_modes_and_resolved_addresses(self):
        sequences = {}
        modes = set()
        for case, source, delta in oracle.read_cases(oracle.BUNDLED / "address_cache.json"):
            _, checkpoints = oracle.decode_vcdiff(source, delta)
            copies = [item for window in checkpoints["windows"]
                      for item in window["inst_stream"] if item[0] == "COPY"]
            modes.update(item[2] for item in copies)
            sequences[case["id"]] = [item[3] for item in copies]
        self.assertEqual(modes, set(range(9)))
        self.assertEqual(sequences["near_wrap"], [4, 12, 20, 28, 5, 14, 23, 32, 6])
        self.assertEqual(sequences["same_banks"],
                         [129, 385, 641, 129, 385, 641, 642, 897, 897, 385, 641])
        self.assertEqual(sequences["window_reset"][-3:], [7, 7, 64])

    def test_missing_cases_or_expectations_fail(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td)
            with self.assertRaises(ValueError):
                list(oracle.read_cases(path))
            case = {"id": "a", "expected": {"ok": ""}, "patch_b64": "", "source_b64": ""}
            for cases in ([], [{"id": "a"}], [case, case]):
                (path / "sample.json").write_text(json.dumps(cases))
                with self.assertRaises(ValueError):
                    list(oracle.read_cases(path))
            for key in ("source_b64", "patch_b64"):
                (path / "sample.json").write_text(json.dumps([{**case, key: "?"}]))
                with self.assertRaisesRegex(ValueError, f"a: invalid base64 in {key}"):
                    list(oracle.read_cases(path))

    def test_manifest_checks_contents_and_membership_in_any_order(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td)
            manifest = []
            for name in ("a.json", "b.json"):
                case = {"id": name, "expected": {"err": "Truncated"},
                        "source_b64": "", "patch_b64": ""}
                payload = json.dumps([case]).encode()
                (path / name).write_bytes(payload)
                manifest.append(f"{hashlib.sha256(payload).hexdigest()}  {name}")
            (path / "SHA256SUMS").write_text("\n".join(reversed(manifest)))
            self.assertEqual(len(list(oracle.read_cases(path))), 2)
            (path / "b.json").write_bytes(payload + b" ")
            with self.assertRaisesRegex(ValueError, "SHA256SUMS"):
                list(oracle.read_cases(path))
            (path / "b.json").unlink()
            with self.assertRaisesRegex(ValueError, "SHA256SUMS"):
                list(oracle.read_cases(path))

    def test_selftest_without_references(self):
        command = [sys.executable, oracle.__file__, "--selftest"]
        env = dict(os.environ, PATH="")
        result = subprocess.run(command, env=env, capture_output=True, check=True)
        summary = json.loads(result.stdout)
        self.assertEqual(summary["passed"], 47)
        self.assertEqual(summary["references"], {"xdelta3": None, "open_vcdiff": None})
        for flag in ("--require-xdelta3", "--require-live"):
            result = subprocess.run(command + [flag], env=env, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"Required reference", result.stderr)


class ProcessTests(unittest.TestCase):
    def test_wrong_failure_cannot_pass_for_rejection(self):
        for name, expected, diagnostic in [
            ("candidate", {"err": "CrossSegmentCopy"}, b"ERR:CrossSegmentCopy"),
            ("xdelta3", {"reject": "size too large: XD3_INVALID_INPUT"},
             b"xdelta3: size too large: XD3_INVALID_INPUT"),
        ]:
            def check(rc, stderr):
                proc = subprocess.CompletedProcess([], rc, stderr=stderr)
                with patch.object(subprocess, "run", return_value=proc):
                    oracle.check_external(name, "decoder", b"src", b"patch", expected)

            check(1, diagnostic)
            for rc, stderr in [(1, b"usage"), (0, diagnostic), (2, diagnostic),
                               (-11, diagnostic), (139, diagnostic)]:
                error = oracle.DecoderCrash if rc in (-11, 139) else ValueError
                with self.subTest(name=name, rc=rc), self.assertRaises(error):
                    check(rc, stderr)

    def test_candidate_timeout(self):
        with tempfile.TemporaryDirectory() as td:
            candidate = Path(td) / "slow"
            candidate.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(2)\n")
            candidate.chmod(0o700)
            with patch.object(oracle, "TIMEOUT", 0.1), self.assertRaises(subprocess.TimeoutExpired):
                oracle.check_external("candidate", candidate, b"", b"", {"err": "Truncated"})
