"""Repair single-edit bugs with no model: mutate, run the failing tests, keep what passes.

Given a tree with failing tests, this finds the lines those tests run, applies
one small edit at a time from a fixed list, and accepts an edit only when every
failing test of a test file passes and no other test stops passing.

THE LIST WAS WRITTEN BEFORE ANYTHING WAS SCORED, from published counts of how
people fix bugs, not from this repository's own bugs. Do not add an edit because
a bench task needs it: that turns the score into a memory test.

- TSSB-3M (Richter & Wehrheim, MSR 2022), 3M single-statement fixes from Python
  projects: https://github.com/cedricrupb/TSSB3M. Its counts per pattern are the
  priors below, in thousands (TSSB-3M column, read 2026-12-24).
- TBar (Liu et al., ISSTA 2019, https://arxiv.org/abs/1903.08409), 15 categories
  of fix template collected from earlier repair tools. It supplies what a
  one-statement data set cannot show: guards, moved and removed statements,
  changed returns and literals. It gives no Python counts, so those priors are
  set by hand: a guard is given the prior of "more specific if", which it is a
  longer spelling of, and the rest sit low, since deleting code is the easiest
  way to pass a test without fixing anything.

Fault localisation is Ochiai over executed lines (Abreu et al., 2007), using the
passing tests of the same files as contrast.

Nothing here reaches the network, and the live cycle does not call it. It runs
mutated code, so callers should jail it (bench/run.py does).
"""

from __future__ import annotations

import argparse
import ast
import difflib
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional, Sequence, Set, Tuple

# Thousands of fixes in TSSB-3M showing the pattern.
TSSB_PRIORS = {
    "change_identifier": 237, "change_operand": 174, "more_args": 150,
    "wrong_function_name": 134, "add_function_around": 117, "change_attribute": 104,
    "change_numeric": 97, "more_specific_if": 68, "add_method_call": 60,
    "add_elements": 57, "less_args": 50, "change_boolean": 37,
    "add_attribute_access": 32, "change_operator": 29, "wrong_caller": 25,
    "less_specific_if": 22, "change_keyword": 20, "change_unary": 15,
    "swap_args": 8, "change_constant_type": 6,
}
# Set by hand; see the module docstring.
TBAR_PRIORS = {
    "insert_guard": 68, "default_value": 60, "change_string": 40, "change_exception": 30,
    "catch_exception": 25, "change_return": 20, "move_statement": 8, "remove_statement": 6,
}
PRIORS = {**TSSB_PRIORS, **TBAR_PRIORS}

COMPARE_SWAPS = {
    ast.Lt: ("<=", ">", ">="), ast.LtE: ("<", ">=", ">"), ast.Gt: (">=", "<", "<="),
    ast.GtE: (">", "<=", "<"), ast.Eq: ("!=", "in"), ast.NotEq: ("==", "not in"),
    ast.Is: ("is not", "=="), ast.IsNot: ("is", "!="), ast.In: ("not in", "=="),
    ast.NotIn: ("in", "!="),
}
OPERATOR_TEXT = {
    ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=", ast.Eq: "==", ast.NotEq: "!=",
    ast.Is: "is", ast.IsNot: "is not", ast.In: "in", ast.NotIn: "not in",
    ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.FloorDiv: "//",
    ast.Mod: "%", ast.BitOr: "|", ast.BitAnd: "&",
}
ARITHMETIC_SWAPS = {
    ast.Add: ("-", "*"), ast.Sub: ("+",), ast.Mult: ("/", "+", "//"), ast.Div: ("//", "*"),
    ast.FloorDiv: ("/",), ast.Mod: ("//",), ast.BitOr: ("&",), ast.BitAnd: ("|",),
}
# Names people mistake for each other, besides whatever the file itself offers.
TWIN_FUNCTIONS = [
    ("min", "max"), ("any", "all"), ("append", "extend"), ("startswith", "endswith"),
    ("find", "rfind"), ("index", "rindex"), ("split", "rsplit"), ("partition", "rpartition"),
    ("strip", "rstrip"), ("strip", "lstrip"), ("lstrip", "rstrip"), ("lower", "casefold"),
    ("lower", "upper"), ("add", "update"), ("remove", "discard"), ("match", "search"),
    ("search", "fullmatch"), ("match", "fullmatch"), ("sorted", "list"), ("isdigit", "isdecimal"),
    ("floor", "ceil"), ("time", "monotonic"), ("read", "readlines"), ("splitlines", "split"),
]
WRAPPERS = ("str", "int", "list", "len", "sorted", "set", "float", "tuple", "dict", "bool")
METHODS = ("strip()", "lower()", "copy()", "items()", "values()", "keys()", "resolve()")
GUARD_TYPES = ("str", "dict", "list")
COMMON_EXCEPTIONS = ("ValueError", "TypeError", "KeyError", "AttributeError", "OSError", "Exception")
EMPTY_VALUES = ("None", '""', "[]", "{}", "0", "False", "True")


@dataclass(frozen=True)
class Edit:
    """Replace source bytes [start, end) with text."""

    start: int
    end: int
    text: str
    op: str
    line: int
    rank: int = 0  # position among this op's variants at this place

    def apply(self, source: bytes) -> bytes:
        return source[:self.start] + self.text.encode("utf-8") + source[self.end:]


@dataclass
class Evidence:
    """What running the failing tests showed."""

    lines: Dict[str, Dict[int, float]] = field(default_factory=dict)  # file -> line -> suspicion
    exceptions: Set[str] = field(default_factory=set)
    modules: List[str] = field(default_factory=list)
    constants: List[object] = field(default_factory=list)


@dataclass
class Report:
    status: str = "no_failing_tests"
    failing: List[str] = field(default_factory=list)
    patches: List[dict] = field(default_factory=list)
    generated: int = 0
    tried: int = 0
    plausible: int = 0
    seconds: float = 0.0
    groups: List[dict] = field(default_factory=list)


# ------------------------------------------------------------------- the edits

class _Scope:
    """One function (or the module body) and the names an edit there may use."""

    def __init__(self, node: ast.AST, module: "Mutator") -> None:
        self.node = node
        self.stores: List[Tuple[int, str]] = []
        self.conditions: List[Tuple[int, str]] = []
        self.constants: Counter = Counter()
        self.returns: Counter = Counter()
        args = getattr(node, "args", None)
        if args:
            for a in [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]:
                if a is not None:
                    self.stores.append((node.lineno, a.arg))
        for sub in module.walk_scope(node):
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store):
                self.stores.append((sub.lineno, sub.id))
            elif isinstance(sub, (ast.If, ast.While, ast.IfExp)):
                self.conditions.append((sub.lineno, module.text(sub.test)))
            elif isinstance(sub, ast.Constant) and not isinstance(sub.value, bytes):
                self.constants[repr(sub.value)] += 1
            elif isinstance(sub, ast.Return) and isinstance(sub.value, (ast.Constant, ast.List, ast.Dict)):
                self.returns[module.text(sub.value)] += 1

    def names(self, line: int, limit: int = 8) -> List[str]:
        """Names bound at or before line, nearest first."""
        seen: Dict[str, int] = {}
        for at, name in self.stores:
            if at <= line and name != "_":
                seen[name] = max(at, seen.get(name, 0))
        return sorted(seen, key=lambda n: -seen[n])[:limit]


class Mutator:
    """Every single edit the list allows in one file."""

    def __init__(self, source: str, evidence: Optional[Evidence] = None) -> None:
        self.raw = source.encode("utf-8")
        self.tree = ast.parse(source)
        self.evidence = evidence or Evidence()
        self._offsets = [0]
        for line in self.raw.splitlines(keepends=True):
            self._offsets.append(self._offsets[-1] + len(line))
        self.parent: Dict[ast.AST, ast.AST] = {}
        for node in ast.walk(self.tree):
            for child in ast.iter_child_nodes(node):
                self.parent[child] = node
        self._scopes: Dict[ast.AST, _Scope] = {}
        self.functions: Dict[str, ast.AST] = {}
        self.attributes: Dict[str, Counter] = {}
        self.methods: Counter = Counter()
        self.strings: Counter = Counter()
        self.keywords: Dict[str, Counter] = {}
        module_names: Counter = Counter()
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.functions[node.name] = node
            elif isinstance(node, ast.Attribute):
                self.attributes.setdefault(self.text(node.value), Counter())[node.attr] += 1
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value) < 60:
                self.strings[node.value] += 1
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Attribute):
                    self.methods[node.func.attr] += 1
                name = self._callee(node)
                for kw in node.keywords:
                    if kw.arg:
                        self.keywords.setdefault(name, Counter())[f"{kw.arg}={self.text(kw.value)}"] += 1
        for stmt in self.tree.body:
            for alias in getattr(stmt, "names", []):
                if isinstance(alias, ast.alias):
                    module_names[(alias.asname or alias.name).split(".")[0]] += 1
        self.callables = list(dict.fromkeys(
            [n for n, f in self.functions.items() if isinstance(self.parent.get(f), ast.Module)]
            + list(module_names)))

    # -- positions

    def span(self, node: ast.AST) -> Tuple[int, int]:
        return (self._offsets[node.lineno - 1] + node.col_offset,
                self._offsets[node.end_lineno - 1] + node.end_col_offset)

    def text(self, node: ast.AST) -> str:
        start, end = self.span(node)
        return self.raw[start:end].decode("utf-8")

    def walk_scope(self, node: ast.AST) -> Iterator[ast.AST]:
        """Descendants that belong to this scope, not to a nested function."""
        stack = list(getattr(node, "body", []))
        while stack:
            cur = stack.pop()
            yield cur
            if not isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                stack.extend(ast.iter_child_nodes(cur))

    def scope(self, node: ast.AST) -> _Scope:
        cur = node
        while cur in self.parent:
            cur = self.parent[cur]
            if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
                break
        if cur not in self._scopes:
            self._scopes[cur] = _Scope(cur, self)
        return self._scopes[cur]

    @staticmethod
    def _callee(call: ast.Call) -> str:
        return getattr(call.func, "attr", None) or getattr(call.func, "id", "") or ""

    def _statement(self, node: ast.AST) -> Optional[ast.stmt]:
        while node is not None and not isinstance(node, ast.stmt):
            node = self.parent.get(node)
        return node

    def _in_loop(self, node: ast.AST) -> bool:
        while node in self.parent:
            node = self.parent[node]
            if isinstance(node, (ast.For, ast.While, ast.AsyncFor)):
                return True
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return False
        return False

    # -- generation

    def edits(self, lines: Set[int]) -> Iterator[Edit]:
        """Edits to code on these lines. Unparseable and no-op ones are dropped."""
        seen: Set[Tuple[int, int, str]] = set()
        ranks: Counter = Counter()
        for node in ast.walk(self.tree):
            line = getattr(node, "lineno", None)
            if line is None or isinstance(node, (ast.Import, ast.ImportFrom, ast.alias)):
                continue
            stmt = self._statement(node)
            if stmt is None or not self._touches(stmt, line, lines):
                continue
            if self._is_docstring(node):
                continue
            for start, end, text, op in self._node_edits(node):
                key = (start, end, text)
                if key in seen or self.raw[start:end].decode("utf-8", "replace") == text:
                    continue
                seen.add(key)
                rank = ranks[(start, op)]
                ranks[(start, op)] += 1
                yield Edit(start, end, text, op, line, rank)

    @staticmethod
    def _touches(stmt: ast.stmt, line: int, lines: Set[int]) -> bool:
        if line in lines:
            return True
        # A statement spread over lines reports only some of them as run. A
        # compound statement owns its header, not its body.
        body = getattr(stmt, "body", None)
        last = body[0].lineno - 1 if body and isinstance(body, list) else stmt.end_lineno
        return stmt.lineno <= line <= max(last, stmt.lineno) and any(
            n in lines for n in range(stmt.lineno, max(last, stmt.lineno) + 1))

    def _is_docstring(self, node: ast.AST) -> bool:
        return (isinstance(node, ast.Constant) and isinstance(node.value, str)
                and isinstance(self.parent.get(node), ast.Expr))

    def _node_edits(self, node: ast.AST) -> Iterator[Tuple[int, int, str, str]]:
        if isinstance(node, ast.expr):
            yield from self._expression_edits(node)
        if isinstance(node, ast.stmt):
            yield from self._statement_edits(node)
        if isinstance(node, ast.ExceptHandler):
            yield from self._handler_edits(node)

    def _expression_edits(self, node: ast.expr) -> Iterator[Tuple[int, int, str, str]]:
        start, end = self.span(node)
        text = self.text(node)
        parent = self.parent.get(node)
        scope = self.scope(node)
        loaded = isinstance(getattr(node, "ctx", ast.Load()), ast.Load)
        # Inside an f-string a replacement could collide with its quotes, and
        # older Pythons report wrong positions there.
        if self._inside_fstring(node):
            return

        if isinstance(node, ast.Name) and loaded:
            is_func = isinstance(parent, ast.Call) and parent.func is node
            if is_func:
                for other in self._similar_functions(node.id, self.callables):
                    yield start, end, other, "wrong_function_name"
            else:
                op = "change_operand" if isinstance(parent, (ast.Compare, ast.BinOp)) else "change_identifier"
                if isinstance(parent, ast.Attribute) and isinstance(self.parent.get(parent), ast.Call):
                    op = "wrong_caller"
                for other in scope.names(node.lineno):
                    if other != node.id:
                        yield start, end, other, op
                attrs = self.attributes.get(node.id, Counter())
                if not isinstance(parent, ast.Attribute):
                    for attr, _n in attrs.most_common(4):
                        yield start, end, f"{node.id}.{attr}", "add_attribute_access"

        if isinstance(node, ast.Attribute) and loaded:
            tail = end - len(node.attr.encode("utf-8"))
            if isinstance(parent, ast.Call) and parent.func is node:
                for other in self._similar_functions(node.attr, list(self.methods)):
                    yield tail, end, other, "wrong_function_name"
            else:
                others = [a for a, _n in self.attributes.get(self.text(node.value), Counter()).most_common()
                          if a != node.attr]
                for other in self._closest(node.attr, others, 5):
                    yield tail, end, other, "change_attribute"

        if isinstance(node, ast.Constant):
            yield from self._constant_edits(node, start, end, scope)

        if isinstance(node, ast.Compare):
            left = node.left
            for op, right in zip(node.ops, node.comparators):
                yield from self._operator_swap(left, right, op, COMPARE_SWAPS.get(type(op), ()))
                left = right
            for operand in [node.left, *node.comparators]:
                yield from self._operand_edits(operand, scope)
        if isinstance(node, ast.BinOp):
            yield from self._operator_swap(node.left, node.right, node.op,
                                           ARITHMETIC_SWAPS.get(type(node.op), ()))
            for operand in (node.left, node.right):
                yield from self._operand_edits(operand, scope)
        if isinstance(node, ast.BoolOp):
            word, other = ("and", "or") if isinstance(node.op, ast.And) else ("or", "and")
            for left, right in zip(node.values, node.values[1:]):
                gap_start, gap_end = self.span(left)[1], self.span(right)[0]
                gap = self.raw[gap_start:gap_end].decode("utf-8")
                yield gap_start, gap_end, re.sub(rf"\b{word}\b", other, gap, count=1), "change_operator"
            for value in node.values:
                rest = [self.text(v) for v in node.values if v is not value]
                yield start, end, f" {word} ".join(rest), (
                    "less_specific_if" if word == "and" else "more_specific_if")

        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.Not, ast.USub)):
            yield start, end, f"({self.text(node.operand)})", "change_unary"

        if isinstance(node, ast.Call):
            yield from self._call_edits(node, start, end, scope)

        if isinstance(node, (ast.List, ast.Tuple, ast.Set)) and loaded and node.elts:
            strings = all(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in node.elts)
            last = self.span(node.elts[-1])[1]
            pool = [repr(c) for c in self.evidence.constants if isinstance(c, str) is strings]
            for item in [*pool[:12], *([] if strings else scope.names(node.lineno, 5))]:
                yield last, last, f", {item}", "add_elements"
        if isinstance(node, ast.Dict) and node.values:
            last = self.span(node.values[-1])[1]
            for name in scope.names(node.lineno, 6):
                yield last, last, f', "{name}": {name}', "add_elements"

        if isinstance(node, ast.Subscript) and loaded and not isinstance(node.slice, ast.Slice):
            base, key = self.text(node.value), self.text(node.slice)
            yield start, end, f"{base}.get({key})", "default_value"
            for default in ('""', "0", "[]", "{}"):
                yield start, end, f"{base}.get({key}, {default})", "default_value"
        if isinstance(node, ast.Slice):
            low = self.text(node.lower) if node.lower else ""
            high = self.text(node.upper) if node.upper else ""
            if bool(low) != bool(high) and not node.step:
                yield start, end, f"{high}:{low}", "change_operand"
                bound = low or high
                flipped = bound[1:] if bound.startswith("-") else f"-{bound}"
                yield start, end, f"{flipped}:" if low else f":{flipped}", "change_operand"

        if self._is_value(node, parent) and not isinstance(node, (ast.Constant, ast.JoinedStr)):
            for wrapper in WRAPPERS:
                yield start, end, f"{wrapper}({text})", "add_function_around"
            safe = text if isinstance(node, (ast.Name, ast.Attribute, ast.Call, ast.Subscript)) else f"({text})"
            for method in METHODS:
                yield start, end, f"{safe}.{method}", "add_method_call"
            for default in ('""', "[]", "{}", "0"):
                yield start, end, f"({text} or {default})", "default_value"

        if self._is_condition(node, parent):
            yield start, end, f"not ({text})", "change_unary"
            extra = self._conditions(node, scope)
            for cond in extra:
                yield start, end, f"({text}) and {cond}", "more_specific_if"
            for cond in extra:
                yield start, end, f"({text}) or {cond}", "less_specific_if"

    def _operand_edits(self, operand: ast.expr, scope: _Scope) -> Iterator[Tuple[int, int, str, str]]:
        """Swap an operand that is not a plain name for a name in scope."""
        if isinstance(operand, (ast.Attribute, ast.Constant, ast.Call, ast.Subscript)):
            start, end = self.span(operand)
            for name in scope.names(operand.lineno, 6):
                yield start, end, name, "change_operand"

    def _operator_swap(self, left: ast.expr, right: ast.expr, op: ast.AST,
                       others: Sequence[str]) -> Iterator[Tuple[int, int, str, str]]:
        gap_start, gap_end = self.span(left)[1], self.span(right)[0]
        gap = self.raw[gap_start:gap_end].decode("utf-8")
        word = OPERATOR_TEXT.get(type(op))
        if not word or word not in gap:
            return
        for other in others:
            yield gap_start, gap_end, gap.replace(word, other, 1), "change_operator"

    def _constant_edits(self, node: ast.Constant, start: int, end: int,
                        scope: _Scope) -> Iterator[Tuple[int, int, str, str]]:
        value = node.value
        if isinstance(value, bool):
            yield start, end, str(not value), "change_boolean"
        elif isinstance(value, (int, float)):
            near = [value + 1, value - 1, 0, 1, -value, value * 2]
            near += [c for c in self.evidence.constants
                     if isinstance(c, (int, float)) and not isinstance(c, bool)][:6]
            for other in dict.fromkeys(near):
                if other != value:
                    yield start, end, repr(other), "change_numeric"
            yield start, end, repr(str(value)), "change_constant_type"
            yield start, end, "None", "change_constant_type"
        elif isinstance(value, str):
            pool = [c for c in self.evidence.constants if isinstance(c, str)] + list(self.strings)
            for other in self._closest(value, [p for p in dict.fromkeys(pool) if p != value], 6):
                yield start, end, repr(other), "change_string"
            if value:
                yield start, end, '""', "change_string"
            if re.fullmatch(r"-?\d+", value):
                yield start, end, value, "change_constant_type"
        elif value is None:
            for other in EMPTY_VALUES[1:]:
                yield start, end, other, "change_constant_type"

    def _call_edits(self, node: ast.Call, start: int, end: int,
                    scope: _Scope) -> Iterator[Tuple[int, int, str, str]]:
        args = [self.text(a) for a in node.args]
        kws = [f"{k.arg}={self.text(k.value)}" if k.arg else f"**{self.text(k.value)}" for k in node.keywords]
        func = self.text(node.func)
        name = self._callee(node)
        if len(args) == 1 and isinstance(node.args[0], ast.GeneratorExp) and not kws:
            return  # its text already carries the call's parentheses

        def call(a: Sequence[str], k: Sequence[str]) -> str:
            return f"{func}({', '.join([*a, *k])})"

        given = {k.arg for k in node.keywords}
        target = self.functions.get(name)
        params: List[str] = []
        if target is not None:
            params = [a.arg for a in [*target.args.args, *target.args.kwonlyargs] if a.arg not in ("self", "cls")]
        in_scope = scope.names(node.lineno, 8)
        for param in params:
            if param not in given:
                if param in in_scope:
                    yield start, end, call(args, [*kws, f"{param}={param}"]), "more_args"
                for value in ("True", "False", "None"):
                    yield start, end, call(args, [*kws, f"{param}={value}"]), "more_args"
        for kw, _n in self.keywords.get(name, Counter()).most_common(5):
            if kw.split("=", 1)[0] not in given:
                yield start, end, call(args, [*kws, kw]), "more_args"
        for other in in_scope:
            if other not in args:
                yield start, end, call([*args, other], kws), "more_args"
        for i in range(len(args)):
            yield start, end, call(args[:i] + args[i + 1:], kws), "less_args"
        for i in range(len(kws)):
            yield start, end, call(args, kws[:i] + kws[i + 1:]), "less_args"
        for i in range(len(args) - 1):
            swapped = [*args[:i], args[i + 1], args[i], *args[i + 2:]]
            yield start, end, call(swapped, kws), "swap_args"
        for i, k in enumerate(node.keywords):
            for param in params:
                if k.arg and param not in given:
                    renamed = [*kws[:i], f"{param}={self.text(k.value)}", *kws[i + 1:]]
                    yield start, end, call(args, renamed), "change_keyword"
        if isinstance(node.func, ast.Attribute) and node.func.attr in METHODS_WITHOUT_CALL and not args:
            yield start, end, self.text(node.func.value), "add_method_call"
        if isinstance(node.func, ast.Name) and node.func.id in WRAPPERS and len(args) == 1 and not kws:
            yield start, end, f"({args[0]})", "add_function_around"

    def _statement_edits(self, stmt: ast.stmt) -> Iterator[Tuple[int, int, str, str]]:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return
        start, end = self.span(stmt)
        line_start = self._offsets[stmt.lineno - 1]
        indent = self.raw[line_start:start].decode("utf-8")
        if indent.strip():
            return  # shares its line with other code
        scope = self.scope(stmt)
        in_function = isinstance(scope.node, (ast.FunctionDef, ast.AsyncFunctionDef))
        exits = self._exits(stmt, scope) if in_function else []

        # An elif cannot take a statement in front of it.
        if exits and not self._is_elif(stmt):
            header = stmt.test if isinstance(stmt, (ast.If, ast.While)) else (
                stmt.iter if isinstance(stmt, ast.For) else stmt)
            if not hasattr(stmt, "body") or header is not stmt:
                names = list(dict.fromkeys(
                    n.id for n in ast.walk(header)
                    if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
                    and n.id in {s for _l, s in scope.stores}))[:4]
                for how in ("not {0}", "{0} is None", *(f"not isinstance({{0}}, {t})" for t in GUARD_TYPES)):
                    for name in names:
                        for leave in exits:
                            yield start, start, f"if {how.format(name)}:\n{indent}    {leave}\n{indent}", "insert_guard"

        simple = not hasattr(stmt, "body")
        if simple and in_function:
            body = self.raw[start:end].decode("utf-8")
            if "\n" not in body:
                raised = [e for e in self.evidence.exceptions if e not in ("AssertionError", "Failed")]
                for exc in [*sorted(raised), "Exception"]:
                    for leave in ["pass", *exits[:2]]:
                        yield start, end, (f"try:\n{indent}    {body}\n{indent}except {exc}:\n"
                                           f"{indent}    {leave}"), "catch_exception"
        if isinstance(stmt, ast.Return):
            for value in [v for v, _n in scope.returns.most_common(3)] + list(EMPTY_VALUES):
                yield start, end, f"return {value}", "change_return"
        if simple and not isinstance(stmt, ast.Pass):
            yield start, end, "pass", "remove_statement"
        siblings = self._siblings(stmt)
        if siblings:
            index = siblings.index(stmt)
            if index + 1 < len(siblings):
                other = siblings[index + 1]
                o_start, o_end = self.span(other)
                if not isinstance(other, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)):
                    between = self.raw[end:o_start].decode("utf-8")
                    yield start, o_end, (self.raw[o_start:o_end].decode("utf-8") + between
                                         + self.raw[start:end].decode("utf-8")), "move_statement"

    def _handler_edits(self, node: ast.ExceptHandler) -> Iterator[Tuple[int, int, str, str]]:
        if node.type is None:
            return
        start, end = self.span(node.type)
        have = self.text(node.type)
        inner = have[1:-1].rstrip(", ") if isinstance(node.type, ast.Tuple) else have
        for exc in dict.fromkeys([*sorted(self.evidence.exceptions), *COMMON_EXCEPTIONS]):
            if exc not in inner.split(", "):
                yield start, end, f"({inner}, {exc})", "change_exception"

    # -- helpers for the generators

    def _inside_fstring(self, node: ast.AST) -> bool:
        while node in self.parent and not isinstance(node, ast.stmt):
            node = self.parent[node]
            if isinstance(node, ast.JoinedStr):
                return True
        return False

    def _is_value(self, node: ast.expr, parent: Optional[ast.AST]) -> bool:
        """An expression whose value goes somewhere: the places a cast is added."""
        if not isinstance(getattr(node, "ctx", ast.Load()), ast.Load):
            return False
        if isinstance(parent, (ast.Return, ast.Assign, ast.AnnAssign, ast.AugAssign)):
            return parent.value is node
        if isinstance(parent, ast.Call):
            return node in parent.args
        if isinstance(parent, (ast.For, ast.comprehension)):
            return parent.iter is node
        return isinstance(parent, (ast.keyword, ast.Compare, ast.BinOp))

    def _is_condition(self, node: ast.expr, parent: Optional[ast.AST]) -> bool:
        if isinstance(parent, (ast.If, ast.While, ast.IfExp)):
            return parent.test is node
        return isinstance(parent, ast.comprehension) and node in parent.ifs

    def _conditions(self, node: ast.expr, scope: _Scope) -> List[str]:
        """Conditions worth joining to this one: its own names first, then the scope's."""
        own = [n.id for n in ast.walk(node) if isinstance(n, ast.Name)
               and n.id in {s for _l, s in scope.stores}]
        names = list(dict.fromkeys([*own, *scope.names(node.lineno, 5)]))[:6]
        out: List[str] = []
        for how in ("{0}", "not {0}", "{0} is not None", *(f"isinstance({{0}}, {t})" for t in GUARD_TYPES)):
            out += [how.format(n) for n in names]
        here = self.text(node)
        out += [f"({c})" for _l, c in scope.conditions if c != here and "\n" not in c][:4]
        return out

    def _exits(self, stmt: ast.stmt, scope: _Scope) -> List[str]:
        """Ways to leave early here, the function's own way first."""
        out = ["continue"] if self._in_loop(stmt) else []
        returned = [v for v, _n in scope.returns.most_common(2)]
        return out + [f"return {v}" for v in dict.fromkeys([*returned, "None"])]

    def _is_elif(self, stmt: ast.stmt) -> bool:
        return isinstance(stmt, ast.If) and self.raw[self.span(stmt)[0]:].startswith(b"elif")

    def _siblings(self, stmt: ast.stmt) -> List[ast.stmt]:
        parent = self.parent.get(stmt)
        for name in ("body", "orelse", "finalbody"):
            block = getattr(parent, name, None)
            if isinstance(block, list) and stmt in block:
                return [] if self._is_elif(stmt) else block
        return []

    @staticmethod
    def _closest(name: str, others: Iterable[str], limit: int) -> List[str]:
        return sorted(others, key=lambda o: -difflib.SequenceMatcher(None, name, o).ratio())[:limit]

    def _similar_functions(self, name: str, others: Sequence[str]) -> List[str]:
        twins = [b if a == name else a for a, b in TWIN_FUNCTIONS if name in (a, b)]
        return list(dict.fromkeys([*twins, *self._closest(name, [o for o in others if o != name], 5)]))


METHODS_WITHOUT_CALL = tuple(m[:-2] for m in METHODS)


def module_lines(source: str, suspicious: Dict[int, float]) -> Dict[int, float]:
    """Suspicion for module-level assignments that suspicious code reads.

    A wrong constant runs at import, before any test, so no test covers it.
    """
    tree = ast.parse(source)
    used: Dict[str, float] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.lineno in suspicious:
            used[node.id] = max(used.get(node.id, 0.0), suspicious[node.lineno])
    out: Dict[int, float] = {}
    for stmt in tree.body:
        targets = stmt.targets if isinstance(stmt, ast.Assign) else (
            [stmt.target] if isinstance(stmt, ast.AnnAssign) else [])
        for target in targets:
            if isinstance(target, ast.Name) and target.id in used:
                for line in range(stmt.lineno, stmt.end_lineno + 1):
                    out[line] = 0.7 * used[target.id]
    return out


def ranked_edits(sources: Dict[str, str], evidence: Evidence) -> List[Tuple[float, str, Edit]]:
    """Every edit in every suspicious file, most promising first."""
    out: List[Tuple[float, str, Edit]] = []
    top = max(PRIORS.values())
    for path, source in sources.items():
        lines = dict(evidence.lines.get(path, {}))
        if not lines:
            continue
        lines = {**module_lines(source, lines), **lines}
        try:
            mutator = Mutator(source, evidence)
        except SyntaxError:
            continue
        for edit in mutator.edits(set(lines)):
            near = max((lines.get(n, 0.0) for n in (edit.line, edit.line - 1)), default=0.0)
            # Square root, so a rare pattern on the guilty line still beats a
            # common one far away; later variants of one idea wait their turn.
            score = near * math.sqrt(PRIORS[edit.op] / top) / (1 + 0.25 * edit.rank)
            out.append((score, path, edit))
    out.sort(key=lambda t: -t[0])
    return out


# --------------------------------------------------------------- running tests

_RESULT_RE = re.compile(r"^(PASSED|FAILED|ERROR|XPASS|XFAIL|SKIPPED)\s+(\S+)")
_PYTEST = ["-q", "-p", "no:cacheprovider", "-o", "addopts=", "--no-header"]

# A pytest plugin: which src lines each test ran, and what it raised.
_TRACER = '''
import json, os, sys, threading
SRC = os.environ["REPAIR_SRC"] + os.sep
OUT = os.environ["REPAIR_OUT"]
tests, current = {}, None

def _local(frame, event, arg):
    if event == "line" and current is not None:
        current.add((frame.f_code.co_filename, frame.f_lineno))
    return _local

def _global(frame, event, arg):
    return _local if frame.f_code.co_filename.startswith(SRC) else None

import pytest

@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item, nextitem):
    global current
    entry = tests.setdefault(item.nodeid, {"failed": False, "lines": [], "raised": [], "crash": []})
    current = set()
    sys.settrace(_global); threading.settrace(_global)
    yield
    sys.settrace(None); threading.settrace(None)
    entry["lines"], current = sorted(current), None

def pytest_exception_interact(node, call, report):
    entry = tests.setdefault(getattr(node, "nodeid", "?"), {"failed": True, "lines": [], "raised": [], "crash": []})
    entry["failed"] = True
    exc = call.excinfo
    if exc is not None:
        entry["raised"].append(exc.type.__name__)
        for tb in exc.traceback:
            if str(tb.path).startswith(SRC):
                entry["crash"].append((str(tb.path), tb.lineno + 1))

def pytest_sessionfinish(session):
    names = sorted(n for n, m in list(sys.modules.items())
                   if getattr(m, "__file__", None) and not str(m.__file__).startswith(os.getcwd() + os.sep))
    with open(OUT, "w") as f:
        json.dump({"tests": tests, "modules": names}, f)
'''

# A server that imports the slow third-party modules once and forks per try.
_FORKER = '''
import gc, importlib, json, os, signal, sys, time
for name in json.loads(sys.stdin.readline()):
    try:
        importlib.import_module(name)
    except BaseException:
        pass
import pytest
gc.disable(); gc.freeze()   # a try is over before collection would pay for itself
print("ready", flush=True)
for line in sys.stdin:
    job = json.loads(line)
    pid = os.fork()
    if pid == 0:
        try:
            os.setsid()
            null = os.open(os.devnull, os.O_RDWR)
            for fd in (0, 1, 2):
                os.dup2(null, fd)
            os._exit(int(pytest.main(job["args"])))
        except BaseException:
            os._exit(99)
    deadline, code = time.time() + job["timeout"], None
    while code is None:
        done, status = os.waitpid(pid, os.WNOHANG)
        if done:
            code = os.waitstatus_to_exitcode(status)
        elif time.time() > deadline:
            code = -1
            try:
                os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError:
                os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
        else:
            time.sleep(0.005)
    try:
        os.killpg(pid, signal.SIGKILL)   # whatever the test left running
    except (ProcessLookupError, PermissionError):
        pass
    print(code, flush=True)
'''


def _env(root: Path, **extra: str) -> Dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH" and not k.startswith("PYTEST_")}
    home = root.parent / f"{root.name}-home"
    home.mkdir(exist_ok=True)
    env.update(PYTHONPATH=str(root / "src"), HOME=str(home), PYTHONDONTWRITEBYTECODE="1", **extra)
    return env


def run_tests(root: Path, paths: Sequence[str] = (), timeout: int = 300) -> Dict[str, str]:
    """{test id: outcome} from a fresh pytest process; empty if it timed out."""
    try:
        proc = subprocess.run([sys.executable, "-m", "pytest", *_PYTEST, "-rA", "--tb=no", *paths],
                              cwd=root, env=_env(root), capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {}
    matches = (_RESULT_RE.match(line) for line in proc.stdout.splitlines())
    return {m.group(2): m.group(1).lower() for m in matches if m}


def gather(root: Path, test_files: Sequence[str], failing: Set[str], forbidden: Sequence[str]) -> Evidence:
    """Run the failing test files once under a tracer and score the lines."""
    src = root / "src"
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "repair_tracer.py").write_text(_TRACER)
        out = Path(tmp) / "out.json"
        env = _env(root, REPAIR_SRC=str(src), REPAIR_OUT=str(out))
        env["PYTHONPATH"] += os.pathsep + tmp
        try:
            subprocess.run([sys.executable, "-m", "pytest", *_PYTEST, "-p", "repair_tracer", *test_files],
                           cwd=root, env=env, capture_output=True, timeout=300)
            data = json.loads(out.read_text())
        except (subprocess.TimeoutExpired, OSError, ValueError):
            return Evidence()
    evidence = Evidence(modules=[m for m in data["modules"]
                                 if not m.startswith(("ouroboros", "tests", "conftest", "test_", "repair_tracer",
                                                      "_pytest.assertion", "__main__"))])
    ran_failing: Counter = Counter()
    ran_passing: Counter = Counter()
    total = 0
    crash: Set[Tuple[str, int]] = set()
    for nodeid, entry in data["tests"].items():
        spots = {(f, n) for f, n in entry["lines"]}
        if nodeid in failing:
            total += 1
            ran_failing.update(spots)
            evidence.exceptions.update(entry["raised"])
            crash.update((f, n) for f, n in entry["crash"])
        elif not entry["failed"]:
            ran_passing.update(spots)
    for (name, line), bad in ran_failing.items():
        path = Path(name)
        rel = path.relative_to(root).as_posix()
        if path.name in forbidden or rel in forbidden:
            continue
        score = bad / math.sqrt(total * (bad + ran_passing[(name, line)]))
        if (name, line) in crash:
            score = min(1.0, score + 0.3)
        evidence.lines.setdefault(rel, {})[line] = score
    evidence.exceptions = {e for e in evidence.exceptions if e.isidentifier()}
    evidence.constants = _test_constants(root, failing)
    return evidence


def _test_constants(root: Path, failing: Set[str]) -> List[object]:
    """Short literals in the failing tests, most repeated first."""
    counts: Counter = Counter()
    by_file: Dict[str, Set[str]] = {}
    for nodeid in failing:
        file, _, rest = nodeid.partition("::")
        by_file.setdefault(file, set()).add(rest.split("::")[-1].split("[")[0])
    for file, names in by_file.items():
        try:
            tree = ast.parse((root / file).read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in names:
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Constant) and not isinstance(sub.value, (bool, bytes, type(None), type(...))):
                        if not isinstance(sub.value, str) or 0 < len(sub.value) < 40:
                            counts[sub.value] += 1
    return [c for c, _n in counts.most_common(40)]


class _Lane:
    """One private copy of the tree plus the forking test server that runs in it."""

    def __init__(self, root: Path, where: Path, modules: Sequence[str]) -> None:
        shutil.copytree(root, where, ignore=shutil.ignore_patterns(".git", "__pycache__"), symlinks=True)
        self.root = where
        self.modules = list(modules)
        # Tries read this bytecode for every file but the edited one, whose
        # timestamp no longer matches. passes() puts the timestamp back.
        subprocess.run([sys.executable, "-m", "compileall", "-q", "src", "tests"], cwd=where,
                       capture_output=True)
        self._start()

    def _start(self) -> None:
        self.proc = subprocess.Popen([sys.executable, "-c", _FORKER], cwd=self.root, env=_env(self.root),
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True)
        self.proc.stdin.write(json.dumps(self.modules) + "\n")
        self.proc.stdin.flush()
        for line in self.proc.stdout:   # an import may print
            if line.strip() == "ready":
                break

    def passes(self, path: str, content: bytes, tests: Sequence[str], timeout: float) -> bool:
        target = self.root / path
        before, stamp = target.read_bytes(), target.stat()
        target.write_bytes(content)
        try:
            args = [*_PYTEST, "-x", "--tb=no", "--assert=plain",
                    "-p", "no:unraisableexception", *tests]
            self.proc.stdin.write(json.dumps({"args": args, "timeout": timeout}) + "\n")
            self.proc.stdin.flush()
            reply = self.proc.stdout.readline().strip()
            return reply == "0"
        except (OSError, ValueError):
            self.close()
            self._start()
            return False
        finally:
            target.write_bytes(before)
            os.utime(target, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))

    def close(self) -> None:
        self.proc.kill()
        self.proc.wait()


def _still_good(root: Path, path: str, content: bytes, targets: Set[str], baseline: Dict[str, str]) -> bool:
    """Fresh full run: the targets pass and nothing that passed has stopped."""
    target = root / path
    before, stamp = target.read_bytes(), target.stat()
    target.write_bytes(content)
    try:
        first = run_tests(root, sorted({t.split("::")[0] for t in targets}))
        if any(first.get(t) != "passed" for t in targets):
            return False
        after = run_tests(root)
        lost = [t for t, o in baseline.items() if o == "passed" and after.get(t) != "passed"]
        if lost and len(lost) <= 5:   # a flaky test gets one more chance, alone
            again = run_tests(root, lost)
            lost = [t for t in lost if again.get(t) != "passed"]
        return not lost
    finally:
        target.write_bytes(before)
        os.utime(target, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))


def repair(root: Path, budget: float = 600.0, lanes: int = 2, forbidden: Sequence[str] = (),
           log=lambda message: None) -> Report:
    """Try to repair root in place. Only edits that pass every check are written."""
    root = root.resolve()
    t0 = time.time()
    report = Report()
    baseline = run_tests(root)
    bad = sorted(t for t, o in baseline.items() if o in ("failed", "error"))
    report.failing = bad
    if not bad:
        report.status = "no_failing_tests" if baseline else "suite_did_not_finish"
        return report
    groups: Dict[str, List[str]] = {}
    for test in bad:
        groups.setdefault(test.split("::")[0], []).append(test)
    started = time.time()
    for i, (file, tests) in enumerate(sorted(groups.items())):
        share = (budget - (time.time() - started)) / (len(groups) - i)
        entry = {"test_file": file, "failing": len(tests)}
        report.groups.append(entry)
        entry.update(_repair_group(root, file, set(tests), baseline, max(share, 0.0), lanes, forbidden, report, log))
        log(f"{file}: {entry['status']}")
        if entry["status"] == "repaired":
            baseline = run_tests(root)
    done = [g["status"] for g in report.groups]
    report.status = "repaired" if all(s == "repaired" for s in done) else (
        "partly_repaired" if "repaired" in done else done[0] if len(done) == 1 else "not_repaired")
    report.seconds = round(time.time() - t0, 1)
    return report


def _repair_group(root: Path, file: str, tests: Set[str], baseline: Dict[str, str], budget: float, lanes: int,
                  forbidden: Sequence[str], report: Report, log) -> dict:
    if file in tests or any("::" not in t for t in tests):
        # The file does not even import: it needs a name that is not there yet,
        # and no edit on the list writes a new function.
        return {"status": "test_file_does_not_import"}
    evidence = gather(root, [file], tests, forbidden)
    if not evidence.lines:
        return {"status": "no_editable_line_runs"}
    sources = {p: (root / p).read_text(encoding="utf-8") for p in evidence.lines}
    ranked = ranked_edits(sources, evidence)
    report.generated += len(ranked)
    log(f"{file}: {len(tests)} failing, {len(ranked)} edits")
    ordered = sorted(tests)
    deadline = time.time() + budget
    lock = threading.Lock()
    queue = iter(ranked)
    state: dict = {"status": "nothing_passed", "edits": len(ranked), "tried": 0, "plausible": 0}

    with tempfile.TemporaryDirectory(prefix="repair-") as tmp:
        pool = [_Lane(root, Path(tmp) / f"lane{n}" / "tree", evidence.modules) for n in range(lanes)]
        t0 = time.time()
        first_path, first_source = next(iter(sources.items()))
        pool[0].passes(first_path, first_source.encode("utf-8"), ordered, 120)
        timeout = max(5.0, 4 * (time.time() - t0))

        def work(lane: _Lane) -> None:
            while time.time() < deadline and "patch" not in state:
                with lock:
                    item = next(queue, None)
                    if item is None:
                        return
                    state["tried"] += 1
                _score, path, edit = item
                content = edit.apply(sources[path].encode("utf-8"))
                try:
                    tree = ast.parse(content)
                except (SyntaxError, ValueError):
                    continue
                if ast.dump(tree) == ast.dump(ast.parse(sources[path])):
                    continue
                if not lane.passes(path, content, ordered, timeout):
                    continue
                with lock:
                    state["plausible"] += 1
                if _still_good(lane.root, path, content, tests, baseline):
                    with lock:
                        state.setdefault("patch", (path, edit, content))

        with ThreadPoolExecutor(lanes) as threads:
            for future in [threads.submit(work, lane) for lane in pool]:
                future.result()
        for lane in pool:
            lane.close()

    report.tried += state["tried"]
    report.plausible += state["plausible"]
    if "patch" in state:
        path, edit, content = state.pop("patch")
        (root / path).write_bytes(content)
        old = sources[path].encode("utf-8")[edit.start:edit.end].decode("utf-8")
        report.patches.append({"file": path, "line": edit.line, "op": edit.op, "old": old, "new": edit.text})
        state["status"] = "repaired"
    elif state["plausible"]:
        state["status"] = "passed_but_broke_others"
    elif state["tried"] < len(ranked):
        state["status"] = "out_of_time"
    return state


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Repair a tree with failing tests by single edits, no model.")
    parser.add_argument("root", type=Path)
    parser.add_argument("--budget", type=float, default=600.0, help="seconds to spend trying edits")
    parser.add_argument("--lanes", type=int, default=2, help="edits tried at once")
    parser.add_argument("--forbid", action="append", default=[], help="source file that must not change")
    parser.add_argument("--json", type=Path, help="write the report here")
    args = parser.parse_args(argv)
    signal.signal(signal.SIGTERM, lambda *_a: sys.exit(143))
    report = repair(args.root, args.budget, args.lanes, args.forbid, log=lambda m: print(m, flush=True))
    if args.json:
        args.json.write_text(json.dumps(report.__dict__, indent=2))
    print(report.status, json.dumps(report.patches))
    return 0 if report.status == "repaired" else 1


if __name__ == "__main__":
    sys.exit(main())
