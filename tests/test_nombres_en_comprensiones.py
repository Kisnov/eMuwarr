"""On Python 3.12, which README accepts, a comprehension's variable can hide the module's name (or a builtin) in
the other comprehensions of that function: `{t: … for t in …}` left `[t(x) for x in …]` with an UnboundLocalError, and
GET /api/settings answered 500. CI runs a newer Python, where it doesn't happen, so the clash is looked for in the
source."""
from __future__ import annotations

import ast
import builtins
import pathlib

import pytest

RAIZ = pathlib.Path(__file__).resolve().parents[1]
COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp)
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _own_comprehensions(function: ast.AST) -> list[ast.AST]:
    """Those of `function` itself, not of the functions inside it."""
    found, pending = [], list(ast.iter_child_nodes(function))
    while pending:
        node = pending.pop()
        if isinstance(node, (*FUNCTIONS, ast.Lambda, ast.ClassDef)):
            continue
        if isinstance(node, COMPREHENSIONS):
            found.append(node)
        pending.extend(ast.iter_child_nodes(node))
    return found


def _names(node: ast.AST, context: type) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, context)}


def _module_names(tree: ast.Module) -> set[str]:
    """What the module defines, imports or assigns, also inside its own `try` and `if`."""
    names, pending = set(), list(tree.body)
    while pending:
        node = pending.pop()
        if isinstance(node, (*FUNCTIONS, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names |= {(a.asname or a.name).split(".")[0] for a in node.names}
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif not isinstance(node, (ast.Lambda, *COMPREHENSIONS, ast.GeneratorExp)):
            pending.extend(ast.iter_child_nodes(node))
    return names


def _clashes(source: str) -> list[str]:
    tree = ast.parse(source)
    module = set(dir(builtins)) | _module_names(tree)
    found = []
    for function in (n for n in ast.walk(tree) if isinstance(n, FUNCTIONS)):
        comprehensions = _own_comprehensions(function)
        variables = [_names(c, ast.Store) for c in comprehensions]
        for i, c in enumerate(comprehensions):
            uses = (_names(c, ast.Load) - variables[i]) & module
            others = set().union(*(v for j, v in enumerate(variables) if j != i))
            found += [f"{function.name}:{c.lineno} {name}" for name in sorted(uses & others)]
    return found


@pytest.mark.parametrize("module, name", [
    ("from i18n import t", "t"),
    ("def t(x): return x", "t"),
    ("K = 1", "K"),
    ("try:\n    import t\nexcept ImportError:\n    t = None", "t"),
    ("", "id"),  # a builtin
])
def test_the_check_sees_the_clash(module, name):
    function = "\ndef f(xs):\n    return {%s: 1 for %s in xs}, [(" + name + ", x) for x in xs]"
    assert [c.split()[1] for c in _clashes(module + function % (name, name))] == [name]
    assert _clashes(module + function % ("i", "i")) == []


def test_no_comprehension_hides_a_name_that_another_one_uses():
    files = [*RAIZ.glob("emuwarez_uploadrr/**/*.py"), *RAIZ.glob("uploadrr/src/**/*.py"), RAIZ / "uploadrr" / "upload.py"]
    clashes = {str(f.relative_to(RAIZ)): c for f in files if (c := _clashes(f.read_text(encoding="utf-8")))}
    assert not clashes, "Rename the comprehension's variable"
