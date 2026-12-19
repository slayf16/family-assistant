"""Locked, atomic storage shared by the worktrees of one checkout."""

import fcntl
import json
import os
import secrets
import stat
import subprocess
from contextlib import contextmanager
from pathlib import Path


class MetricsError(ValueError):
    pass


def checkout_root(project: Path) -> Path:
    if not os.path.lexists(project / ".git"):
        return project
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}

    def rev_parse(option):
        return subprocess.check_output(
            ["git", "-C", str(project), "rev-parse", "--path-format=absolute", option],
            env=env, stderr=subprocess.DEVNULL, text=True, timeout=5,
        ).rstrip("\n")

    if Path(rev_parse("--show-toplevel")).resolve() != project:
        raise MetricsError("Git checkout root does not match the project")
    common = Path(rev_parse("--git-common-dir"))
    if not common.is_absolute() or common.name != ".git" or not common.is_dir():
        raise MetricsError("Expected the common Git directory in the main checkout")
    return common.parent.resolve()


@contextmanager
def directory(path, parent=None, *, create=False):
    if create:
        try:
            os.mkdir(path, mode=0o700, dir_fd=parent)
        except FileExistsError:
            pass
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def open_regular(parent, name, flags):
    fd = os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=parent)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise MetricsError("Expected a regular storage file")
    return fd


@contextmanager
def opened_store(root, *, write=False):
    with directory(root) as base, directory(".metrics", base, create=write) as metrics:
        if write:
            lock = open_regular(metrics, ".lock", os.O_CREAT | os.O_RDWR)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX)
                with directory("runs", metrics, create=True) as runs:
                    yield base, runs
            finally:
                os.close(lock)
        else:
            with directory("runs", metrics) as runs:
                yield base, runs


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise MetricsError("Duplicate JSON field")
    return fields


def reject_nonfinite(_):
    raise MetricsError("Invalid JSON number")


def read_run(runs, name):
    with os.fdopen(open_regular(runs, name, os.O_RDONLY), "rb") as file:
        raw = file.read()
    return raw, json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields,
                           parse_constant=reject_nonfinite)


def check_destination(parent, name):
    try:
        info = os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return
    if not stat.S_ISREG(info.st_mode):
        raise MetricsError("Expected a regular destination file")


@contextmanager
def staged_write(parent, name, content):
    check_destination(parent, name)
    temp = f"{name}.{secrets.token_hex(12)}.tmp"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                 0o600, dir_fd=parent)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())

        def commit():
            check_destination(parent, name)
            os.replace(temp, name, src_dir_fd=parent, dst_dir_fd=parent)

        yield commit
    finally:
        try:
            os.unlink(temp, dir_fd=parent)
        except FileNotFoundError:
            pass
