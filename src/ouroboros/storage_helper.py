"""Shared utilities for storing data in the repository."""
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger(__name__)


def _resolve_repo_path(repo_root: Path, *parts: str) -> Path:
    """Resolve a repository‑relative path."""
    return repo_root.joinpath(*parts)


def _ensure_parent_dirs(path: Path) -> None:
    """Ensure the parent directory of `path` exists."""
    path.parent.mkdir(parents=True, exist_ok=True)


def _atomic_write_content(path: Path, content: str) -> None:
    """Atomically write `content` to `path` using a temporary file."""
    temp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            delete=False,
        ) as tmp:
            temp_path = Path(tmp.name)
            tmp.write(content)
        os.replace(temp_path, path)
    except Exception:
        if temp_path is not None:
            try:
                temp_path.unlink()
            except FileNotFoundError:
                pass
        raise


def load_json_file(repo_root: Path, filename: str, default: Any = None) -> Any:
    """Load JSON data from a repository‑relative file.

    This function reads and parses a JSON file located at `repo_root / filename`.
    Parent directories of the target file are created if they do not exist.

    Concurrency:
        The file read is not atomic. If concurrent writers may be modifying the
        file, callers should implement their own locking or be prepared to handle
        partial/corrupted reads (which will result in `default` being returned).

    Corruption handling:
        Any OSError (e.g., permission issues, file deleted mid-read) or
        JSONDecodeError (malformed JSON) is caught, logged as a warning, and
        `default` is returned. The original file is left untouched.

    Args:
        repo_root: The root directory of the repository (as a Path).
        filename: Repository-relative path to the JSON file (e.g., "data/backlog.json").
        default: Value to return if the file does not exist or cannot be parsed.
            Defaults to None.

    Returns:
        The parsed JSON data (dict, list, or other JSON-serializable type), or
        `default` if the file is missing, unreadable, or contains invalid JSON.

    Example:
        >>> data = load_json_file(Path("/repo"), "config.json", default={})
    """
    path = _resolve_repo_path(repo_root, filename)
    _ensure_parent_dirs(path)
    if not path.exists():
        return default
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        log.warning("Failed to load JSON file %s: %s", path, e)
        return default


def write_json_file(repo_root: Path, filename: str, data: Any) -> Path:
    """Write `data` as JSON to a repository‑relative file atomically.

    This function serializes `data` to JSON and writes it to `repo_root / filename`
    using an atomic write pattern (temporary file + os.replace). Parent directories
    are created if they do not exist. The JSON is formatted with `ensure_ascii=False`
    and `indent=2` for readability.

    Concurrency guarantees:
        The atomic replacement (os.replace) ensures that readers will never see a
        partially written file—they see either the old content or the new content.
        However, this does NOT provide locking for concurrent writers. If multiple
        processes/threads call this function simultaneously for the same file, the
        last write wins and earlier writes may be lost. Callers requiring
        mutual exclusion must implement their own locking.

    Corruption handling:
        If any error occurs during serialization or writing, the temporary file is
        cleaned up and the original file (if any) remains unchanged. Exceptions
        propagate to the caller.

    Args:
        repo_root: The root directory of the repository (as a Path).
        filename: Repository-relative path to the JSON file (e.g., "data/backlog.json").
        data: JSON-serializable data to write (dict, list, str, int, float, bool, None).

    Returns:
        Path: The final absolute path that was written to.

    Raises:
        OSError: If the file cannot be written (e.g., permission denied, disk full).
        TypeError: If `data` contains non-JSON-serializable objects.
        json.JSONEncodeError: If `data` cannot be serialized to JSON.

    Example:
        >>> path = write_json_file(Path("/repo"), "output.json", {"key": "value"})
    """
    path = _resolve_repo_path(repo_root, filename)
    _ensure_parent_dirs(path)
    content = json.dumps(data, ensure_ascii=False, indent=2)
    _atomic_write_content(path, content)
    return path

def trim_list(lst: list[Any], max_size: int) -> list[Any]:
    """Trim a list to a maximum size while preserving order.

    Returns a new list containing the first `max_size` elements.
    If `lst` is shorter than or equal to `max_size`, it is returned unchanged.
    """
    if max_size < 0:
        raise ValueError("max_size must be non-negative")
    return lst[:max_size]

def trim_json_list(repo_root: Path, filename: str, max_size: int, list_key: Optional[str] = None) -> None:
    """Ensure that the list stored in a JSON file is bounded by `max_size`.

    This function reads the JSON file at `repo_root / filename`, locates the target
    list (either at the root level or under `list_key` within a JSON object), and
    trims it to at most `max_size` elements while preserving order (keeps the first
    `max_size` elements). If the list was already within the limit, no write occurs.
    If trimming was necessary, the updated data is written back atomically.

    Concurrency:
        The read-modify-write cycle is NOT atomic across the entire operation.
        Race conditions are possible if multiple callers execute this function
        concurrently for the same file. Callers requiring serialization must
        implement their own locking.

    Corruption handling:
        Uses `load_json_file` internally. If the file does not exist or contains
        invalid JSON, `load_json_file` returns None and this function silently
        returns without raising. If the file exists but the data structure does
        not match expectations (e.g., not a dict when `list_key` is provided),
        a TypeError is raised.

    Args:
        repo_root: The root directory of the repository (as a Path).
        filename: Repository-relative path to the JSON file (e.g., "data/metrics.json").
        max_size: Maximum allowed number of elements in the list. Must be non-negative.
        list_key: Optional key in the JSON object where the list is stored.
            If None, the JSON file itself is expected to be a list.
            If provided, the file must contain a JSON object with this key holding a list.

    Returns:
        None

    Raises:
        TypeError: If the data type does not match the expectation:
            - When list_key is provided but the file does not contain a JSON object.
            - When list_key is None but the file does not contain a list.
            - When list_key is provided but the key is missing or does not hold a list.
        ValueError: If max_size is negative (propagated from trim_list).

    Example:
        >>> trim_json_list(Path("/repo"), "backlog.json", 100, list_key="items")
        >>> trim_json_list(Path("/repo"), "simple_list.json", 50)  # root-level list
    """
    data = load_json_file(repo_root, filename)
    if data is None:
        # File does not exist or cannot be parsed; nothing to trim.
        return

    if list_key is not None:
        if not isinstance(data, dict):
            raise TypeError(
                f"Expected a JSON object in {filename} when list_key is provided"
            )
        lst = data.get(list_key)
        if lst is None or not isinstance(lst, list):
            # No list present; nothing to trim.
            return
        trimmed = trim_list(lst, max_size)
        if trimmed != lst:
            data[list_key] = trimmed
            write_json_file(repo_root, filename, data)
    else:
        if not isinstance(data, list):
            raise TypeError(
                f"Expected a list in {filename} when list_key is None"
            )
        trimmed = trim_list(data, max_size)
        if trimmed != data:
            write_json_file(repo_root, filename, trimmed)

def extract_items(data: Any, key: str = "items", ensure: bool = False) -> list:
    """Extract items from data, handling both legacy bare-list and modern dict formats.

    This pure function (no I/O) accepts data that may be either:
    - A legacy bare list (e.g., `[1, 2, 3]`)
    - A modern dict with an `items` key (e.g., `{"items": [1, 2, 3]}`)

    Concurrency:
        Pure function with no side effects (unless `ensure=True`). Thread-safe
        when `ensure=False`. When `ensure=True`, the caller must ensure `data`
        is not shared across threads without synchronization, as the dict is mutated.

    Corruption handling:
        For any non-list, non-dict input, or when the expected key is missing or
        does not hold a list, an empty list is returned (unless `ensure=True`,
        in which case the dict is mutated to add the key with an empty list).

    Args:
        data: The data to extract items from. Can be a list, dict, or any type.
        key: The key to look for in dict format (default: "items").
        ensure: If True and data is a dict, guarantees the key exists with a list
            value by mutating `data` (adds empty list if missing/invalid).
            If False, never mutates `data`.

    Returns:
        list: The extracted items. Returns the original list if data is a bare list.
            Returns the list under `key` if data is a dict with a valid list.
            Returns an empty list for all other cases (unless `ensure=True` mutates).

    Note:
        When `ensure=True`, this function has a mutation side effect on the passed
        `data` dict. Callers should be aware that the original dict is modified.

    Example:
        >>> extract_items([1, 2, 3])
        [1, 2, 3]
        >>> extract_items({"items": [4, 5]})
        [4, 5]
        >>> extract_items({"other": "data"})
        []
        >>> d = {}; extract_items(d, ensure=True); d
        {'items': []}
    """
    # Handle legacy bare list format
    if isinstance(data, list):
        return data
    
    # Handle modern dict format
    if not isinstance(data, dict):
        return []
    
    items = data.get(key)
    if isinstance(items, list):
        return items
    
    # Missing or invalid items list
    if ensure:
        data[key] = []
        return data[key]
    
    return []

def extract_snapshots(data: Any, key: str = "snapshots") -> Optional[list]:
    """Extract snapshots from data, handling legacy bare-list and modern dict formats.

    This pure function (no I/O) accepts data that may be either:
    - A legacy bare list (e.g., `[snap1, snap2]`)
    - A modern dict with a `snapshots` key (e.g., `{"snapshots": [snap1, snap2]}`)

    Unlike `extract_items`, this function returns None (not an empty list) when the
    data is invalid or the key is missing, allowing callers to distinguish between
    "no snapshots stored" (empty list) and "invalid/missing data" (None).

    Concurrency:
        Pure function with no side effects. Thread-safe.

    Corruption handling:
        For any non-list, non-dict input, or when the expected key is missing or
        does not hold a list, None is returned.

    Args:
        data: The data to extract snapshots from. Can be a list, dict, or any type.
        key: The key to look for in dict format (default: "snapshots").

    Returns:
        list or None: The extracted snapshots list if found and valid.
            Returns the original list if data is a bare list.
            Returns the list under `key` if data is a dict with a valid list.
            Returns None for all other cases (invalid type, missing key, non-list value).

    Example:
        >>> extract_snapshots([{"id": 1}, {"id": 2}])
        [{'id': 1}, {'id': 2}]
        >>> extract_snapshots({"snapshots": [{"id": 3}]})
        [{'id': 3}]
        >>> extract_snapshots({"other": "data"}) is None
        True
        >>> extract_snapshots("invalid") is None
        True
    """
    if isinstance(data, list):
        return data
    
    if isinstance(data, dict):
        snapshots = data.get(key)
        if isinstance(snapshots, list):
            return snapshots
    
    return None
