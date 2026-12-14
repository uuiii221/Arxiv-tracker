"""Render generated Markdown with safe LaTeX protection for web (KaTeX) and email."""
from __future__ import annotations

import html
import re
from typing import Dict, List, Tuple

import bleach
from markdown import markdown

_ALLOWED_TAGS = [
    "p", "h1", "h2", "h3", "h4", "h5", "h6", "strong", "em",
    "ul", "ol", "li", "blockquote", "pre", "code", "br", "hr",
    "table", "thead", "tbody", "tr", "th", "td", "a",
    "sub", "sup", "span", "div",
]
_ALLOWED_ATTRS = {"a": ["href", "title"]}

# Plane-0 Unicode symbols broadly supported across Windows/macOS/iOS/Android email fonts.
_LATEX_SYMBOLS: Dict[str, str] = {
    # Greek lowercase
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ",
    "epsilon": "ε", "varepsilon": "ε", "zeta": "ζ", "eta": "η",
    "theta": "θ", "vartheta": "θ", "iota": "ι", "kappa": "κ",
    "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ",
    "pi": "π", "varpi": "π", "rho": "ρ", "varrho": "ρ",
    "sigma": "σ", "varsigma": "ς", "tau": "τ", "upsilon": "υ",
    "phi": "φ", "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
    # Greek uppercase
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ",
    "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ", "Upsilon": "Υ",
    "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
    # Operators, relations, sets, arrows, misc
    "sum": "∑", "prod": "∏", "int": "∫", "iint": "∬", "oint": "∮",
    "bigcup": "⋃", "bigcap": "⋂", "cup": "∪", "cap": "∩",
    "in": "∈", "notin": "∉", "ni": "∋",
    "subset": "⊂", "subseteq": "⊆", "supset": "⊃", "supseteq": "⊇",
    "setminus": "∖", "emptyset": "∅", "varnothing": "∅",
    "forall": "∀", "exists": "∃", "neg": "¬", "lnot": "¬",
    "land": "∧", "wedge": "∧", "lor": "∨", "vee": "∨",
    "times": "×", "cdot": "·", "circ": "∘", "odot": "⊙",
    "otimes": "⊗", "oplus": "⊕", "pm": "±", "mp": "∓", "div": "÷",
    "le": "≤", "leq": "≤", "leqslant": "≤",
    "ge": "≥", "geq": "≥", "geqslant": "≥",
    "ne": "≠", "neq": "≠", "approx": "≈", "equiv": "≡",
    "sim": "∼", "simeq": "≃", "cong": "≅", "propto": "∝",
    "ll": "≪", "gg": "≫",
    "to": "→", "rightarrow": "→", "leftarrow": "←", "leftrightarrow": "↔",
    "Rightarrow": "⇒", "implies": "⇒", "Leftarrow": "⇐",
    "Leftrightarrow": "⇔", "iff": "⇔", "mapsto": "↦",
    "infty": "∞", "partial": "∂", "nabla": "∇", "ell": "ℓ",
    "dots": "…", "ldots": "…", "cdots": "⋯", "vdots": "⋮", "ddots": "⋱",
    "top": "⊤", "perp": "⊥", "angle": "∠", "triangle": "△",
    "star": "★", "ast": "∗", "dagger": "†", "prime": "′",
    "langle": "⟨", "rangle": "⟩",
    "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉",
    "quad": "  ", "qquad": "    ",
}

_BLACKBOARD_PLANE0: Dict[str, str] = {
    "R": "ℝ", "N": "ℕ", "Z": "ℤ", "Q": "ℚ", "C": "ℂ",
}

_IGNORED_MODIFIERS = {
    "left", "right", "big", "Big", "bigg", "Bigg",
    "bigl", "bigr", "Bigl", "Bigr", "biggl", "biggr", "Biggl", "Biggr",
    "limits", "nolimits", "displaystyle", "textstyle", "scriptstyle",
    "rm",
}

_OPERATORS = {
    "log", "ln", "exp", "sin", "cos", "tan", "cot", "sec", "csc",
    "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh",
    "max", "min", "sup", "inf", "lim", "limsup", "liminf",
    "arg", "argmax", "argmin", "det", "dim", "Pr", "deg", "gcd",
    "softmax", "sigmoid", "ReLU", "diag", "tr", "rank", "mean", "var", "cov",
}

_COMBINING_ACCENTS = {
    "bar": "\u0304",
    "hat": "\u0302",
    "tilde": "\u0303",
    "vec": "\u20d7",
    "dot": "\u0307",
    "ddot": "\u0308",
}

_CODE_SEGMENT_RE = re.compile(r"(```[\s\S]*?```|`[^`\n]+`)")
_INLINE_DOLLAR_SIGNAL_RE = re.compile(r"[\\^_=<>+*/{}()\[\]]")
_CURRENCY_LIKE_RE = re.compile(r"^\d[\d,.]*(?:\s+[A-Za-z]+|\s*$)")


def _looks_like_inline_dollar_math(content: str) -> bool:
    if not content or "\n" in content:
        return False
    if content[0].isspace() or content[-1].isspace():
        return False
    if _CURRENCY_LIKE_RE.match(content) and not _INLINE_DOLLAR_SIGNAL_RE.search(content):
        return False
    return True


def _extract_math_from_plain(text: str, store: List[Tuple[bool, str]]) -> str:
    """Replace LaTeX math segments with alphanumeric placeholders safe from Markdown."""
    out: List[str] = []
    i = 0
    n = len(text)

    while i < n:
        # Escaped dollar sign outside math: keep as-is so Markdown handles it normally.
        if text[i] == "\\" and i + 1 < n and text[i + 1] == "$":
            out.append(text[i:i + 2])
            i += 2
            continue

        # Display math: \[ ... \]
        if text.startswith(r"\[", i):
            end = text.find(r"\]", i + 2)
            if end != -1:
                idx = len(store)
                store.append((True, text[i + 2:end].strip()))
                out.append(f"\n\nZZMATHDISPLAY{idx}ZZ\n\n")
                i = end + 2
                continue

        # Inline math: \( ... \)
        if text.startswith(r"\(", i):
            end = text.find(r"\)", i + 2)
            if end != -1 and "\n\n" not in text[i + 2:end]:
                idx = len(store)
                store.append((False, text[i + 2:end].strip()))
                out.append(f"ZZMATHINLINE{idx}ZZ")
                i = end + 2
                continue

        # Display math: $$ ... $$
        if text.startswith("$$", i):
            end = text.find("$$", i + 2)
            if end != -1:
                idx = len(store)
                store.append((True, text[i + 2:end].strip()))
                out.append(f"\n\nZZMATHDISPLAY{idx}ZZ\n\n")
                i = end + 2
                continue

        # Inline math: $ ... $
        if text[i] == "$" and (i == 0 or text[i - 1] != "\\"):
            j = i + 1
            while j < n:
                if text[j] == "\n":
                    j = -1
                    break
                if text[j] == "\\" and j + 1 < n:
                    j += 2
                    continue
                if text[j] == "$" and (j + 1 >= n or text[j + 1] != "$"):
                    break
                j += 1
            if 0 < j < n and text[j] == "$":
                candidate = text[i + 1:j]
                next_char = text[j + 1] if j + 1 < n else ""
                if not next_char.isdigit() and _looks_like_inline_dollar_math(candidate):
                    idx = len(store)
                    store.append((False, candidate.strip()))
                    out.append(f"ZZMATHINLINE{idx}ZZ")
                    i = j + 1
                    continue

        out.append(text[i])
        i += 1

    return "".join(out)


def _protect_math(text: str) -> Tuple[str, List[Tuple[bool, str]]]:
    store: List[Tuple[bool, str]] = []
    parts = _CODE_SEGMENT_RE.split(text or "")
    for idx in range(0, len(parts), 2):
        parts[idx] = _extract_math_from_plain(parts[idx], store)
    return "".join(parts), store


def _skip_spaces(src: str, pos: int) -> int:
    while pos < len(src) and src[pos].isspace():
        pos += 1
    return pos


def _read_group_or_atom(src: str, pos: int) -> Tuple[str, int]:
    pos = _skip_spaces(src, pos)
    if pos >= len(src):
        return "", pos
    if src[pos] == "{":
        depth = 1
        j = pos + 1
        while j < len(src) and depth > 0:
            if src[j] == "\\" and j + 1 < len(src):
                j += 2
                continue
            if src[j] == "{":
                depth += 1
            elif src[j] == "}":
                depth -= 1
            j += 1
        return src[pos + 1:j - 1 if depth == 0 else j], j
    if src[pos] == "\\":
        j = pos + 1
        if j < len(src) and src[j].isalpha():
            while j < len(src) and src[j].isalpha():
                j += 1
        elif j < len(src):
            j += 1
        return src[pos:j], j
    return src[pos], pos + 1


def _strip_tags_len(fragment: str) -> int:
    return len(re.sub(r"<[^>]+>", "", html.unescape(fragment)))


def _latex_inner_to_html(src: str, *, display: bool = False) -> str:
    out: List[str] = []
    i = 0
    n = len(src)

    while i < n:
        ch = src[i]

        if ch.isspace():
            if out and not out[-1].endswith(" "):
                out.append(" ")
            i += 1
            continue

        if ch == "{":
            inner, i = _read_group_or_atom(src, i)
            out.append(_latex_inner_to_html(inner, display=display))
            continue

        if ch == "}":
            i += 1
            continue

        if ch == "^":
            arg, i = _read_group_or_atom(src, i + 1)
            rendered = _latex_inner_to_html(arg, display=False).strip()
            if rendered:
                out.append(f'<sup style="font-size:0.75em;line-height:0">{rendered}</sup>')
            continue

        if ch == "_":
            arg, i = _read_group_or_atom(src, i + 1)
            rendered = _latex_inner_to_html(arg, display=False).strip()
            if rendered:
                out.append(f'<sub style="font-size:0.75em;line-height:0">{rendered}</sub>')
            continue

        if ch == "&":
            out.append(" ")
            i += 1
            continue

        if ch == "\\":
            if i + 1 >= n:
                i += 1
                continue
            nxt = src[i + 1]
            if not nxt.isalpha():
                i += 2
                if nxt == "\\":
                    out.append("<br>" if display else " ")
                elif nxt == "|":
                    out.append("‖")
                elif nxt in ("{", "}", "%", "_", "&", "#", "$"):
                    out.append(html.escape(nxt, quote=True))
                elif nxt in (",", ";", ":", " "):
                    out.append(" ")
                elif nxt == "!":
                    pass
                else:
                    out.append(html.escape(nxt, quote=True))
                continue

            j = i + 1
            while j < n and src[j].isalpha():
                j += 1
            cmd = src[i + 1:j]
            i = j

            if cmd in _IGNORED_MODIFIERS:
                if cmd in ("left", "right"):
                    pos = _skip_spaces(src, i)
                    if pos < n and src[pos] == ".":
                        i = pos + 1
                continue

            if cmd in ("begin", "end"):
                env_name, i = _read_group_or_atom(src, i)
                if cmd == "begin" and env_name.strip() == "cases":
                    out.append("{ ")
                continue

            if cmd in ("frac", "dfrac", "tfrac"):
                num_raw, i = _read_group_or_atom(src, i)
                den_raw, i = _read_group_or_atom(src, i)
                num_html = _latex_inner_to_html(num_raw, display=False).strip()
                den_html = _latex_inner_to_html(den_raw, display=False).strip()
                if display:
                    out.append(
                        '<span style="display:inline-table;vertical-align:middle;text-align:center;'
                        'line-height:1.15;margin:0 3px;font-size:0.92em">'
                        '<span style="display:table-row">'
                        f'<span style="display:table-cell;border-bottom:1px solid #334155;padding:0 4px 1px 4px">{num_html}</span>'
                        '</span><span style="display:table-row">'
                        f'<span style="display:table-cell;padding:1px 4px 0 4px">{den_html}</span>'
                        "</span></span>"
                    )
                else:
                    num_part = num_html if _strip_tags_len(num_html) <= 1 else f"({num_html})"
                    den_part = den_html if _strip_tags_len(den_html) <= 1 else f"({den_html})"
                    out.append(f"{num_part}/{den_part}")
                continue

            if cmd == "sqrt":
                pos = _skip_spaces(src, i)
                root_html = ""
                if pos < n and src[pos] == "[":
                    end_b = src.find("]", pos + 1)
                    if end_b != -1:
                        root_html = _latex_inner_to_html(src[pos + 1:end_b], display=False).strip()
                        i = end_b + 1
                arg, i = _read_group_or_atom(src, i)
                inner_html = _latex_inner_to_html(arg, display=False).strip()
                prefix = f'<sup style="font-size:0.7em">{root_html}</sup>' if root_html else ""
                if _strip_tags_len(inner_html) <= 2:
                    out.append(f"{prefix}√{inner_html}")
                else:
                    out.append(f"{prefix}√({inner_html})")
                continue

            if cmd in ("text", "textrm", "textup", "operatorname", "mathrm", "mathsf", "texttt"):
                arg, i = _read_group_or_atom(src, i)
                rendered = html.escape(arg, quote=True) if cmd in ("text", "textrm", "textup", "texttt") else _latex_inner_to_html(arg, display=False)
                out.append(f'<span style="font-style:normal">{rendered}</span>')
                continue

            if cmd in ("mathbf", "boldsymbol", "bm", "textbf"):
                arg, i = _read_group_or_atom(src, i)
                rendered = _latex_inner_to_html(arg, display=False)
                out.append(f'<strong style="font-style:normal">{rendered}</strong>')
                continue

            if cmd in ("mathit", "textit", "mathcal", "mathscr"):
                arg, i = _read_group_or_atom(src, i)
                rendered = _latex_inner_to_html(arg, display=False)
                out.append(f'<em style="font-family:Georgia,Times New Roman,serif">{rendered}</em>')
                continue

            if cmd == "mathbb":
                arg, i = _read_group_or_atom(src, i)
                mapped = "".join(_BLACKBOARD_PLANE0.get(c, html.escape(c, quote=True)) for c in arg.strip())
                out.append(f'<strong style="font-style:normal">{mapped}</strong>')
                continue

            if cmd in ("overline", "widebar"):
                arg, i = _read_group_or_atom(src, i)
                rendered = _latex_inner_to_html(arg, display=False)
                out.append(f'<span style="text-decoration:overline">{rendered}</span>')
                continue

            if cmd in ("widehat", "widetilde"):
                base_cmd = cmd[4:]
                arg, i = _read_group_or_atom(src, i)
                rendered = _latex_inner_to_html(arg, display=False).strip()
                if _strip_tags_len(rendered) == 1 and "<" not in rendered:
                    out.append(rendered + _COMBINING_ACCENTS[base_cmd])
                else:
                    out.append(f'<span style="text-decoration:overline">{rendered}</span>')
                continue

            if cmd in _COMBINING_ACCENTS:
                arg, i = _read_group_or_atom(src, i)
                rendered = _latex_inner_to_html(arg, display=False).strip()
                if _strip_tags_len(rendered) == 1 and "<" not in rendered:
                    out.append(rendered + _COMBINING_ACCENTS[cmd])
                elif cmd == "bar":
                    out.append(f'<span style="text-decoration:overline">{rendered}</span>')
                else:
                    out.append(rendered + _COMBINING_ACCENTS[cmd])
                continue

            if cmd in _LATEX_SYMBOLS:
                out.append(_LATEX_SYMBOLS[cmd])
                continue

            if cmd in _OPERATORS:
                out.append(f'<span style="font-style:normal">{cmd}</span>')
                if i < n and (src[i].isalnum() or src[i] == "\\"):
                    out.append(" ")
                continue

            # Unknown macro: render cleanly without raw backslash noise if readable.
            out.append(html.escape(cmd, quote=True))
            continue

        out.append(html.escape(ch, quote=True))
        i += 1

    result = "".join(out)
    result = re.sub(r" {2,}", " ", result)
    return result.strip()


def latex_to_email_html(expr: str, *, display: bool = False) -> str:
    """Convert a LaTeX math expression into email-safe HTML without JS."""
    body = _latex_inner_to_html(expr or "", display=display)
    font = "Cambria Math,'Times New Roman',Georgia,serif"
    if display:
        return (
            f'<div style="margin:10px 0;padding:10px 14px;background:#ffffff;'
            f'border:1px solid #e2e8f0;border-radius:8px;text-align:center;'
            f'font-family:{font};font-size:15px;line-height:1.6;overflow-x:auto">{body}</div>'
        )
    return f'<span style="font-family:{font};font-size:1.03em">{body}</span>'


def _latex_to_katex_html(expr: str, *, display: bool = False) -> str:
    escaped = html.escape(expr or "", quote=True)
    if display:
        return f'<div class="math-display">\\[{escaped}\\]</div>'
    return f'<span class="math-inline">\\({escaped}\\)</span>'


def _restore_math(rendered_html: str, store: List[Tuple[bool, str]], math_mode: str) -> str:
    if not store:
        return rendered_html
    formatter = latex_to_email_html if math_mode == "email" else _latex_to_katex_html
    result = rendered_html
    for idx, (is_display, raw_expr) in enumerate(store):
        replacement = formatter(raw_expr, display=is_display)
        if is_display:
            token = f"ZZMATHDISPLAY{idx}ZZ"
            result = re.sub(rf"<p>\s*{token}\s*</p>", lambda _m, r=replacement: r, result)
            result = result.replace(token, replacement)
        else:
            result = result.replace(f"ZZMATHINLINE{idx}ZZ", replacement)
    return result


def render_plain_text_with_math(text: str, *, math_mode: str = "katex") -> str:
    """Escape plain text (abstracts/digests) while preserving or converting LaTeX math."""
    protected, store = _protect_math(text or "")
    escaped = html.escape(protected, quote=True)
    return _restore_math(escaped, store, math_mode)


def render_report(text: str, *, math_mode: str = "katex") -> str:
    """Render Markdown notes safely while protecting LaTeX formulas from Markdown mangling."""
    if math_mode not in ("katex", "email"):
        raise ValueError(f"Unsupported math_mode: {math_mode}")
    protected, store = _protect_math(text or "")
    rendered = markdown(protected, extensions=["tables", "sane_lists"])
    cleaned = bleach.clean(
        rendered,
        tags=_ALLOWED_TAGS,
        attributes=_ALLOWED_ATTRS,
        protocols=["https", "http"],
        strip=True,
    )
    return _restore_math(cleaned, store, math_mode)
