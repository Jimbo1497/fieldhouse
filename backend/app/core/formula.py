"""Safe arithmetic for stat formulas such as `pts / (2 * (fga + 0.44 * fta))`. No calls, no attributes."""
import ast
import operator as op

import numpy as np

_OPS = {ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul, ast.Div: op.truediv, ast.USub: op.neg, ast.UAdd: op.pos}


class FormulaError(ValueError):
    pass


def names(expr: str) -> set[str]:
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as e:
        raise FormulaError(f"Cannot read formula “{expr}”") from e
    for n in ast.walk(tree):
        ok = isinstance(n, (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Name, ast.Load, ast.Constant, *_OPS))
        if not ok or (isinstance(n, ast.Constant) and type(n.value) not in (int, float)):
            raise FormulaError("Formulas may only use stat names, numbers, + - * / and brackets")
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}


def evaluate(expr: str, env):
    """env maps names to numbers or pandas/numpy arrays. Division by zero gives NaN."""
    names(expr)

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant):
            return float(n.value)
        if isinstance(n, ast.Name):
            return env[n.id]
        if isinstance(n, ast.UnaryOp):
            return _OPS[type(n.op)](ev(n.operand))
        a, b = ev(n.left), ev(n.right)
        if isinstance(n.op, ast.Div):
            if np.isscalar(b):
                return a / b if b else np.nan
            return a / b.where(b != 0) if hasattr(b, "where") else a / np.where(b == 0, np.nan, b)
        return _OPS[type(n.op)](a, b)

    return ev(ast.parse(expr, mode="eval"))
