"""Isolated portability fixtures; deliberately not a commissioning acceptance test."""
import os
import shutil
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

        def assert_no_markers(*roots):
            for root in roots:
                for name in ("runner_seen", "bridge_seen"):
                    marker = root / name
                    assert not marker.exists(), marker

        # Preserve clean fixtures for the final linked-worktree case.
        primary = base / "linked primary"
        caller = base / "linked caller"
        shutil.copytree(a, primary, symlinks=True)
        shutil.copytree(b, caller, symlinks=True)

        # Missing python3 with real Bash, dirname and Git available.
        limited_bin = base / "limited-bin"
        limited_bin.mkdir()
        for name in ("bash", "dirname", "git"):
            executable = shutil.which(name)
            assert executable is not None, name
            (limited_bin / name).symlink_to(Path(executable).absolute())

        # run() replaces the subprocess environment when env is supplied.
        limited_env = {
            "PATH": str(limited_bin),
            "HOME": env["HOME"],
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "TMPDIR": str(base),
            "LC_ALL": "C",
        }
        assert shutil.which("python3", path=limited_env["PATH"]) is None
        assert os.access(a / ".venv/bin/python", os.X_OK)
        assert_no_markers(a, b)

        result = run([str(verifier)], b, env=limited_env)
        assert result.returncode == 1, result
        assert result.stderr == (
            "Required python3 interpreter is unavailable.\n"
        ), result
        assert_no_markers(a, b)
        print("PASS missing python3 exit", result.returncode)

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
        # Linked worktree last, isolated from relocation and decoy checks.
        linked = base / "linked worktree with spaces"
        git(primary, "worktree", "add", "--detach", str(linked), "HEAD")
        assert (linked / ".git").is_file()

        # Every fixture script and test must be tracked and checked out.
        fixture_files = sorted(
            path.relative_to(primary)
            for directory in ("scripts", "tests")
            for path in (primary / directory).rglob("*")
            if path.is_file()
        )
        assert any(path.parts[0] == "scripts" for path in fixture_files)
        assert any(path.parts[0] == "tests" for path in fixture_files)

        tracked = run(
            [
                "git", "ls-files", "--error-unmatch", "--",
                *(str(path) for path in fixture_files),
            ],
            linked,
        )
        assert tracked.returncode == 0, tracked
        for path in fixture_files:
            assert (linked / path).is_file(), path

        linked_verifier = linked / "scripts/verify-before-commit.sh"
        assert linked_verifier.is_file()
        assert os.access(linked_verifier, os.X_OK)

        (linked / ".venv/bin").mkdir(parents=True)
        (linked / ".venv/bin/python").symlink_to(sys.executable)
        assert os.access(linked / ".venv/bin/python", os.X_OK)
        assert_no_markers(primary, caller, linked)

        result = run([str(linked_verifier)], caller)
        assert result.returncode == 0, result
        assert (linked / "runner_seen").is_file()
        assert (linked / "bridge_seen").is_file()
        assert_no_markers(primary, caller)
        print("PASS linked worktree exit", result.returncode)

        # The staged scanner must inspect this worktree's index, not the
        # primary worktree's different index. Use only a synthetic marker.
        for name in ("runner_seen", "bridge_seen"):
            (linked / name).unlink(missing_ok=True)
        synthetic_marker = "-----BEGIN " + "PRIVATE KEY-----\nfixture only\n"
        (primary / "sample.txt").write_text(synthetic_marker)
        git(primary, "add", "sample.txt")
        assert git(primary, "diff", "--cached", "--name-only").stdout.strip() == "sample.txt"
        assert not git(linked, "diff", "--cached", "--name-only").stdout.strip()
        result = run([str(linked_verifier)], caller)
        assert result.returncode == 0, result
        assert (linked / "runner_seen").is_file()
        assert (linked / "bridge_seen").is_file()
        assert_no_markers(primary, caller)
        print("PASS linked clean index distinct from primary index")
        git(primary, "restore", "--staged", "sample.txt")
        git(primary, "restore", "sample.txt")

        for name in ("runner_seen", "bridge_seen"):
            (linked / name).unlink()
        (linked / "sample.txt").write_text(synthetic_marker)
        git(linked, "add", "sample.txt")
        assert not git(primary, "diff", "--cached", "--name-only").stdout.strip()
        assert git(linked, "diff", "--cached", "--name-only").stdout.strip() == "sample.txt"
        result = run([str(linked_verifier)], caller)
        assert result.returncode == 1, result
        assert "Potential secrets in: sample.txt" in result.stdout, result
        assert_no_markers(primary, caller, linked)
        print("PASS linked staged scanner refuses synthetic marker")

        print(
            "PASS fixture suite (13 existing checks + 2 added cases): "
            "real Git and scanner; synthetic runner/bridge; "
            "no host acceptance"
        )


if __name__ == "__main__":
    main()
