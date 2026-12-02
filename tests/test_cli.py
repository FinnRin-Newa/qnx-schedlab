"""End-to-end CLI tests (run the real entry point as a subprocess)."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "src"
EXAMPLES = REPO / "examples"


def run(*argv, cwd=None):
    env = {"PYTHONPATH": str(SRC), "PATH": "/usr/bin:/bin"}
    return subprocess.run(
        [sys.executable, "-m", "schedlab", *argv],
        capture_output=True, text=True, cwd=cwd or REPO, env=env)


class TestCLI(unittest.TestCase):
    def test_version(self):
        proc = run("version")
        self.assertEqual(proc.returncode, 0)
        self.assertIn("schedlab 0.1.0", proc.stdout)

    def test_analyze_schedulable(self):
        proc = run("analyze", str(EXAMPLES / "automotive.yaml"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("SCHEDULABLE", proc.stdout)

    def test_analyze_json(self):
        proc = run("analyze", "--json", str(EXAMPLES / "inversion.yaml"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["schedulable"])
        self.assertEqual(len(data["threads"]), 3)

    def test_simulate_clean_and_timeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            timeline = Path(tmp) / "t.html"
            proc = run("simulate", str(EXAMPLES / "inversion-fixed.yaml"),
                       "--timeline", str(timeline))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("CLEAN", proc.stdout)
            self.assertTrue(timeline.exists())
            self.assertIn("control", timeline.read_text())

    def test_simulate_miss_exit_code(self):
        # Inversion set with a shortened control deadline must miss.
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.yaml"
            text = (EXAMPLES / "inversion.yaml").read_text()
            text = text.replace("period_ms: 25\n    wcet_ms: 6",
                                "period_ms: 25\n    wcet_ms: 6\n    deadline_ms: 8")
            bad.write_text(text)
            proc = run("simulate", str(bad))
            self.assertEqual(proc.returncode, 1, proc.stdout)

    def test_demo_inversion(self):
        proc = run("demo", "inversion")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("16.000 ms -> 0.000 ms", proc.stdout)
        self.assertIn("19.000 ms -> 11.000 ms", proc.stdout)

    def test_init_scaffolds_a_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "myproj"
            proc = run("init", str(dest))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            for name in ("schedprobe.c", "schedprobe.build", "CMakeLists.txt",
                         "qnx-toolchain.cmake", "run-qemu.sh", "README.md",
                         "threads.yaml"):
                self.assertTrue((dest / name).exists(), name)
            # The scaffolded thread set must analyse cleanly.
            proc = run("analyze", str(dest / "threads.yaml"))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("SCHEDULABLE", proc.stdout)

    def test_compare_flags_optimistic_model(self):
        proc = run("compare", str(EXAMPLES / "inversion.yaml"),
                   str(EXAMPLES / "measured-example.csv"))
        # Measured control (31.5 ms) is worse than simulated (19 ms):
        # the tool must say so and exit non-zero.
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("measured WORSE", proc.stdout)

    def test_missing_file_exits_2(self):
        proc = run("analyze", "no-such-file.yaml")
        self.assertEqual(proc.returncode, 2)


if __name__ == "__main__":
    unittest.main()
