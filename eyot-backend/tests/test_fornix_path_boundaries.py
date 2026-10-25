"""Path and race probes assert that outside content is never read or changed."""

import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import settings
from app.core.fornix_paths import normalize_parent
from app.schemas.fornix_file import FornixFileCreate, FornixFileUpdate
from app.services import fornix_sync as mirror


@pytest.fixture(autouse=True)
def isolated_mirror(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "FORNIX_ROOT", str(tmp_path / "mirror"))


@pytest.mark.parametrize("name", ["", " ", ".", "..", "/absolute", "a/b", "a\\b", "a\0b", "../escape"])
def test_create_and_rename_reject_non_component_names(name):
    for schema, payload in [(FornixFileCreate, {"workspace_id": "ws", "name": name}),
                            (FornixFileUpdate, {"name": name})]:
        with pytest.raises(ValidationError):
            schema.model_validate(payload)


@pytest.mark.parametrize("parent", ["/../outside", "/docs/./nested", "a\\b", "/docs//nested", "//server", "a\0b"])
def test_parent_paths_cannot_smuggle_components(parent):
    with pytest.raises(ValueError):
        normalize_parent(parent)


def test_logical_parent_and_normal_file_lifecycle():
    assert normalize_parent("/docs") == "/docs"
    mirror.sync_write("ws", None, "docs", content=None, is_directory=True)
    mirror.sync_write("ws", "/docs", "plan.md", content="hello", is_directory=False)
    assert mirror.sync_read("ws", "/docs", "plan.md") == "hello"
    mirror.sync_move("ws", "/docs", "plan.md", None, "renamed.md")
    assert mirror.sync_read("ws", None, "renamed.md") == "hello"
    mirror.sync_remove("ws", None, "renamed.md")
    with pytest.raises(FileNotFoundError):
        mirror.sync_read("ws", None, "renamed.md")


@pytest.mark.parametrize("level", ["root", "workspace", "shared", "parent", "leaf"])
def test_symlink_read_write_and_remove_never_reach_outside(tmp_path, level):
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "secret.md"
    secret.write_text("outside sentinel")
    mirror.sync_write("ws", None, "docs", content=None, is_directory=True)
    root = Path(settings.FORNIX_ROOT)
    if level == "root":
        root.rename(root.with_name("saved-root"))
        root.symlink_to(outside, target_is_directory=True)
        parent, name = None, "secret.md"
    elif level == "workspace":
        (root / "ws").rename(root / "saved-ws")
        (root / "ws").symlink_to(outside, target_is_directory=True)
        parent, name = None, "secret.md"
    elif level == "shared":
        (root / "ws/shared").rename(root / "ws/saved-shared")
        (root / "ws/shared").symlink_to(outside, target_is_directory=True)
        parent, name = None, "secret.md"
    elif level == "parent":
        (root / "ws/shared/docs").rmdir()
        (root / "ws/shared/docs").symlink_to(outside, target_is_directory=True)
        parent, name = "/docs", "secret.md"
    else:
        (root / "ws/shared/secret.md").symlink_to(secret)
        parent, name = None, "secret.md"
    for operation in [lambda: mirror.sync_read("ws", parent, name),
                      lambda: mirror.sync_write("ws", parent, name, content="forged", is_directory=False),
                      lambda: mirror.sync_remove("ws", parent, name)]:
        with pytest.raises((ValueError, OSError)):
            operation()
        assert secret.read_text() == "outside sentinel"


def test_move_validates_both_source_and_destination(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "secret.md"
    secret.write_text("sentinel")
    mirror.sync_write("ws", None, "source.md", content="owned", is_directory=False)
    (Path(mirror.mirror_root("ws")) / "unsafe").symlink_to(outside, target_is_directory=True)
    with pytest.raises(OSError):
        mirror.sync_move("ws", None, "source.md", "/unsafe", "secret.md")
    with pytest.raises(OSError):
        mirror.sync_move("ws", "/unsafe", "secret.md", None, "destination.md")
    assert secret.read_text() == "sentinel"
    assert mirror.sync_read("ws", None, "source.md") == "owned"


def test_parent_swapped_to_symlink_during_open_is_rejected(tmp_path, monkeypatch):
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "secret.md"
    secret.write_text("sentinel")
    mirror.sync_write("ws", None, "docs", content=None, is_directory=True)
    directory = Path(mirror.mirror_root("ws")) / "docs"
    original_open = os.open

    def racing_open(path, flags, *args, **kwargs):
        if path == "docs":
            directory.rename(directory.with_name("original-docs"))
            directory.symlink_to(outside, target_is_directory=True)
        return original_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", racing_open)
    with pytest.raises(OSError):
        mirror.sync_write("ws", "/docs", "secret.md", content="forged", is_directory=False)
    assert secret.read_text() == "sentinel"


def test_final_component_swap_cannot_truncate_outside_file(tmp_path, monkeypatch):
    outside = tmp_path / "sentinel.md"
    outside.write_text("sentinel")
    mirror.sync_write("ws", None, "owned.md", content="before", is_directory=False)
    target = Path(mirror.mirror_root("ws")) / "owned.md"
    original_replace = os.replace

    def racing_replace(source, destination, **kwargs):
        target.unlink()
        target.symlink_to(outside)
        return original_replace(source, destination, **kwargs)

    monkeypatch.setattr(os, "replace", racing_replace)
    mirror.sync_write("ws", None, "owned.md", content="after", is_directory=False)
    assert outside.read_text() == "sentinel"
    assert not target.is_symlink()
    assert target.read_text() == "after"


def test_recursive_remove_refuses_nested_symlink(tmp_path):
    outside = tmp_path / "sentinel.md"
    outside.write_text("sentinel")
    mirror.sync_write("ws", None, "docs", content=None, is_directory=True)
    (Path(mirror.mirror_root("ws")) / "docs/link.md").symlink_to(outside)
    with pytest.raises(ValueError):
        mirror.sync_remove("ws", None, "docs")
    assert outside.read_text() == "sentinel"


async def test_file_api_rejects_unsafe_names_before_db_or_disk_write(client, workspace_factory, session):
    response = client.post("/api/v1/auth/register", json={
        "username": "file-boundary-owner", "email": "file-boundary@test.invalid", "password": "synthetic-password",
    })
    assert response.status_code == 201, response.text
    auth_token = response.json()["access_token"]
    workspace = await workspace_factory()
    await session.commit()
    for name in ("/absolute", "../escape", "a/b", "a\\b"):
        response = client.post(f"/api/v1/central-hubs/{workspace.id}/files",
                               headers={"Authorization": f"Bearer {auth_token}"},
                               json={"workspace_id": workspace.id, "name": name, "content": "forged"})
        assert response.status_code == 422, response.text
