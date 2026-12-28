"""Isolated portability fixtures; deliberately not a commissioning acceptance test."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory(prefix="portable-verifier-") as tmp:
        base = Path(tmp)
        env = {k: v for k, v in os.environ.items()
               if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR")}
        env.update(HOME=str(base / "home"), GIT_CONFIG_NOSYSTEM="1",
                   GIT_CONFIG_GLOBAL="/dev/null")
        (base / "home").mkdir()

        def run(cmd, cwd, **kwargs):
            return subprocess.run(cmd, cwd=cwd, env=kwargs.pop("env", env),
                                  capture_output=True, text=True, **kwargs)

        def git(root, *args):
            return run(["git", *args], root, check=True)

        def repo(name):
            root = base / name
            root.mkdir()
            for directory in ("scripts", "tests", ".venv/bin"):
                (root / directory).mkdir(parents=True)
            for file in ("scripts/verify-before-commit.sh", "scripts/secret_scan.py"):
                (root / file).write_bytes((SOURCE / file).read_bytes())
            (root / "scripts/verify-before-commit.sh").chmod(0o755)
            (root / "tests/test_runner.py").write_text(
                "from pathlib import Path\nPath('runner_seen').touch()\n")
            (root / "tests/test_bridge.py").write_text(
                "from pathlib import Path\nPath('bridge_seen').touch()\n")
            (root / ".venv/bin/python").symlink_to(sys.executable)
            (root / "sample.txt").write_text("baseline\n")
            git(root, "init", "-q")
            git(root, "config", "user.name", "Synthetic fixture")
            git(root, "config", "user.email", "fixture@example.invalid")
            git(root, "add", "scripts", "tests", "sample.txt")
            git(root, "commit", "-qm", "fixture")
            return root

        a = repo("checkout with spaces")
        b = repo("unrelated checkout")
        verifier = a / "scripts/verify-before-commit.sh"

        def verify(label, expected, cwd=b, **kwargs):
            for root in (a, b):
                for name in ("runner_seen", "bridge_seen"):
                    (root / name).unlink(missing_ok=True)
            result = run([str(verifier)], cwd, **kwargs)
            assert result.returncode == expected, (label, result)
            assert not (b / "runner_seen").exists()
            assert not (b / "bridge_seen").exists()
            if expected == 0:
                assert (a / "runner_seen").exists() and (a / "bridge_seen").exists()
            print("PASS", label, "exit", result.returncode)

        verify("unrelated cwd", 0)
        verify("outside Git", 0, base)
        verify("nested cwd", 0, a / "tests")
        verify("conflicting Git directory rejected", 1, env=dict(env, GIT_DIR=str(b / ".git")))
        (a / "sample.txt").write_text("unstaged whitespace  \n")
        verify("unstaged whitespace", 2)
        git(a, "restore", "sample.txt")
        (a / "sample.txt").write_text("staged whitespace  \n")
        git(a, "add", "sample.txt")
        verify("staged whitespace", 2)
        git(a, "restore", "--staged", "sample.txt")
        git(a, "restore", "sample.txt")
        (a / "sample.txt").write_text("-----BEGIN " + "PRIVATE KEY-----\nfixture only\n")
        git(a, "add", "sample.txt")
        verify("staged scanner synthetic marker", 1)
        git(a, "restore", "--staged", "sample.txt")
        git(a, "restore", "sample.txt")
        runner = a / "tests/test_runner.py"
        old = runner.read_text()
        runner.write_text("raise SystemExit(17)\n")
        verify("runner failure", 17)
        runner.write_text(old)
        bridge = a / "tests/test_bridge.py"
        old = bridge.read_text()
        bridge.write_text("raise SystemExit(19)\n")
        verify("bridge fixture failure", 19)
        bridge.write_text(old)
        (a / ".venv/bin/python").unlink()
        verify("missing venv", 1)
        (a / ".venv/bin/python").symlink_to(sys.executable)
        link = base / "fake-hook"
        link.symlink_to(verifier)
        assert run([str(link)], base).returncode == 1
        print("PASS symlink refused")
        print("11/11 fixture checks: real Git and scanner; synthetic runner/bridge; no host acceptance")


if __name__ == "__main__":
    main()
