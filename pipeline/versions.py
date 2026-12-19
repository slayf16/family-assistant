"""Fingerprint the policy that was present in the checkout at run start."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tomllib


def _git(root, *args):
    if not (root / ".git").exists():
        return None
    try:
        return subprocess.check_output(
            ["git", "-C", str(root), *args], stderr=subprocess.DEVNULL,
            timeout=8, text=True,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def snapshot(root: Path) -> dict:
    version = (root / "pipeline/VERSION").read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", version):
        raise ValueError("Нужна версия X.Y.Z в pipeline/VERSION")
    # Hash only project policy, never include the local Codex home, transcripts or .env.
    files = {}
    profiles = {}

    def record(path):
        path = root / path
        if path.resolve() != path or not path.is_file():
            raise ValueError("Нужен обычный файл политики внутри проекта")
        data = path.read_bytes()
        files[path.relative_to(root).as_posix()] = hashlib.sha256(data).hexdigest()
        return data

    for name in ("AGENTS.md", "pipeline/AGENTS.md", "pipeline/VERSION",
                 "pipeline/stats.py", "pipeline/metrics.py", "pipeline/versions.py"):
        record(name)
    for name in ("pipeline/storage.py", "pipeline/report.template.html"):
        if (root / name).is_file():
            record(name)
    for module in ("backend", "frontend"):
        if (root / module / "AGENTS.md").is_file():
            record(module + "/AGENTS.md")
    configs = [root / ".codex/config.toml", *sorted((root / ".codex/agents").glob("*.toml"))]
    for config in configs:
        data = tomllib.loads(record(config).decode("utf-8"))
        role = "orchestrator" if config == configs[0] else config.stem
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", role) or role in profiles:
            raise ValueError("Некорректное имя роли")
        if config != configs[0] and data.get("name") != role:
            raise ValueError("Имя файла и роли не совпадают")
        model, effort = data.get("model"), data.get("model_reasoning_effort")
        if not isinstance(model, str) or not re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", model):
            raise ValueError("Некорректный идентификатор модели")
        if effort not in ("low", "medium", "high", "xhigh", "max", "ultra", "persistent"):
            raise ValueError("Неизвестный уровень рассуждений")
        profiles[role] = {"model": model, "effort": effort}
    raw = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    commit = _git(root, "rev-parse", "--verify", "HEAD")
    if not re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", commit or ""):
        commit = None
    dirty = _git(root, "--no-optional-locks", "status", "--porcelain", "--", *files)
    return dict(version=version, sha256=hashlib.sha256(raw).hexdigest(),
                git_sha=commit, dirty=None if dirty is None else bool(dirty),
                files=files, profiles=profiles)
