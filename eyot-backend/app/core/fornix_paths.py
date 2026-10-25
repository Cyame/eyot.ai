"""Canonical logical paths; names are single POSIX components."""


def validate_component(value: str) -> str:
    if (
        not isinstance(value, str) or not value.strip() or value in {".", ".."}
        or any(char in value for char in ("/", "\\", "\0")) or len(value.encode("utf-8")) > 255
    ):
        raise ValueError("File name must be a non-empty single path component")
    return value


def normalize_parent(value: str | None) -> str | None:
    if value in (None, "", "/"):
        return None
    if not isinstance(value, str) or "//" in value:
        raise ValueError("Invalid logical parent path")
    clean = value.removeprefix("/").removesuffix("/")
    parts = clean.split("/")
    for part in parts:
        validate_component(part)
    return "/" + "/".join(parts)


def split_file_path(value: str) -> tuple[str | None, str]:
    if not isinstance(value, str) or value.startswith("/") or value.endswith("/"):
        raise ValueError("A hub file path must be relative")
    parts = value.split("/")
    for part in parts:
        validate_component(part)
    return normalize_parent("/".join(parts[:-1])), parts[-1]
