import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

from contractseeker.cli import main

HERE = os.path.dirname(os.path.abspath(__file__))
EXAMPLES = os.path.join(os.path.dirname(HERE), "examples")
V1 = os.path.join(EXAMPLES, "shop-v1.json")
V2 = os.path.join(EXAMPLES, "shop-v2.json")
V1_YAML = os.path.join(EXAMPLES, "shop-v1.yaml")


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class TestCliExitCodes(unittest.TestCase):
    def test_breaking_diff_exits_1(self):
        code, out, _ = run_cli([V1, V2])
        self.assertEqual(code, 1)
        self.assertIn("BREAKING CHANGES FOUND", out)

    def test_identical_specs_exit_0(self):
        code, out, _ = run_cli([V1, V1])
        self.assertEqual(code, 0)
        self.assertIn("NO BREAKING CHANGES", out)

    def test_missing_file_exits_2(self):
        code, _, err = run_cli([V1, "/nonexistent/spec.json"])
        self.assertEqual(code, 2)
        self.assertIn("error", err)

    def test_invalid_json_exits_2(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            fh.write("{not json")
            path = fh.name
        try:
            code, _, _ = run_cli([path, V1])
            self.assertEqual(code, 2)
        finally:
            os.unlink(path)

    def test_swagger2_rejected_with_exit_2(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump({"swagger": "2.0", "info": {"title": "x", "version": "1"},
                       "paths": {}}, fh)
            path = fh.name
        try:
            code, _, err = run_cli([path, V1])
            self.assertEqual(code, 2)
            self.assertIn("Swagger 2.0", err)
        finally:
            os.unlink(path)

    def test_fail_on_warning(self):
        # v1 -> v1.yaml is identical except nothing; use a warning-only diff:
        # server removal only.
        with tempfile.TemporaryDirectory() as tmp:
            old = {"openapi": "3.0.3", "info": {"title": "T", "version": "1.0.0"},
                   "paths": {}, "servers": [{"url": "https://a.example.com"}]}
            new = {"openapi": "3.0.3", "info": {"title": "T", "version": "1.1.0"},
                   "paths": {}, "servers": []}
            old_path = os.path.join(tmp, "old.json")
            new_path = os.path.join(tmp, "new.json")
            with open(old_path, "w") as fh:
                json.dump(old, fh)
            with open(new_path, "w") as fh:
                json.dump(new, fh)
            code_default, _, _ = run_cli([old_path, new_path])
            code_warning, _, _ = run_cli([old_path, new_path, "--fail-on", "warning"])
            self.assertEqual(code_default, 0)
            self.assertEqual(code_warning, 1)


class TestCliReports(unittest.TestCase):
    def test_json_report_shape(self):
        code, out, _ = run_cli([V1, V2, "--json"])
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertEqual(data["tool"], "ContractSeeker")
        self.assertEqual(data["verdict"], "BREAKING CHANGES FOUND")
        self.assertEqual(data["semver_recommendation"], "major")
        self.assertGreater(data["counts"]["breaking"], 0)
        self.assertEqual(
            data["counts"]["breaking"] + data["counts"]["warning"] + data["counts"]["info"],
            len(data["findings"]))
        for finding in data["findings"]:
            for key in ("rule", "severity", "location", "message", "old", "new"):
                self.assertIn(key, finding)

    def test_markdown_report(self):
        code, out, _ = run_cli([V1, V2, "--markdown"])
        self.assertEqual(code, 1)
        self.assertIn("## ContractSeeker", out)
        self.assertIn("| Breaking |", out)
        self.assertIn("CS-002", out)

    def test_text_report_has_disclaimer(self):
        _, out, _ = run_cli([V1, V2])
        self.assertIn("AUTHORIZED USE ONLY", out)

    def test_yaml_input_matches_json_input(self):
        code_json, out_json, _ = run_cli([V1, V2, "--json"])
        code_yaml, out_yaml, _ = run_cli([V1_YAML, V2, "--json"])
        self.assertEqual(code_json, code_yaml)
        self.assertEqual(json.loads(out_json)["counts"],
                         json.loads(out_yaml)["counts"])

    def test_output_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_path = os.path.join(tmp, "report.txt")
            code, out, _ = run_cli([V1, V2, "-o", out_path])
            self.assertEqual(code, 1)
            self.assertEqual(out, "")
            with open(out_path) as fh:
                self.assertIn("BREAKING CHANGES FOUND", fh.read())

    def test_version_flag(self):
        out = io.StringIO()
        with redirect_stdout(out):
            with self.assertRaises(SystemExit) as ctx:
                main(["--version"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertIn("ContractSeeker 1.0.0", out.getvalue())


class TestSpecLoading(unittest.TestCase):
    def test_missing_openapi_version_rejected(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump({"info": {"title": "x", "version": "1"}, "paths": {}}, fh)
            path = fh.name
        try:
            code, _, err = run_cli([path, V1])
            self.assertEqual(code, 2)
            self.assertIn("openapi", err)
        finally:
            os.unlink(path)

    def test_empty_file_rejected(self):
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as fh:
            fh.write("")
            path = fh.name
        try:
            code, _, _ = run_cli([path, V1])
            self.assertEqual(code, 2)
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()
