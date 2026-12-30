from __future__ import annotations

import hashlib
from contextlib import contextmanager
from enum import Enum, EnumMeta
from pathlib import Path
from re import finditer
from types import NoneType, UnionType
from typing import TYPE_CHECKING, Any, TypeVar, Union, get_args, get_origin

if TYPE_CHECKING:
    from collections.abc import Generator

    from infrahub.log import InfrahubLogger

KWARGS_TO_DROP = ["session"]
AnyClass = TypeVar("AnyClass", bound=type)


def unwrap_optional(annotation: object) -> object:
    """Return X for a union of X and None in either order, leaving other annotations unchanged."""
    if get_origin(annotation) in {Union, UnionType}:
        args = get_args(annotation)
        if len(args) == 2 and NoneType in args:
            return args[1] if args[0] is NoneType else args[0]
    return annotation


@contextmanager
def log_exception_guard(log: InfrahubLogger, message: str) -> Generator[None]:
    """Run the block, logging any exception it raises and absorbing it instead of propagating.

    Use where a failure in the block must not abort the caller and logging the error is the only
    required reaction; a block that has to recover from the failure must handle it explicitly.
    """
    try:
        yield
    except Exception:
        log.exception(message)


def get_fixtures_dir() -> Path:
    """Get the directory which stores fixtures that are common to multiple unit/integration tests."""
    here = Path(__file__).parent.resolve()
    return here.parent / "tests" / "fixtures"


def get_models_dir() -> Path:
    """Get the directory which stores additional models."""
    here = Path(__file__).parent.resolve()
    return here.parent.parent / "models"


def find_first_file_in_directory(directory: Path) -> Path | None:
    """Return the first file by name, leaving out the `.git` file that a Git worktree has in place of a directory."""
    return next((f.resolve() for f in sorted(directory.iterdir()) if f.is_file() and f.name != ".git"), None)


def extract_camelcase_words(camel_case: str) -> list[str]:
    """Extract the namespace and the name for a kind given its camel-case form."""
    matches = finditer(r".+?(?:(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|$)", camel_case)
    return [m.group(0) for m in matches]


def format_label(slug: str) -> str:
    return " ".join([word.title() for word in slug.split("_")])


class MetaEnum(EnumMeta):
    def __contains__(cls, value: Any) -> bool:
        try:
            cls(value)
        except ValueError:
            return False
        return True


class BaseEnum(Enum, metaclass=MetaEnum):
    pass


class InfrahubNumberEnum(int, BaseEnum):
    @classmethod
    def available_types(cls) -> list[int]:
        return [cls.__members__[member].value for member in list(cls.__members__)]

    def get_hash(self) -> str:
        return hashlib.md5(str(self.value).encode(), usedforsecurity=False).hexdigest()


class InfrahubStringEnum(str, BaseEnum):
    @classmethod
    def available_types(cls) -> list[str]:
        return [cls.__members__[member].value for member in list(cls.__members__)]

    def get_hash(self) -> str:
        return hashlib.md5(self.value.encode(), usedforsecurity=False).hexdigest()


def get_nested_dict(nested_dict: dict[str, Any], keys: list[str]) -> dict[str, Any]:
    current_level = nested_dict
    for key in keys:
        # Check if the key exists and leads to a dictionary
        if isinstance(current_level, dict) and key in current_level:
            current_level = current_level[key]
        else:
            return {}
    return current_level if isinstance(current_level, dict) else {}


def get_all_subclasses[AnyClass: type](cls: AnyClass) -> list[AnyClass]:
    """Recursively get all subclasses of the given class."""
    subclasses: list[AnyClass] = []
    for subclass in cls.__subclasses__():
        subclasses.append(subclass)
        subclasses.extend(get_all_subclasses(subclass))
    return subclasses


def has_any_key(data: dict[str, Any], keys: list[str]) -> bool:
    """Recursively check if any of the specified keys exist in the dictionary at any level.

    Args:
        data: The dictionary to search through
        keys: List of key names to search for

    Returns:
        True if any of the keys are found at any level of the dictionary, False otherwise

    """
    for key, value in data.items():
        if key in keys:
            return True
        if isinstance(value, dict) and has_any_key(data=value, keys=keys):
            return True
    return False
