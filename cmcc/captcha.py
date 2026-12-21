"""图形算术验证码识别：ddddocr 识别表达式 + 安全求值。

复用开源库 ddddocr（MIT，离线 ONNX），不自己训练模型。
实测样本 tools/out/captcha.png（42+12，带干扰线）识别为 '42+12'。

用法：
    from cmcc.captcha import solve_math_captcha
    answer = solve_math_captcha(Path("captcha.png"))   # -> "54"
"""
from __future__ import annotations

import ast
import operator
import re
from pathlib import Path

_OCR = None
_ALLOWED = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def _get_ocr():
    global _OCR
    if _OCR is None:
        import ddddocr
        _OCR = ddddocr.DdddOcr(show_ad=False)
    return _OCR


def normalize_expression(text: str) -> str:
    """把 OCR 结果归一化为可安全求值的算术表达式。"""
    s = (text or "").strip()
    # 常见 OCR 混淆：字母 o/O 当 0，l/I 当 1；中文运算符
    s = s.translate(str.maketrans({
        "O": "0", "o": "0", "D": "0",
        "I": "1", "l": "1", "L": "1",
        "S": "5", "s": "5",
        "B": "8",
        "×": "*", "x": "*", "X": "*", "·": "*",
        "÷": "/", "－": "-", "—": "-", "–": "-",
        "＋": "+", "＝": "=", "?": "", "？": "",
        " ": "", "\n": "", "\t": "",
    }))
    # 去掉等号及其后内容（如 "42+12=?"）
    s = s.split("=")[0]
    # 只保留数字与运算符
    s = re.sub(r"[^0-9+\-*/()]", "", s)
    # 去掉数字前导零：Python 不允许 07 这种字面量（ast.parse 会 SyntaxError）
    s = re.sub(r"(?<!\d)0+(\d)", r"\1", s)
    return s


def strip_question_mark_noise(expr: str) -> str:
    """OCR 常把末尾 '=?' 误识别成 '-7'（= 像 -，? 像 7）或漏掉 '=' 只剩 '7'。

    例：'10-5=?' → OCR '10-5-7' → 去掉末尾 '-7' 得 '10-5'。
    验证码固定为「a op b = ?」两数运算，所以这类尾部噪声可以安全去掉。
    """
    m = re.fullmatch(r"(\d+[+\-*/]\d+)-7", expr)
    if m:
        return m.group(1)
    m = re.fullmatch(r"(\d+[+\-*/]\d+)7", expr)
    if m and len(m.group(1)) >= 3:
        return m.group(1)
    return expr


def safe_eval(expr: str) -> int | None:
    """只求值数字与四则运算，拒绝任何其它语法。"""
    if not expr or not re.fullmatch(r"[0-9+\-*/()]+", expr):
        return None
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError:
        return None

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.UnaryOp) and type(node.op) in _ALLOWED:
            return _ALLOWED[type(node.op)](_eval(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED:
            left, right = _eval(node.left), _eval(node.right)
            if type(node.op) is ast.Div and right == 0:
                raise ZeroDivisionError
            return _ALLOWED[type(node.op)](left, right)
        raise ValueError(f"unsupported node: {type(node).__name__}")

    try:
        value = _eval(tree)
    except Exception:
        return None
    if value is None or isinstance(value, complex):
        return None
    # 算术验证码答案通常是整数
    if isinstance(value, float):
        if abs(value - round(value)) > 1e-6:
            return None
        value = round(value)
    return int(value)


def solve_math_captcha(path: str | Path) -> str:
    """识别图片里的算术题，返回答案字符串；失败返回空串。

    ddddocr 对运算符（- / +）在小图上容易漏识别，实测同一张图
    原尺寸读成 '4621'，放大 2x/5x 后读成 '46-21'。
    因此用多尺度投票：取出现次数最多且能成功求值的结果。
    """
    import cv2

    ocr = _get_ocr()
    raw = Path(path).read_bytes()
    img = cv2.imdecode(__import__("numpy").frombuffer(raw, dtype="uint8"), cv2.IMREAD_COLOR)

    candidates: dict[str, int] = {}
    for scale in (1, 2, 3, 4, 5):
        try:
            if scale == 1:
                blob = raw
            else:
                scaled = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
                blob = cv2.imencode(".png", scaled)[1].tobytes()
            text = ocr.classification(blob)
            expr = strip_question_mark_noise(normalize_expression(text))
            # 只统计含运算符且能求值的表达式，避免纯数字串污染投票
            if expr and any(op in expr for op in "+-*/") and safe_eval(expr) is not None:
                candidates[expr] = candidates.get(expr, 0) + 1
                print(f"[captcha] scale={scale} ocr={text!r} expr={expr!r}", flush=True)
        except Exception:
            continue

    if not candidates:
        # 兜底：原尺寸结果（可能漏运算符）
        text = ocr.classification(raw)
        expr = normalize_expression(text)
        value = safe_eval(expr)
        print(f"[captcha] fallback ocr={text!r} expr={expr!r} answer={value}", flush=True)
        return str(value) if value is not None else ""

    # 优先选最长的表达式：短结果（如 '0+37'）多半是缩放后首字符被裁掉，
    # 完整结果（'70+37'）虽票数少但更可信。同长度才看票数。
    best = max(candidates, key=lambda e: (len(e), candidates[e]))
    value = safe_eval(best)
    print(f"[captcha] vote={candidates} best={best!r} answer={value}", flush=True)
    return str(value) if value is not None else ""


if __name__ == "__main__":
    import sys
    for p in sys.argv[1:]:
        print(p, "->", solve_math_captcha(p))
