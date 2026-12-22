#!/usr/bin/env python3

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "security-audit.sh"


def find_bash() -> str:
    bash = shutil.which("bash")
    if bash is not None:
        return bash
    git_bash = Path("C:/Program Files/Git/bin/bash.exe")
    if git_bash.exists():
        return str(git_bash)
    raise unittest.SkipTest("bash is required to execute shell scripts")


class SecurityAuditScriptTests(unittest.TestCase):
    def run_in(self, root: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["/usr/bin/env", "bash", str(SCRIPT)],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_missing_lockfile_exits_one(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "scripts").mkdir()
            shutil.copy2(SCRIPT, root / "scripts" / "security-audit.sh")
            env = os.environ.copy()
            result = subprocess.run(
                [find_bash(), str(root / "scripts" / "security-audit.sh")],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(result.returncode, 1)
        self.assertIn("Cargo.lock is required", result.stderr)

    def test_missing_cargo_audit_exits_127(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "Cargo.lock").write_text("", encoding="utf-8")
            (root / "bin").mkdir()
            (root / "scripts").mkdir()
            shutil.copy2(SCRIPT, root / "scripts" / "security-audit.sh")
            env = os.environ.copy()
            env["PATH"] = str(root / "bin")
            result = subprocess.run(
                [find_bash(), str(root / "scripts" / "security-audit.sh")],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(result.returncode, 127)
        self.assertIn("cargo-audit is not installed", result.stderr)

    def test_forwards_arguments_and_propagates_status(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "Cargo.lock").write_text("", encoding="utf-8")
            (root / "scripts").mkdir()
            (root / "bin").mkdir()
            shutil.copy2(SCRIPT, root / "scripts" / "security-audit.sh")
            cargo = root / "bin" / "cargo"
            with cargo.open("w", encoding="utf-8", newline="\n") as handle:
                handle.write("""#!/bin/sh
if [ "$1" = "audit" ] && [ "$2" = "--version" ]; then
  exit 0
fi
printf '%s\n' "$*" > "$ARGS_FILE"
exit "${EXIT_STATUS:-0}"
""")
            cargo.chmod(0o755)
            env = os.environ.copy()
            env["PATH"] = f"{root / 'bin'}:{env.get('PATH', '')}"
            env["ARGS_FILE"] = str(root / "args")
            env["EXIT_STATUS"] = "23"
            result = subprocess.run(
                [find_bash(), str(root / "scripts" / "security-audit.sh"), "--ignore", "RUSTSEC-1"],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            args = (root / "args").read_text(encoding="utf-8")
        self.assertEqual(result.returncode, 23)
        self.assertEqual(args, "audit --deny warnings --ignore RUSTSEC-1\n")

if __name__ == "__main__":
    unittest.main()
