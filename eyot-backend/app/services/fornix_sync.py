"""Fornix mirror I/O anchored to directory descriptors, never symlink targets.

The configured root is platform-owned. Workspace paths and leaves are opened
relative to existing descriptors with O_NOFOLLOW. Atomic file replacement
also prevents a final-component swap from truncating an outside inode.
"""
from __future__ import annotations

import errno
import os
import stat
from contextlib import contextmanager
from pathlib import Path
from secrets import token_hex

from app.core.config import settings
from app.core.fornix_paths import normalize_parent, validate_component

_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def is_path_error(exc: Exception) -> bool:
    return isinstance(exc, ValueError) or (
        isinstance(exc, OSError) and exc.errno in {errno.ELOOP, errno.ENOTDIR}
    )


def mirror_root(workspace_id: str) -> str:
    validate_component(workspace_id)
    return str(Path(settings.FORNIX_ROOT) / workspace_id / "shared")


def mirror_abs_path(workspace_id: str, parent_path: str | None, name: str) -> str:
    """Display/test path only; disk I/O must use the descriptor operations."""
    validate_component(name)
    parent = normalize_parent(parent_path)
    return str(Path(mirror_root(workspace_id)) / (parent or "").lstrip("/") / name)


@contextmanager
def _parent_fd(workspace_id: str, parent_path: str | None, *, create: bool):
    validate_component(workspace_id)
    parent = normalize_parent(parent_path)
    root = Path(settings.FORNIX_ROOT).absolute()
    if create:
        # Parents of this administrator-selected root are platform-owned.
        root.parent.mkdir(parents=True, exist_ok=True)
        try:
            root.mkdir(mode=0o700)
        except FileExistsError:
            pass
    descriptors = [os.open(root, _DIR_FLAGS)]
    try:
        components = [workspace_id, "shared", *((parent or "").strip("/").split("/") if parent else [])]
        for component in components:
            if create:
                try:
                    os.mkdir(component, mode=0o700, dir_fd=descriptors[-1])
                except FileExistsError:
                    pass
            descriptors.append(os.open(component, _DIR_FLAGS, dir_fd=descriptors[-1]))
        yield descriptors[-1]
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def _entry_stat(directory: int, name: str):
    result = os.stat(name, dir_fd=directory, follow_symlinks=False)
    if stat.S_ISLNK(result.st_mode):
        raise ValueError("Symbolic links are forbidden in the file mirror")
    if not (stat.S_ISREG(result.st_mode) or stat.S_ISDIR(result.st_mode)):
        raise ValueError("Only regular files and directories are supported")
    return result


def sync_read(workspace_id: str, parent_path: str | None, name: str) -> str:
    validate_component(name)
    with _parent_fd(workspace_id, parent_path, create=False) as parent:
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=parent)
        with os.fdopen(descriptor, "r", encoding="utf-8") as file:
            metadata = os.fstat(file.fileno())
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
                raise ValueError("Only a regular, single-link file may be read")
            return file.read()


def sync_write(workspace_id: str, parent_path: str | None, name: str, *,
               content: str | None, is_directory: bool) -> None:
    validate_component(name)
    with _parent_fd(workspace_id, parent_path, create=True) as parent:
        try:
            _entry_stat(parent, name)
        except FileNotFoundError:
            pass
        if is_directory:
            try:
                os.mkdir(name, mode=0o700, dir_fd=parent)
            except FileExistsError:
                descriptor = os.open(name, _DIR_FLAGS, dir_fd=parent)
                os.close(descriptor)
            return
        temporary = ".eyot-write-" + token_hex(16)
        try:
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                                 mode=0o600, dir_fd=parent)
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                file.write(content or "")
            os.replace(temporary, name, src_dir_fd=parent, dst_dir_fd=parent)
        finally:
            try:
                os.unlink(temporary, dir_fd=parent)
            except FileNotFoundError:
                pass


def sync_move(workspace_id: str, src_parent_path: str | None, src_name: str,
              dst_parent_path: str | None, dst_name: str) -> None:
    validate_component(src_name)
    validate_component(dst_name)
    with _parent_fd(workspace_id, src_parent_path, create=False) as source:
        _entry_stat(source, src_name)
        with _parent_fd(workspace_id, dst_parent_path, create=True) as destination:
            try:
                _entry_stat(destination, dst_name)
            except FileNotFoundError:
                pass
            os.rename(src_name, dst_name, src_dir_fd=source, dst_dir_fd=destination)


def _remove_entry(parent: int, name: str) -> None:
    metadata = _entry_stat(parent, name)
    if stat.S_ISDIR(metadata.st_mode):
        descriptor = os.open(name, _DIR_FLAGS, dir_fd=parent)
        try:
            for child in os.listdir(descriptor):
                _remove_entry(descriptor, child)
        finally:
            os.close(descriptor)
        os.rmdir(name, dir_fd=parent)
    else:
        os.unlink(name, dir_fd=parent)


def sync_remove(workspace_id: str, parent_path: str | None, name: str) -> None:
    validate_component(name)
    try:
        with _parent_fd(workspace_id, parent_path, create=False) as parent:
            _remove_entry(parent, name)
    except FileNotFoundError:
        return
