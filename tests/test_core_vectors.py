"""Builds tests/test_core.c for this PC and runs it against vectors made by wwv.py."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import build  # noqa: E402
import wwv  # noqa: E402
from test_wwv import speech_like  # noqa: E402

HOST_CFLAGS = ["-std=c99", "-O1", "-Wall", "-Wextra", "-Werror", "-D_CRT_SECURE_NO_WARNINGS"]


class CoreOnHost(unittest.TestCase):
    def test_core(self):
        clang = build.find_tool("clang", env_var="CLANG")
        tmp = Path(tempfile.mkdtemp())
        exe = tmp / "test_core.exe"
        compile_run = subprocess.run([clang, *HOST_CFLAGS, f"-I{build.SRC}", str(Path(__file__).with_name("test_core.c")),
                                      "-o", str(exe)], capture_output=True, text=True)
        self.assertEqual(compile_run.returncode, 0, compile_run.stderr)

        pcm = speech_like(0.3, seed=7)
        blob = wwv.write_wwv(pcm)
        (tmp / "vector.wwv").write_bytes(blob)
        _, decoded = wwv.read_wwv(blob)
        (tmp / "vector.pcm").write_bytes(decoded.astype(">i2").tobytes())
        (tmp / "voices.idx").write_bytes(wwv.write_index([(1404, 1, 218453), (60, 1, 100), (26510, 3, 7)], language=1))

        env = dict(os.environ, PATH=str(Path(clang).parent) + os.pathsep + os.environ.get("PATH", ""))
        result = subprocess.run([str(exe), str(tmp / "vector.wwv"), str(tmp / "vector.pcm"), str(tmp / "voices.idx")],
                                capture_output=True, text=True, env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("core tests passed", result.stdout)


if __name__ == "__main__":
    unittest.main()
