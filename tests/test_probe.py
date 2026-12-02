"""Syntax-check the QNX probe against stub QNX headers.

The stubs in tests/stubs/ mirror the real QNX header signatures closely
enough to catch typos, wrong argument counts, and undeclared identifiers,
but they are NOT the QNX headers: the real check is `qcc` with SDP 8.0
(see target/README.md). This test only proves the C is well-formed.
"""
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PROBE = REPO / "src" / "schedlab" / "templates" / "schedprobe.c"
STUBS = REPO / "tests" / "stubs"


class TestProbeSyntax(unittest.TestCase):
    def test_probe_parses_with_stub_headers(self):
        # gnu11, not strict c11: qcc exposes the POSIX declarations
        # (clock_gettime, PTHREAD_PRIO_INHERIT) the same way.
        proc = subprocess.run(
            ["gcc", "-std=gnu11", "-Wall", "-Wextra", "-fsyntax-only",
             "-I", str(STUBS), str(PROBE)],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_probe_uses_qnx_specific_apis(self):
        text = PROBE.read_text()
        for api in ("ChannelCreate", "MsgSend", "MsgReceive", "MsgReply",
                    "ConnectAttach", "ClockCycles", "trace_logi",
                    "PTHREAD_PRIO_INHERIT", "SCHED_FIFO"):
            self.assertIn(api, text, f"probe should use {api}")


if __name__ == "__main__":
    unittest.main()
