import builtins

from rich import inspect as rinspect
from rich import print as rprint

builtins.rinspect = rinspect
builtins.rprint = rprint

pytest_plugins = ["pytester"]
