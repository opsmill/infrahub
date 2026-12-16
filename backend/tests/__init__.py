import builtins

from rich import inspect as rinspect
from rich import print as rprint

builtins.rinspect = rinspect  # ty: ignore[missing-attribute]
builtins.rprint = rprint  # ty: ignore[missing-attribute]
