"""Sandboxed execution for user code.

Two isolation tiers, selected automatically:

* ``docker``  – each run gets a throw-away container with no network, a memory
  cap, a PID cap, dropped capabilities and a bind mount limited to the run
  directory.
* ``guarded`` – used only when no container runtime is available. A fresh
  subprocess runs with a scrubbed environment, an OS timeout, an output cap and
  a CPython audit hook that denies process spawning, network access, ctypes and
  writes outside the run directory. JavaScript additionally gets a policy scan
  plus a V8 heap limit.

The active tier is reported to the client so the UI never implies container-grade
isolation when it is running the guarded tier.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from ..config import DATA_DIR, settings
from ..security import ValidationError, assert_within, detect_language, normalise_path

SANDBOX_ROOT = DATA_DIR / ".sandbox"
SANDBOX_ROOT.mkdir(parents=True, exist_ok=True)

OUTPUT_LIMIT = 40_000
MAX_FILES = 400
MAX_TOTAL_BYTES = 4_000_000
MIN_TIMEOUT = 1
MAX_TIMEOUT = 30

RUNNER_SOURCE = '''"""NEXUS OS sandbox runner (generated, do not edit)."""
import os
import runpy
import sys


def main():
    mode = sys.argv[1]
    root = os.path.realpath(sys.argv[2])
    targets = sys.argv[3:]
    root_prefix = root + os.sep

    def inside(path):
        try:
            real = os.path.realpath(os.fspath(path))
        except (TypeError, ValueError, OSError):
            return False
        return real == root or real.startswith(root_prefix)

    deny_events = {
        "os.system", "os.fork", "os.forkpty", "os.exec", "os.posix_spawn",
        "os.spawn", "subprocess.Popen", "pty.spawn", "ctypes.dlopen",
        "ctypes.dlsym", "ctypes.dlsym/handle", "sys.addaudithook",
        "urllib.Request", "http.client.connect", "ftplib.connect",
        "smtplib.connect", "os.startfile",
    }
    path_events = {
        "os.remove": (0,),
        "os.rename": (0, 1),
        "os.rmdir": (0,),
        "os.mkdir": (0,),
        "os.chmod": (0,),
        "os.chown": (0,),
        "os.truncate": (0,),
        "os.utime": (0,),
    }

    def hook(event, args):
        if event in deny_events:
            raise PermissionError(
                "NEXUS sandbox: '%s' is blocked in this execution tier" % event
            )
        if event.startswith("socket."):
            if event == "socket.__new__" and len(args) >= 2 and args[1] == 1:
                return
            raise PermissionError("NEXUS sandbox: network access is disabled")
        if event == "open":
            path = args[0] if args else None
            mode_arg = args[1] if len(args) > 1 else "r"
            if isinstance(path, int) or path is None:
                return
            if isinstance(mode_arg, str) and any(ch in mode_arg for ch in "wax+"):
                if not inside(path):
                    raise PermissionError(
                        "NEXUS sandbox: writes are restricted to the run directory"
                    )
            return
        if event in path_events:
            for index in path_events[event]:
                if index < len(args):
                    value = args[index]
                    if isinstance(value, (str, bytes, os.PathLike)) and not inside(value):
                        raise PermissionError(
                            "NEXUS sandbox: filesystem changes are restricted to the run directory"
                        )
            return
        if event == "os.chdir" and args:
            if not inside(args[0]):
                raise PermissionError("NEXUS sandbox: chdir outside the run directory")

    os.chdir(root)
    sys.path.insert(0, root)
    sys.addaudithook(hook)

    if mode == "pytest":
        import pytest  # imported after the hook so the hook covers the test run

        # An isolated ini keeps host-level pytest configuration (log files,
        # addopts, coverage plugins) from writing outside the run directory.
        config_path = os.path.join(root, "_nexus_pytest.ini")
        with open(config_path, "w", encoding="utf-8") as handle:
            handle.write(os.linesep.join(["[pytest]", "addopts =", ""]))
        code = pytest.main(
            [
                "-v", "-s", "--tb=short", "-p", "no:cacheprovider", "-p", "no:logging",
                "-c", config_path, *targets,
            ]
        )
        raise SystemExit(int(code))

    entry = targets[0]
    sys.argv = [entry, *targets[1:]]
    try:
        runpy.run_path(entry, run_name="__main__")
    except SystemExit as exc:
        raise SystemExit(exc.code if isinstance(exc.code, int) else 0)


if __name__ == "__main__":
    main()
'''

JS_BLOCKED_MODULES = (
    "net", "http", "https", "http2", "dgram", "tls", "child_process",
    "cluster", "worker_threads", "inspector", "repl", "v8", "vm",
)
JS_NETWORK_PATTERN = "|".join(JS_BLOCKED_MODULES)
JS_POLICY = [
    __import__("re").compile(
        rf"""(?:require\s*\(\s*|from\s+|import\s*\(\s*)['"](?:node:)?(?:{JS_NETWORK_PATTERN})['"]"""
    ),
    __import__("re").compile(r"\bfetch\s*\("),
    __import__("re").compile(r"\bWebSocket\s*\("),
    __import__("re").compile(r"process\.binding\s*\("),
]


@dataclass
class SandboxResult:
    status: str
    exit_code: int | None
    stdout: str
    stderr: str
    duration_ms: int
    isolation: str
    language: str
    timed_out: bool = False
    truncated: bool = False
    blocked_reason: str = ""
    files: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "exit_code": self.exit_code,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "duration_ms": self.duration_ms,
            "isolation": self.isolation,
            "language": self.language,
            "timed_out": self.timed_out,
            "truncated": self.truncated,
            "blocked_reason": self.blocked_reason,
        }


def _truncate(value: str) -> tuple[str, bool]:
    if len(value) <= OUTPUT_LIMIT:
        return value, False
    return value[:OUTPUT_LIMIT] + "\n… output truncated by NEXUS OS …\n", True


class Sandbox:
    def __init__(self) -> None:
        self._docker_checked_at = 0.0
        self._docker_version: str | None = None
        self._docker_error = ""

    def _probe_docker(self) -> None:
        now = time.monotonic()
        if now - self._docker_checked_at < 60:
            return
        self._docker_checked_at = now
        binary = shutil.which("docker")
        if not binary:
            self._docker_version = None
            self._docker_error = "docker binary not found on PATH"
            return
        try:
            completed = subprocess.run(
                [binary, "info", "--format", "{{.ServerVersion}}"],
                capture_output=True,
                text=True,
                timeout=5,
                env=self._base_env(),
            )
            if completed.returncode == 0 and completed.stdout.strip():
                self._docker_version = completed.stdout.strip()
                self._docker_error = ""
            else:
                self._docker_version = None
                self._docker_error = "docker daemon is not reachable"
        except (OSError, subprocess.SubprocessError):
            self._docker_version = None
            self._docker_error = "docker probe failed"

    @staticmethod
    def _base_env(temp_dir: Path | None = None) -> dict[str, str]:
        keep = ("PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP", "HOME")
        env = {key: os.environ[key] for key in keep if key in os.environ}
        if temp_dir is not None:
            env.update({"TEMP": str(temp_dir), "TMP": str(temp_dir), "TMPDIR": str(temp_dir)})
        env.update(
            {
                "PYTHONIOENCODING": "utf-8",
                "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONUNBUFFERED": "1",
                "NO_COLOR": "1",
                "LANG": "C.UTF-8",
                "TERM": "dumb",
                "NEXUS_SANDBOX": "1",
            }
        )
        return env

    def status(self) -> dict:
        self._probe_docker()
        mode = settings.sandbox_mode if settings.sandbox_mode in {"auto", "docker", "guarded"} else "auto"
        docker_available = self._docker_version is not None
        use_docker = mode == "docker" or (mode == "auto" and docker_available)
        if use_docker and not docker_available:
            tier = "unavailable"
        else:
            tier = "docker" if use_docker else "guarded"
        caveats: list[str] = []
        if tier == "guarded":
            caveats.append(
                "No container runtime detected. Runs use the guarded subprocess tier: "
                "audit-hook policy, scrubbed environment, timeout and output caps."
            )
            caveats.append("Windows hosts apply wall-clock and heap limits, not OS memory rlimits.")
        if mode == "docker" and not docker_available:
            caveats.append("NEXUS_SANDBOX=docker was requested but no daemon is reachable.")
        return {
            "configured_mode": mode,
            "tier": tier,
            "docker_available": docker_available,
            "docker_version": self._docker_version,
            "docker_error": self._docker_error,
            "isolation_label": self._label(tier),
            "timeout_seconds": settings.exec_timeout,
            "memory_mb": settings.exec_memory_mb,
            "caveats": caveats,
        }

    def _label(self, tier: str) -> str:
        if tier == "docker":
            return f"container · {settings.python_image} / {settings.node_image}"
        return "guarded subprocess · audit-hook policy"

    def _write_tree(self, root: Path, files: dict[str, str]) -> list[str]:
        if len(files) > MAX_FILES:
            raise ValidationError(f"Execution is limited to {MAX_FILES} files.")
        total = 0
        written: list[str] = []
        for path, content in files.items():
            relative = normalise_path(path)
            total += len(content.encode("utf-8"))
            if total > MAX_TOTAL_BYTES:
                raise ValidationError("Project payload exceeds the sandbox size limit.")
            target = assert_within(root, root / relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            written.append(relative)
        return written

    def _run_process(self, command: list[str], cwd: Path, timeout: int) -> tuple[subprocess.CompletedProcess, float, bool]:
        started = time.monotonic()
        popen_kwargs: dict = {
            "cwd": str(cwd),
            "env": self._base_env(cwd),
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "stdin": subprocess.DEVNULL,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
        else:
            popen_kwargs["start_new_session"] = True
            memory = settings.exec_memory_mb * 1024 * 1024

            def limit() -> None:  # pragma: no cover - POSIX only
                import resource

                resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
                resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

            popen_kwargs["preexec_fn"] = limit

        process = subprocess.Popen(command, **popen_kwargs)  # noqa: S603 - command is built locally
        timed_out = False
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            self._terminate(process)
            stdout, stderr = process.communicate(timeout=3)
        duration = int((time.monotonic() - started) * 1000)
        completed = subprocess.CompletedProcess(command, process.returncode, stdout or "", stderr or "")
        return completed, duration, timed_out

    @staticmethod
    def _terminate(process: subprocess.Popen) -> None:
        try:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                    capture_output=True,
                    timeout=5,
                )
            else:
                import signal

                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except Exception:  # noqa: BLE001
            try:
                process.kill()
            except Exception:  # noqa: BLE001
                pass

    def run(
        self,
        files: dict[str, str],
        entry_path: str,
        language: str | None = None,
        timeout: int | None = None,
        argv: list[str] | None = None,
        kind: str = "run",
    ) -> SandboxResult:
        entry = normalise_path(entry_path)
        is_directory = entry not in files and any(path.startswith(entry + "/") for path in files)
        if entry not in files and not (kind == "pytest" and is_directory):
            raise ValidationError(f"Entry point '{entry}' does not exist in this project.")
        language = language or detect_language(entry if entry in files else entry + "/runner.py")
        limit = max(MIN_TIMEOUT, min(MAX_TIMEOUT, timeout or settings.exec_timeout))

        if language == "javascript":
            blocked = self._js_policy_violation(files, entry)
            if blocked:
                return SandboxResult(
                    status="blocked",
                    exit_code=None,
                    stdout="",
                    stderr="",
                    duration_ms=0,
                    isolation=self.status()["isolation_label"],
                    language=language,
                    blocked_reason=blocked,
                )

        if language == "typescript":
            raise ValidationError(
                "Direct TypeScript execution is not supported. Compile to JavaScript or run the type checker instead."
            )
        if language not in ("python", "javascript"):
            raise ValidationError(f"'{language}' files cannot be executed in the sandbox.")

        tier = self.status()["tier"]
        run_dir = Path(tempfile.mkdtemp(prefix="nexus_run_", dir=str(SANDBOX_ROOT)))
        try:
            self._write_tree(run_dir, files)
            if language == "python":
                runner = run_dir / "_nexus_runner.py"
                runner.write_text(RUNNER_SOURCE, encoding="utf-8")
                if kind == "pytest":
                    command_host = [
                        sys.executable, "-I", str(runner), "pytest", str(run_dir), entry,
                        *(normalise_path(a) for a in (argv or [])),
                    ]
                    docker_args = [
                        "python", "-I", "/work/_nexus_runner.py", "pytest", "/work", f"/work/{entry}",
                        *(f"/work/{normalise_path(a)}" for a in (argv or [])),
                    ]
                else:
                    command_host = [
                        sys.executable, "-I", str(runner), "script", str(run_dir), str(run_dir / entry),
                        *(argv or []),
                    ]
                    docker_args = [
                        "python", "-I", "/work/_nexus_runner.py", "script", "/work", f"/work/{entry}",
                        *(argv or []),
                    ]
                image = settings.python_image
            else:
                command_host = [shutil.which("node") or "node", f"--max-old-space-size={settings.exec_memory_mb}", str(run_dir / entry)]
                if argv:
                    command_host.extend(argv)
                docker_args = ["node", f"--max-old-space-size={settings.exec_memory_mb}", f"/work/{entry}"]
                if argv:
                    docker_args.extend(argv)
                image = settings.node_image

            if tier == "docker":
                return self._run_docker(run_dir, image, docker_args, limit, language)
            if tier == "unavailable":
                raise ValidationError(
                    "Docker execution was requested but no daemon is reachable. "
                    "Install Docker or set NEXUS_SANDBOX=guarded to use the fallback tier."
                )
            completed, duration, timed_out = self._run_process(command_host, run_dir, limit)
            stdout, cut_out = _truncate(completed.stdout or "")
            stderr, cut_err = _truncate(completed.stderr or "")
            status = "timeout" if timed_out else ("ok" if completed.returncode == 0 else "error")
            if timed_out:
                stderr = (stderr + f"\nProcess exceeded the {limit}s execution limit and was terminated.").strip()
            return SandboxResult(
                status=status,
                exit_code=completed.returncode,
                stdout=stdout,
                stderr=stderr,
                duration_ms=duration,
                isolation=self._label("guarded"),
                language=language,
                timed_out=timed_out,
                truncated=cut_out or cut_err,
                files=sorted(files),
            )
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)

    def _run_docker(self, run_dir: Path, image: str, args: list[str], limit: int, language: str) -> SandboxResult:
        name = f"nexus_{uuid.uuid4().hex[:10]}"
        mount = f"{run_dir.as_posix()}:/work"
        command = [
            "docker", "run", "--rm", "--name", name,
            "--network", "none",
            "--memory", f"{settings.exec_memory_mb}m",
            "--memory-swap", f"{settings.exec_memory_mb}m",
            "--cpus", "1",
            "--pids-limit", "64",
            "--cap-drop", "ALL",
            *(["--user", f"{os.getuid()}:{os.getgid()}"] if hasattr(os, "getuid") else []),
            "--security-opt", "no-new-privileges",
            "-v", mount, "-w", "/work", image, *args,
        ]
        started = time.monotonic()
        try:
            completed = subprocess.run(
                command, capture_output=True, text=True, timeout=limit + 15,
                encoding="utf-8", errors="replace", env=self._base_env(),
            )
            duration = int((time.monotonic() - started) * 1000)
            stdout, cut_out = _truncate(completed.stdout or "")
            stderr, cut_err = _truncate(completed.stderr or "")
            status = "ok" if completed.returncode == 0 else "error"
            if completed.returncode in (125, 126, 127):
                stderr = (
                    stderr + f"\nContainer runtime could not start '{image}'. Pull the image or set NEXUS_SANDBOX=guarded."
                ).strip()
            return SandboxResult(
                status=status,
                exit_code=completed.returncode,
                stdout=stdout,
                stderr=stderr,
                duration_ms=duration,
                isolation=f"container · {image}",
                language=language,
                truncated=cut_out or cut_err,
            )
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=10)
            duration = int((time.monotonic() - started) * 1000)
            return SandboxResult(
                status="timeout",
                exit_code=None,
                stdout="",
                stderr=f"Container exceeded the {limit}s execution limit and was removed.",
                duration_ms=duration,
                isolation=f"container · {image}",
                language=language,
                timed_out=True,
            )

    @staticmethod
    def _js_policy_violation(files: dict[str, str], entry: str) -> str:
        for pattern in JS_POLICY:
            for path, content in files.items():
                for match in pattern.finditer(content):
                    line = content[: match.start()].count("\n") + 1
                    return (
                        f"Blocked by the JavaScript execution policy: network or process APIs "
                        f"({match.group(0).strip()}) at {path}:{line}. "
                        "Run this project in the Docker tier for a broader runtime."
                    )
        return ""


sandbox = Sandbox()
