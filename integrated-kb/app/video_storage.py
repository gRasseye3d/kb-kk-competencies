"""Filesystem primitives for configurable video storage."""

import os
import re
import stat

from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path


class StorageError(ValueError):
    """Invalid or unavailable video storage."""


@dataclass(frozen=True)
class StorageRoot:
    key: str
    kind: str
    path: Path
    writable: bool = False


ROOT_KEY_RE = re.compile(
    r"^[a-z][a-z0-9_-]{0,63}$"
)

COMPONENT_RE = re.compile(
    r"^[A-Za-z0-9_-][A-Za-z0-9_.-]{0,127}$"
)

DIRECTORY_FLAGS = (
    os.O_RDONLY
    | os.O_DIRECTORY
    | os.O_NOFOLLOW
    | getattr(os, "O_CLOEXEC", 0)
)


def normalize_relative_path(value):
    """Accept only canonical relative directory paths."""

    if not isinstance(value, str):
        raise StorageError("invalid_path")

    if len(value) > 1024:
        raise StorageError("invalid_path")

    if value == "":
        return ""

    if (
        value.startswith("/")
        or "\\" in value
        or "\x00" in value
    ):
        raise StorageError("invalid_path")

    parts = value.split("/")

    for part in parts:
        if (
            part in ("", ".", "..")
            or COMPONENT_RE.fullmatch(part) is None
        ):
            raise StorageError("invalid_path")

    return "/".join(parts)


def validate_root(root, expected_kind):
    if not isinstance(root, StorageRoot):
        raise StorageError("invalid_root")

    if ROOT_KEY_RE.fullmatch(root.key) is None:
        raise StorageError("invalid_root")

    if expected_kind not in ("video", "hls"):
        raise StorageError("invalid_kind")

    if root.kind != expected_kind:
        raise StorageError("invalid_kind")

    if not root.path.is_absolute():
        raise StorageError("invalid_root")

    if ".." in root.path.parts:
        raise StorageError("invalid_root")

    if root.path == Path("/"):
        raise StorageError("invalid_root")

    return root


@contextmanager
def open_storage_directory(root, relative_path, kind):
    """Open every path component without following symlinks."""

    root = validate_root(root, kind)
    relative_path = normalize_relative_path(relative_path)

    fd = None

    try:
        fd = os.open("/", DIRECTORY_FLAGS)

        parts = list(root.path.parts[1:])

        if relative_path:
            parts.extend(relative_path.split("/"))

        for component in parts:
            next_fd = os.open(
                component,
                DIRECTORY_FLAGS,
                dir_fd=fd,
            )

            os.close(fd)
            fd = next_fd

    except OSError as exc:
        if fd is not None:
            os.close(fd)

        raise StorageError(
            "directory_unavailable"
        ) from exc

    try:
        yield fd
    finally:
        os.close(fd)


def list_storage_directories(root, relative_path, kind):
    """Return only real directories, never files or symlinks."""

    result = []

    with open_storage_directory(
        root, relative_path, kind
    ) as fd:

        for name in os.listdir(fd):
            if COMPONENT_RE.fullmatch(name) is None:
                continue

            try:
                info = os.stat(
                    name,
                    dir_fd=fd,
                    follow_symlinks=False,
                )
            except OSError:
                continue

            if stat.S_ISDIR(info.st_mode):
                result.append(name)

    return sorted(result, key=str.casefold)


def inspect_storage_directory(
    root, relative_path, kind
):
    """Inspect filesystem capacity and apparent access."""

    with open_storage_directory(
        root, relative_path, kind
    ) as fd:

        info = os.fstatvfs(fd)

        readable = os.access(
            ".",
            os.R_OK | os.X_OK,
            dir_fd=fd,
            effective_ids=True,
        )

        writable = (
            root.writable
            and not bool(
                info.f_flag & getattr(os, "ST_RDONLY", 1)
            )
            and os.access(
                ".",
                os.W_OK | os.X_OK,
                dir_fd=fd,
                effective_ids=True,
            )
        )

        return {
            "available": True,
            "readable": readable,
            "writable": writable,
            "total_bytes": (
                info.f_blocks * info.f_frsize
            ),
            "free_bytes": (
                info.f_bavail * info.f_frsize
            ),
        }
