"""Restricted AST-based safe expression evaluator for calculated columns & rules.

Never uses Python eval() or exec() directly on arbitrary user code.
"""
from __future__ import annotations

import ast
import operator
from typing import Any

import numpy as np
import pandas as pd

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.BitAnd: operator.and_,
    ast.BitOr: operator.or_,
}

_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
    ast.Invert: operator.invert,
    ast.Not: operator.not_,
}

_CMP_OPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}


def _safe_div(a, b):
    if isinstance(b, pd.Series):
        return a / b.replace(0, np.nan)
    return a / b if b != 0 else np.nan


def _safe_upper(s):
    return s.astype(str).str.upper() if isinstance(s, pd.Series) else str(s).upper()


def _safe_lower(s):
    return s.astype(str).str.lower() if isinstance(s, pd.Series) else str(s).lower()


def _safe_trim(s):
    return s.astype(str).str.strip() if isinstance(s, pd.Series) else str(s).strip()


def _safe_len(s):
    return s.astype(str).str.len() if isinstance(s, pd.Series) else len(str(s))


def _safe_concat(*args):
    series_list = [a if isinstance(a, pd.Series) else a for a in args]
    result = None
    for item in series_list:
        part = item.fillna("").astype(str) if isinstance(item, pd.Series) else str(item)
        result = part if result is None else result + part
    return result


_SAFE_FUNCS: dict[str, Any] = {
    "abs": np.abs,
    "round": lambda x, n=0: np.round(x, int(n)),
    "log": lambda x: np.log(np.where(x > 0, x, np.nan)),
    "sqrt": lambda x: np.sqrt(np.where(x >= 0, x, np.nan)),
    "upper": _safe_upper,
    "lower": _safe_lower,
    "trim": _safe_trim,
    "len": _safe_len,
    "concat": _safe_concat,
    "where": lambda cond, a, b: np.where(cond, a, b),
    "coalesce": lambda a, b: a.fillna(b) if isinstance(a, pd.Series) else (b if a is None else a),
    "year": lambda s: pd.to_datetime(s, errors="coerce").dt.year,
    "month": lambda s: pd.to_datetime(s, errors="coerce").dt.month,
    "day": lambda s: pd.to_datetime(s, errors="coerce").dt.day,
}


def evaluate_expression(df: pd.DataFrame, expression: str) -> pd.Series:
    """Safely evaluate a column formula against a DataFrame.

    Supports column names directly (or via col("My Column Name")) and safe arithmetic/string/date ops.
    """
    if not expression or len(expression) > 500:
        raise ValueError("Expression must be between 1 and 500 characters")
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Invalid expression syntax: {exc.msg}") from exc

    col_lookup = {str(c): df[c] for c in df.columns}
    index = df.index

    def _eval(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float, str, bool)) or node.value is None:
                return node.value
            raise ValueError(f"Unsupported constant type: {type(node.value).__name__}")
        if isinstance(node, ast.Name):
            if node.id in col_lookup:
                return col_lookup[node.id]
            raise ValueError(f"Unknown column or identifier: '{node.id}'")
        if isinstance(node, ast.BinOp):
            op_type = type(node.op)
            if op_type not in _BIN_OPS:
                raise ValueError(f"Unsupported operator: {op_type.__name__}")
            left = _eval(node.left)
            right = _eval(node.right)
            if op_type is ast.Div:
                return _safe_div(left, right)
            if op_type is ast.Pow and isinstance(right, (int, float)) and abs(right) > 10:
                raise ValueError("Exponent magnitude capped at 10 for safety")
            return _BIN_OPS[op_type](left, right)
        if isinstance(node, ast.UnaryOp):
            op_type = type(node.op)
            if op_type not in _UNARY_OPS:
                raise ValueError(f"Unsupported unary operator: {op_type.__name__}")
            val = _eval(node.operand)
            if op_type is ast.Not and isinstance(val, pd.Series):
                return ~val.astype(bool)
            return _UNARY_OPS[op_type](val)
        if isinstance(node, ast.BoolOp):
            vals = [_eval(v) for v in node.values]
            acc = vals[0]
            for v in vals[1:]:
                if isinstance(node.op, ast.And):
                    acc = acc & v
                else:
                    acc = acc | v
            return acc
        if isinstance(node, ast.Compare):
            left = _eval(node.left)
            result = None
            for op, comp in zip(node.ops, node.comparators):
                op_type = type(op)
                if op_type not in _CMP_OPS:
                    raise ValueError(f"Unsupported comparison: {op_type.__name__}")
                right = _eval(comp)
                cur = _CMP_OPS[op_type](left, right)
                result = cur if result is None else (result & cur)
                left = right
            return result
        if isinstance(node, ast.IfExp):
            cond = _eval(node.test)
            a = _eval(node.body)
            b = _eval(node.orelse)
            return pd.Series(np.where(cond, a, b), index=index)
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                raise ValueError("Only direct safe function calls are permitted")
            fname = node.func.id
            if fname == "col":
                if len(node.args) != 1 or not isinstance(node.args[0], ast.Constant):
                    raise ValueError('col("column_name") requires a single string literal')
                cname = str(node.args[0].value)
                if cname not in col_lookup:
                    raise ValueError(f"Column not found: '{cname}'")
                return col_lookup[cname]
            if fname not in _SAFE_FUNCS:
                raise ValueError(f"Function '{fname}' is not allowed in expressions")
            args = [_eval(a) for a in node.args]
            return _SAFE_FUNCS[fname](*args)
        raise ValueError(f"Disallowed expression construct: {type(node).__name__}")

    result = _eval(tree)
    if not isinstance(result, pd.Series):
        result = pd.Series([result] * len(df), index=index)
    return result
