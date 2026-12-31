#!/usr/bin/env python3
"""Translate AnTT CPU specification definitions into Lean 4 core.

Reads surface `.antt` spec files under `crates/cpu/specs/` and emits Lean 4
modules under `lean/RatnesModel/Cpu/`.

Scope:
  - Translates definitions only: `abbrev` (with body), `record`, `data`, and an
    `unfoldable` that is a value.
  - Skips proof lemmas (plain non-`abbrev` declarations), opaque `unfoldable`
    Rattle contract wrappers (their type ends in `Type 0`), and `*Facts`, `Theorems`, and
    `Range` modules.
  - Fails loudly on any unhandled syntax, construct, import, or operator.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import pathlib
import sys
from typing import Dict, List, Optional, Sequence, Set, Tuple


DEFAULT_ROOT_MODULES = [
    "Ops",
    "Instructions",
    "Cycles",
    "Bus",
    "CycleStep",
    "Interrupts",
    "Unofficial",
]

SKIPPED_MODULE_SUFFIXES = ("Facts",)
SKIPPED_MODULE_NAMES = frozenset({"Theorems", "Range"})

# Lean 4 reserved keywords that must be escaped as «name» if used as identifiers.
LEAN_KEYWORDS = frozenset({
    "abbrev", "attribute", "axiom", "by", "catch", "class", "def", "deriving",
    "do", "else", "end", "example", "export", "extends", "finally", "for",
    "from", "fun", "have", "if", "import", "in", "inductive", "instance",
    "lemma", "let", "macro", "match", "mut", "mutual", "namespace",
    "noncomputable", "notation", "open", "partial", "prelude", "private",
    "protected", "rec", "return", "section", "set_option", "show", "structure",
    "syntax", "then", "theorem", "try", "universe", "unless", "unsafe",
    "variable", "where", "with",
})

# Operator table matching AnTT's standard library fixities (antt/crates/antt-native/modules/Nat.antt,
# antt/lib/src/{Bool,Path,Logic,List/Defs}.antt, rattle/logic/semantics/integers/src/Integer.antt,
# antt/crates/antt-elab/src/fixity.rs).
# Each entry: symbol -> (precedence, assoc in {'left', 'right', 'non'})
INFIX_OPS: Dict[str, Tuple[int, str]] = {
    "^": (75, "right"),
    "*": (70, "left"),
    "/": (70, "left"),
    "%": (70, "left"),
    "*ℤ": (70, "left"),
    "/ℤ": (70, "left"),
    "%ℤ": (70, "left"),
    "∷": (67, "right"),
    "+": (65, "left"),
    "-": (65, "left"),
    "++": (65, "left"),
    "+ℤ": (65, "left"),
    "-ℤ": (65, "left"),
    "≤": (50, "non"),
    "<": (50, "non"),
    "&&": (35, "left"),
    "||": (30, "left"),
    "≡": (4, "non"),
    "×": (2, "right"),
    "⊎": (1, "right"),
}

# Operator import spelling (`◌op◌`) -> bare operator symbol (`op`).
OP_HOLES_TO_SYM: Dict[str, str] = {f"◌{op}◌": op for op in INFIX_OPS}
# Proof-only operators that may appear on `from` lines (used only by skipped proofs).
PROOF_ONLY_IMPORTS: Dict[str, Set[str]] = {
    "std.Path": {"refl", "sym", "◌∙◌", "ap", "subst", "Path", "fun_ext"},
    "std.Logic": {"inl", "inr", "◌↔◌", "◌≢◌"},
}

# External AnTT imports mapped to Lean 4 core / RatnesModel.Prelude names.
# None as target means the name is handled as built-in syntax/operator.
EXTERNAL_MAPPINGS: Dict[Tuple[str, str], Optional[str]] = {
    # Prim.Native.Nat
    ("Prim.Native.Nat", "ℕ"): "Nat",
    ("Prim.Native.Nat", "zero"): "Nat.zero",
    ("Prim.Native.Nat", "suc"): "Nat.succ",
    ("Prim.Native.Nat", "◌+◌"): None,
    ("Prim.Native.Nat", "◌-◌"): None,
    ("Prim.Native.Nat", "◌*◌"): None,
    ("Prim.Native.Nat", "◌/◌"): None,
    ("Prim.Native.Nat", "◌%◌"): None,
    ("Prim.Native.Nat", "◌^◌"): None,
    ("Prim.Native.Nat", "◌<◌"): None,
    ("Prim.Native.Nat", "◌≤◌"): None,
    ("Prim.Native.Nat", "min"): "Nat.min",
    ("Prim.Native.Nat", "max"): "Nat.max",
    ("Prim.Native.Nat", "bit_and"): "Nat.land",
    ("Prim.Native.Nat", "bit_or"): "Nat.lor",
    ("Prim.Native.Nat", "bit_xor"): "Nat.xor",
    ("Prim.Native.Nat", "shift_left"): "Nat.shiftLeft",
    ("Prim.Native.Nat", "shift_right"): "Nat.shiftRight",
    ("Prim.Native.Nat", "log2"): "Nat.log2",
    # RattleIntegers.Integer
    ("RattleIntegers.Integer", "ℤ"): "Int",
    ("RattleIntegers.Integer", "pos"): "Int.ofNat",
    ("RattleIntegers.Integer", "negsuc"): "Int.negSucc",
    ("RattleIntegers.Integer", "difference"): "RatnesModel.Prelude.intDifference",
    ("RattleIntegers.Integer", "negative"): "RatnesModel.Prelude.intNegative",
    ("RattleIntegers.Integer", "neg_ℤ"): "RatnesModel.Prelude.intNeg",
    ("RattleIntegers.Integer", "◌+ℤ◌"): None,
    ("RattleIntegers.Integer", "◌-ℤ◌"): None,
    ("RattleIntegers.Integer", "◌*ℤ◌"): None,
    ("RattleIntegers.Integer", "◌/ℤ◌"): None,
    ("RattleIntegers.Integer", "◌%ℤ◌"): None,
    ("RattleIntegers.Integer", "floor_div"): "RatnesModel.Prelude.intFloorDiv",
    ("RattleIntegers.Integer", "modulo"): "RatnesModel.Prelude.intModulo",
    ("RattleIntegers.Integer", "eqb_ℤ"): "RatnesModel.Prelude.intEqb",
    ("RattleIntegers.Integer", "leb_ℤ"): "RatnesModel.Prelude.intLeb",
    ("RattleIntegers.Integer", "ltb_ℤ"): "RatnesModel.Prelude.intLtb",
    # native.Bool
    ("native.Bool", "eqb"): "Nat.beq",
    ("native.Bool", "leb"): "Nat.ble",
    ("native.Bool", "ltb"): "Nat.blt",
    # native.List
    ("native.List", "length"): "List.length",
    ("native.List", "get_or"): "List.getD",
    ("native.List", "get_elem?"): "RatnesModel.Prelude.listGetElem?",
    ("native.List", "take"): "List.take",
    ("native.List", "drop"): "List.drop",
    ("native.List", "set"): "List.set",
    ("native.List", "replicate"): "List.replicate",
    # std.Bool
    ("std.Bool", "Bool"): "Bool",
    ("std.Bool", "true"): "true",
    ("std.Bool", "false"): "false",
    ("std.Bool", "not"): "Bool.not",
    ("std.Bool", "cond"): "RatnesModel.Prelude.anttCond",
    ("std.Bool", "◌&&◌"): None,
    ("std.Bool", "◌||◌"): None,
    # std.List
    ("std.List", "List"): "List",
    ("std.List", "[]"): "[]",
    ("std.List", "◌∷◌"): None,
    ("std.List", "◌++◌"): None,
    # std.Option
    ("std.Option", "Option"): "Option",
    ("std.Option", "none"): "Option.none",
    ("std.Option", "some"): "Option.some",
    # std.Logic
    ("std.Logic", "◌⊎◌"): None,
    # std.Path
    ("std.Path", "◌≡◌"): None,
}

# Built-in AnTT symbols always in scope without imports (`Prim`).
BUILTIN_SYMBOLS: Dict[str, str] = {
    "⊥": "Empty",
    "¬": "RatnesModel.Prelude.AnTTNot",
    "Unit": "PUnit",
    "tt": "PUnit.unit",
}

UNSUPPORTED_TOP_KEYWORDS = frozenset({
    "axiom", "infix", "infixl", "infixr", "instance", "mod", "mutual",
    "open", "pattern", "postfix", "prefix", "ruleset", "use",
})

UNSUPPORTED_EXPR_TOKENS = frozenset({
    "?", "𝕀", "𝔽", "⊔", "coe", "fcoe", "tcoe", "hcom", "com",
    "unfold", "do", "←", "⦃", "⦄", "rw", "simp", "omega", "grind",
    "grind_qf", "cc", "search", "hlevel", "grw", "first_of", "absurd",
    "assumption", "reify", "where",
})


class ExportError(Exception):
    """Raised whenever an unsupported or malformed AnTT construct is encountered."""


def git_blob_hash(data: bytes) -> str:
    header = f"blob {len(data)}\0".encode("ascii")
    return hashlib.sha1(header + data).hexdigest()


# ---------------------------------------------------------------------------
# Lexer
# ---------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class Token:
    kind: str  # IDENT, NUM, SYM, EOF
    text: str
    line: int
    col: int
    space_before: bool


DELIMITERS = set("(){};,.")
FREE_STANDING_SYMS = set("[]|")
SINGLE_SYMS = set("→↦λ×=:")
NAME_STOP = DELIMITERS | set(" \t\r\n\"@«»⦃⦄")


def tokenize(src: str, filename: str) -> List[Token]:
    tokens: List[Token] = []
    i = 0
    n = len(src)
    line = 1
    col = 0
    space_before = True

    def err(msg: str, ln: int = line, cl: int = col) -> ExportError:
        return ExportError(f"{filename}:{ln}:{cl + 1}: {msg}")

    while i < n:
        ch = src[i]
        # Whitespace
        if ch in " \t\r\n":
            space_before = True
            if ch == "\n":
                line += 1
                col = 0
            else:
                col += 1
            i += 1
            continue

        # Line comment `--`
        if ch == "-" and i + 1 < n and src[i + 1] == "-":
            if space_before or col == 0:
                space_before = True
                while i < n and src[i] != "\n":
                    i += 1
                    col += 1
                continue

        # Block comment `{- ... -}` (nested)
        if ch == "{" and i + 1 < n and src[i + 1] == "-":
            start_ln, start_col = line, col
            depth = 1
            i += 2
            col += 2
            while i < n and depth > 0:
                if src[i] == "{" and i + 1 < n and src[i + 1] == "-":
                    depth += 1
                    i += 2
                    col += 2
                elif src[i] == "-" and i + 1 < n and src[i + 1] == "}":
                    depth -= 1
                    i += 2
                    col += 2
                elif src[i] == "\n":
                    line += 1
                    col = 0
                    i += 1
                else:
                    i += 1
                    col += 1
            if depth != 0:
                raise err("unclosed block comment `{-`", start_ln, start_col)
            space_before = True
            continue

        # Hole `{! ... !}` -> refuse explicitly
        if ch == "{" and i + 1 < n and src[i + 1] == "!":
            raise err("holes `{! ... !}` are not supported")

        # String literals -> refuse explicitly
        if ch == '"':
            raise err("string literals are not supported")

        # Instance braces -> refuse explicitly
        if ch in "⦃⦄":
            raise err(f"instance bracket `{ch}` is not supported")

        # `@` -> refuse explicitly
        if ch == "@":
            raise err("`@` syntax is not supported")

        # Escaped identifier `«...»`
        if ch == "«":
            start_ln, start_col = line, col
            end = src.find("»", i + 1)
            if end == -1 or "\n" in src[i + 1 : end]:
                raise err("unclosed escaped identifier `«`", start_ln, start_col)
            text = src[i : end + 1]
            tokens.append(Token("IDENT", text, start_ln, start_col, space_before))
            col += end + 1 - i
            i = end + 1
            space_before = False
            continue
        if ch == "»":
            raise err("unexpected `»`")

        # Empty list constructor `[]` is a single IDENT token in AnTT.
        if ch == "[" and i + 1 < n and src[i + 1] == "]":
            tokens.append(Token("IDENT", "[]", line, col, space_before))
            i += 2
            col += 2
            space_before = False
            continue

        # Single-character delimiters
        if ch in DELIMITERS:
            tokens.append(Token("SYM", ch, line, col, space_before))
            i += 1
            col += 1
            space_before = False
            continue

        # Words / operators / numerals
        start = i
        start_col = col
        while i < n and src[i] not in NAME_STOP:
            # Stop before `--` comment if it starts a new token; otherwise include.
            i += 1
            col += 1
        word = src[start:i]

        # Classify numeral vs symbol vs identifier
        if word in SINGLE_SYMS or word in FREE_STANDING_SYMS:
            tokens.append(Token("SYM", word, line, start_col, space_before))
        elif word[0].isdigit():
            # Validate integer literal (decimal, 0x, 0b, 0o with optional `_`)
            clean = word.replace("_", "")
            try:
                int(clean, 0)
            except ValueError as exc:
                raise err(f"invalid numeral `{word}`", line, start_col) from exc
            tokens.append(Token("NUM", word, line, start_col, space_before))
        elif word.startswith("b'") and word.endswith("'"):
            raise err(f"byte literal `{word}` is not supported", line, start_col)
        else:
            tokens.append(Token("IDENT", word, line, start_col, space_before))
        space_before = False

    tokens.append(Token("EOF", "", line, col, True))
    return tokens


# ---------------------------------------------------------------------------
# AST
# ---------------------------------------------------------------------------

@dataclasses.dataclass
class ImportDecl:
    module: str
    items: List[str]
    line: int


@dataclasses.dataclass
class BinderGroup:
    names: List[str]
    ty: "Expr"
    implicit: bool


@dataclasses.dataclass
class DataCtor:
    names: List[str]
    ty: "Expr"


@dataclasses.dataclass
class DataDecl:
    name: str
    params: List[BinderGroup]
    ctors: List[DataCtor]
    pub: bool
    line: int


@dataclasses.dataclass
class RecordField:
    name: str
    ty: "Expr"
    pub: bool


@dataclasses.dataclass
class RecordDecl:
    name: str
    params: List[BinderGroup]
    fields: List[RecordField]
    pub: bool
    line: int


@dataclasses.dataclass
class Clause:
    implicit_pats: List[Tuple[str, str]]  # (param_name, bound_name) from `{S = S}`
    pats: List["Pat"]
    body: "Expr"
    line: int


@dataclasses.dataclass
class AbbrevDecl:
    name: str
    ty: "Expr"
    clauses: List[Clause]
    pub: bool
    line: int


@dataclasses.dataclass
class SkippedDecl:
    name: str
    kind: str  # "unfoldable" or "proof"
    line: int


class Pat:
    pass


@dataclasses.dataclass
class PVar(Pat):
    name: str  # "_" for wildcard


@dataclasses.dataclass
class PCon(Pat):
    head: str
    args: List[Pat]


@dataclasses.dataclass
class PCons(Pat):
    head: Pat
    tail: Pat


class Expr:
    pass


@dataclasses.dataclass
class EVar(Expr):
    name: str


@dataclasses.dataclass
class ENum(Expr):
    value: int


@dataclasses.dataclass
class EType0(Expr):
    pass


@dataclasses.dataclass
class EApp(Expr):
    fn: Expr
    arg: Expr


@dataclasses.dataclass
class EBinOp(Expr):
    op: str
    left: Expr
    right: Expr


@dataclasses.dataclass
class EArrow(Expr):
    dom: Expr
    cod: Expr


@dataclasses.dataclass
class EPi(Expr):
    binders: List[BinderGroup]
    cod: Expr


@dataclasses.dataclass
class ELam(Expr):
    params: List[Tuple[str, Optional[Expr]]]
    body: Expr


@dataclasses.dataclass
class ELet(Expr):
    name: str
    ty: Optional[Expr]
    val: Expr
    body: Expr


@dataclasses.dataclass
class EProj(Expr):
    base: Expr
    field: str  # field name or "0"/"1"


@dataclasses.dataclass
class ETuple(Expr):
    fst: Expr
    snd: Expr


@dataclasses.dataclass
class ERecord(Expr):
    base: Optional[Expr]
    fields: List[Tuple[str, Expr]]


@dataclasses.dataclass
class EElim(Expr):
    scrut: Expr
    arms: List[Tuple[Pat, Expr]]


@dataclasses.dataclass
class ParsedModule:
    name: str
    path: pathlib.Path
    blob_hash: str
    imports: List[ImportDecl]
    decls: List[object]  # DataDecl | RecordDecl | AbbrevDecl | SkippedDecl


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

class Parser:
    def __init__(self, tokens: List[Token], filename: str):
        self.tokens = tokens
        self.pos = 0
        self.filename = filename
        self.active_ops: Set[str] = {"×"}

    def cur(self) -> Token:
        return self.tokens[self.pos]

    def peek(self, offset: int = 1) -> Token:
        idx = min(self.pos + offset, len(self.tokens) - 1)
        return self.tokens[idx]

    def bump(self) -> Token:
        tok = self.tokens[self.pos]
        if tok.kind != "EOF":
            self.pos += 1
        return tok

    def err(self, msg: str, tok: Optional[Token] = None) -> ExportError:
        t = tok or self.cur()
        return ExportError(f"{self.filename}:{t.line}:{t.col + 1}: {msg}")

    def expect_sym(self, s: str) -> Token:
        t = self.cur()
        if t.kind != "SYM" or t.text != s:
            raise self.err(f"expected `{s}`, got `{t.text or 'EOF'}`")
        return self.bump()

    def expect_kw(self, kw: str) -> Token:
        t = self.cur()
        if t.kind != "IDENT" or t.text != kw:
            raise self.err(f"expected `{kw}`, got `{t.text or 'EOF'}`")
        return self.bump()

    def expect_ident(self) -> Token:
        t = self.cur()
        if t.kind != "IDENT":
            raise self.err(f"expected identifier, got `{t.text or 'EOF'}`")
        return self.bump()

    def at_sym(self, s: str) -> bool:
        t = self.cur()
        return t.kind == "SYM" and t.text == s

    def at_kw(self, kw: str) -> bool:
        t = self.cur()
        return t.kind == "IDENT" and t.text == kw

    def at_eof(self) -> bool:
        return self.cur().kind == "EOF"

    def at_top_level(self) -> bool:
        return not self.at_eof() and self.cur().col == 0

    def parse_file(self, mod_name: str, path: pathlib.Path, blob_hash: str) -> ParsedModule:
        imports: List[ImportDecl] = []
        decls: List[object] = []

        while not self.at_eof():
            if self.cur().col != 0:
                raise self.err(f"unexpected indented token `{self.cur().text}` at top level")

            tok = self.cur()
            if self.at_kw("from"):
                imp = self.parse_import()
                imports.append(imp)
                for item in imp.items:
                    if item in OP_HOLES_TO_SYM:
                        self.active_ops.add(OP_HOLES_TO_SYM[item])
                continue

            if tok.kind == "IDENT" and tok.text in UNSUPPORTED_TOP_KEYWORDS:
                raise self.err(f"unsupported top-level declaration `{tok.text}`")

            # Peek visibility / declaration kind
            if self.at_kw("abbrev"):
                decls.append(self.parse_abbrev())
            elif self.at_kw("unfoldable"):
                if self.is_statement():
                    decls.append(self.skip_non_abbrev(kind="unfoldable"))
                else:
                    decls.append(self.parse_abbrev(kw="unfoldable"))
            elif self.at_kw("data") or (self.at_kw("pub") and self.peek().text == "data"):
                decls.append(self.parse_data())
            elif self.at_kw("record") or (self.at_kw("pub") and self.peek().text == "record"):
                decls.append(self.parse_record())
            elif self.at_kw("pub") and self.peek().text in UNSUPPORTED_TOP_KEYWORDS:
                raise self.err(
                    f"unsupported top-level declaration `pub {self.peek().text}`",
                    self.peek(),
                )
            elif self.looks_like_signature():
                decls.append(self.skip_non_abbrev(kind="proof"))
            else:
                raise self.err(f"unrecognized top-level construct starting with `{tok.text}`")

        return ParsedModule(
            name=mod_name,
            path=path,
            blob_hash=blob_hash,
            imports=imports,
            decls=decls,
        )

    def looks_like_signature(self) -> bool:
        """True if current column-0 tokens start `[pub] <name> [{...}] :`."""
        idx = self.pos
        if self.tokens[idx].kind == "IDENT" and self.tokens[idx].text == "pub":
            idx += 1
        if self.tokens[idx].kind != "IDENT":
            return False
        idx += 1
        if self.tokens[idx].kind == "SYM" and self.tokens[idx].text == "{":
            # Skip optional level parameter list `{ℓ ...}`
            depth = 0
            while idx < len(self.tokens) and self.tokens[idx].kind != "EOF":
                if self.tokens[idx].kind == "SYM" and self.tokens[idx].text == "{":
                    depth += 1
                elif self.tokens[idx].kind == "SYM" and self.tokens[idx].text == "}":
                    depth -= 1
                    if depth == 0:
                        idx += 1
                        break
                idx += 1
        return self.tokens[idx].kind == "SYM" and self.tokens[idx].text == ":"

    def is_statement(self) -> bool:
        """True if the signature at the cursor ends in `Type 0`: a contract, not a value."""
        idx = self.pos + 1
        while self.tokens[idx].kind != "EOF" and self.tokens[idx].col != 0:
            idx += 1
        return [t.text for t in self.tokens[idx - 2 : idx]] == ["Type", "0"]

    def parse_import(self) -> ImportDecl:
        start = self.expect_kw("from")
        parts = [self.expect_ident().text]
        while self.at_sym("."):
            self.bump()
            parts.append(self.expect_ident().text)
        module = ".".join(parts)
        self.expect_kw("use")
        items: List[str] = []
        while not self.at_eof() and not self.at_top_level():
            item_tok = self.expect_ident()
            if item_tok.text == "*":
                raise self.err("glob imports (`use *`) are not supported", item_tok)
            if self.at_kw("as"):
                raise self.err("renamed imports (`as`) are not supported")
            items.append(item_tok.text)
            if self.at_sym(","):
                self.bump()
            else:
                break
        if not items:
            raise self.err("empty `use` list", start)
        if not self.at_eof() and not self.at_top_level():
            raise self.err(f"unexpected token `{self.cur().text}` in `from ... use` header")
        return ImportDecl(module=module, items=items, line=start.line)

    def parse_data(self) -> DataDecl:
        pub = False
        start_tok = self.cur()
        if self.at_kw("pub"):
            pub = True
            self.bump()
        self.expect_kw("data")
        name_tok = self.expect_ident()
        params = self.parse_decl_params()
        self.expect_sym(":")
        self.expect_type0()
        self.expect_kw("where")
        ctors: List[DataCtor] = []
        while not self.at_eof() and self.cur().col > 0:
            ctor_col = self.cur().col
            names: List[str] = []
            while not self.at_sym(":"):
                if self.at_eof() or self.cur().col == 0:
                    raise self.err("expected `:` in data constructor declaration")
                names.append(self.expect_ident().text)
            if not names:
                raise self.err("missing constructor name in `data` declaration")
            self.expect_sym(":")
            ty = self.parse_expr_in_block(min_col=ctor_col + 1)
            ctors.append(DataCtor(names=names, ty=ty))
        if not ctors:
            raise self.err(f"`data {name_tok.text}` has no constructors", name_tok)
        return DataDecl(
            name=name_tok.text,
            params=params,
            ctors=ctors,
            pub=pub,
            line=start_tok.line,
        )

    def parse_record(self) -> RecordDecl:
        pub = False
        start_tok = self.cur()
        if self.at_kw("pub"):
            pub = True
            self.bump()
        self.expect_kw("record")
        name_tok = self.expect_ident()
        params = self.parse_decl_params()
        self.expect_sym(":")
        self.expect_type0()
        self.expect_kw("where")
        fields: List[RecordField] = []
        while not self.at_eof() and self.cur().col > 0:
            field_col = self.cur().col
            fpub = False
            if self.at_kw("pub"):
                fpub = True
                self.bump()
            if self.at_kw("open"):
                raise self.err("`open` inside `record` is not supported")
            fname = self.expect_ident().text
            if self.at_kw("as"):
                raise self.err("`as` field alias inside `record` is not supported")
            self.expect_sym(":")
            fty = self.parse_expr_in_block(min_col=field_col + 1)
            fields.append(RecordField(name=fname, ty=fty, pub=fpub))
        if not fields:
            raise self.err(f"`record {name_tok.text}` has no fields", name_tok)
        return RecordDecl(
            name=name_tok.text,
            params=params,
            fields=fields,
            pub=pub,
            line=start_tok.line,
        )

    def parse_decl_params(self) -> List[BinderGroup]:
        params: List[BinderGroup] = []
        while self.at_sym("(") or self.at_sym("{"):
            implicit = self.at_sym("{")
            open_tok = self.bump()
            close_sym = "}" if implicit else ")"
            names: List[str] = []
            while not self.at_sym(":"):
                if self.at_sym(close_sym):
                    raise self.err(
                        "level parameters or untyped parameters on data/record are not supported",
                        open_tok,
                    )
                names.append(self.expect_ident().text)
            self.expect_sym(":")
            ty = self.parse_expr()
            self.expect_sym(close_sym)
            params.append(BinderGroup(names=names, ty=ty, implicit=implicit))
        return params

    def expect_type0(self) -> None:
        t = self.expect_kw("Type")
        if self.cur().kind != "NUM" or self.cur().text != "0":
            raise self.err(
                f"only `Type 0` is supported, got `Type {self.cur().text}`", t
            )
        self.bump()

    def parse_abbrev(self, kw: str = "abbrev") -> AbbrevDecl:
        start_tok = self.expect_kw(kw)
        pub = False
        if self.at_kw("pub"):
            pub = True
            self.bump()
        name_tok = self.expect_ident()
        name = name_tok.text
        if self.at_sym("{"):
            raise self.err(f"level parameters on `abbrev {name}` are not supported")
        self.expect_sym(":")
        ty = self.parse_expr_in_block(min_col=1)

        if self.at_top_level() and self.at_kw("unfolding"):
            raise self.err(f"`unfolding` on `abbrev {name}` is not supported")

        clauses: List[Clause] = []
        while self.at_top_level() and self.cur().kind == "IDENT" and self.cur().text == name:
            # Make sure it's not a second signature `name : ...`
            if self.peek().kind == "SYM" and self.peek().text == ":":
                raise self.err(f"duplicate signature for `{name}`")
            clauses.append(self.parse_clause(name))

        if not clauses:
            raise self.err(f"`abbrev {name}` has no defining clause", name_tok)

        # Verify uniform pattern count across all clauses
        arity = len(clauses[0].pats)
        for cl in clauses[1:]:
            if len(cl.pats) != arity:
                raise ExportError(
                    f"{self.filename}:{cl.line}:1: inconsistent clause arity for `{name}` "
                    f"(expected {arity}, got {len(cl.pats)})"
                )
        return AbbrevDecl(name=name, ty=ty, clauses=clauses, pub=pub, line=start_tok.line)

    def parse_clause(self, expected_name: str) -> Clause:
        head = self.expect_kw(expected_name)
        implicit_pats: List[Tuple[str, str]] = []
        pats: List[Pat] = []

        while not self.at_sym("="):
            if self.at_eof():
                raise self.err(f"expected `=` in clause for `{expected_name}`")
            if self.at_sym("{"):
                # Named implicit pattern `{S = S}` or pun `{S}`
                self.bump()
                pname = self.expect_ident().text
                if self.at_sym("="):
                    self.bump()
                    bname = self.expect_ident().text
                else:
                    bname = pname
                self.expect_sym("}")
                if pats:
                    raise self.err(
                        "implicit pattern `{...}` after explicit patterns is not supported"
                    )
                implicit_pats.append((pname, bname))
            else:
                pats.append(self.parse_atom_pat())

        self.expect_sym("=")
        body = self.parse_expr_in_block(min_col=1)
        return Clause(implicit_pats=implicit_pats, pats=pats, body=body, line=head.line)

    def skip_non_abbrev(self, kind: str) -> SkippedDecl:
        """Skip a non-abbrev `unfoldable` contract wrapper or plain proof lemma."""
        start = self.cur()
        if kind == "unfoldable":
            self.expect_kw("unfoldable")
        if self.at_kw("pub"):
            self.bump()
        name_tok = self.expect_ident()
        name = name_tok.text
        # Skip rest of signature (until next col-0 token)
        while not self.at_eof() and not self.at_top_level():
            self.bump()
        # Optional `unfolding ...` line(s) at col 0
        if self.at_top_level() and self.at_kw("unfolding"):
            self.bump()
            while not self.at_eof() and not self.at_top_level():
                self.bump()
        # Skip clauses starting with `name` at col 0
        saw_clause = False
        while self.at_top_level() and self.cur().kind == "IDENT" and self.cur().text == name:
            if self.peek().kind == "SYM" and self.peek().text == ":":
                break
            saw_clause = True
            self.bump()
            while not self.at_eof() and not self.at_top_level():
                self.bump()
        if not saw_clause:
            raise self.err(f"skipped `{kind}` declaration `{name}` has no clauses", name_tok)
        return SkippedDecl(name=name, kind=kind, line=start.line)

    # ---- Patterns ----

    def parse_pat(self) -> Pat:
        """Parse a pattern in an `elim` arm (allows cons `p1 ∷ p2` and constructor apps)."""
        left = self.parse_app_pat()
        if self.cur().kind == "IDENT" and self.cur().text == "∷":
            self.bump()
            right = self.parse_pat()
            return PCons(head=left, tail=right)
        return left

    def parse_app_pat(self) -> Pat:
        first = self.parse_atom_pat()
        if not isinstance(first, PVar) or first.name == "_" or first.name == "[]":
            return first
        args: List[Pat] = []
        while not self.at_eof() and not self.at_sym("↦") and not self.at_sym(")"):
            if self.cur().kind == "IDENT" and self.cur().text == "∷":
                break
            if self.at_sym("{"):
                raise self.err("implicit constructor pattern `{...}` in `elim` is not supported")
            args.append(self.parse_atom_pat())
        if args:
            return PCon(head=first.name, args=args)
        return first

    def parse_atom_pat(self) -> Pat:
        t = self.cur()
        if self.at_sym("("):
            self.bump()
            p = self.parse_pat()
            if self.at_sym("→"):
                raise self.err("induction hypothesis pattern `(x → ih)` is not supported")
            if self.at_sym(","):
                raise self.err("tuple patterns are not supported")
            self.expect_sym(")")
            return p
        if self.at_kw("record"):
            raise self.err("record patterns are not supported")
        if t.kind == "IDENT":
            if t.text in UNSUPPORTED_EXPR_TOKENS:
                raise self.err(f"unsupported token `{t.text}` in pattern")
            self.bump()
            if self.at_sym(".") and not self.cur().space_before:
                raise self.err("qualified constructor patterns are not supported")
            return PVar(name=t.text)
        raise self.err(f"unexpected token `{t.text or 'EOF'}` in pattern")

    # ---- Expressions & Types ----

    def parse_expr_in_block(self, min_col: int) -> Expr:
        """Parse an expression that ends when column drops below `min_col` (at bracket depth 0)."""
        saved_min = getattr(self, "_min_col", 0)
        self._min_col = min_col
        try:
            expr = self.parse_expr()
        finally:
            self._min_col = saved_min
        if not self.at_eof() and self.cur().col >= min_col:
            raise self.err(
                f"unexpected trailing token `{self.cur().text}` at col {self.cur().col + 1}"
            )
        return expr

    def expr_ended(self) -> bool:
        if self.at_eof():
            return True
        t = self.cur()
        if t.col < getattr(self, "_min_col", 0):
            return True
        if t.kind == "SYM" and t.text in (")", "}", "]", ";", ",", "|", "=", "↦"):
            return True
        if t.kind == "IDENT" and t.text == "in":
            return True
        return False

    def parse_expr(self) -> Expr:
        if self.at_kw("let"):
            return self.parse_let()
        if self.at_sym("λ"):
            return self.parse_lam()
        return self.parse_pi_or_arrow()

    def parse_let(self) -> Expr:
        self.expect_kw("let")
        name_tok = self.expect_ident()
        if name_tok.text in ("record", "instance"):
            raise self.err(f"`let {name_tok.text}` is not supported", name_tok)
        ty: Optional[Expr] = None
        if self.at_sym(":"):
            self.bump()
            ty = self.parse_expr()
        self.expect_sym("=")
        val = self.parse_expr()
        self.expect_kw("in")
        body = self.parse_expr()
        return ELet(name=name_tok.text, ty=ty, val=val, body=body)

    def parse_lam(self) -> Expr:
        self.expect_sym("λ")
        params: List[Tuple[str, Optional[Expr]]] = []
        while not self.at_sym("."):
            if self.at_eof():
                raise self.err("expected `.` in lambda expression")
            if self.at_sym("("):
                self.bump()
                names: List[str] = []
                while not self.at_sym(":"):
                    if self.at_sym(",") or self.at_sym(")"):
                        raise self.err("pattern binders in `λ` are not supported")
                    names.append(self.expect_ident().text)
                self.expect_sym(":")
                ty = self.parse_expr()
                self.expect_sym(")")
                for nm in names:
                    params.append((nm, ty))
            elif self.at_sym("{"):
                raise self.err("implicit binders in `λ` are not supported")
            else:
                nm = self.expect_ident().text
                if nm == "record":
                    raise self.err("record pattern in `λ` is not supported")
                params.append((nm, None))
        if not params:
            raise self.err("lambda with no binders")
        self.expect_sym(".")
        body = self.parse_expr()
        return ELam(params=params, body=body)

    def starts_typed_binder(self) -> bool:
        """Look ahead to check if `(` or `{` starts `(x y : T)` / `{x y : T}`."""
        if not (self.at_sym("(") or self.at_sym("{")):
            return False
        close_sym = "}" if self.at_sym("{") else ")"
        i = self.pos + 1
        count = 0
        while i < len(self.tokens):
            t = self.tokens[i]
            if t.kind == "IDENT":
                count += 1
                i += 1
            elif t.kind == "SYM" and t.text == ":":
                if count == 0:
                    return False
                # Find matching close bracket
                depth = 1
                j = i + 1
                while j < len(self.tokens) and depth > 0:
                    tj = self.tokens[j]
                    if tj.kind == "SYM" and tj.text in ("(", "{", "["):
                        depth += 1
                    elif tj.kind == "SYM" and tj.text in (")", "}", "]"):
                        depth -= 1
                    j += 1
                if depth != 0:
                    return False
                # Verify close bracket kind matches
                if self.tokens[j - 1].text != close_sym:
                    return False
                return True
            else:
                return False
        return False

    def parse_pi_or_arrow(self) -> Expr:
        # Dependent binder telescope `(x : A) (y : B) → C` or `{S : Type 0} → C`
        if self.starts_typed_binder():
            binders: List[BinderGroup] = []
            while self.starts_typed_binder():
                implicit = self.at_sym("{")
                self.bump()
                close_sym = "}" if implicit else ")"
                names: List[str] = []
                while not self.at_sym(":"):
                    names.append(self.expect_ident().text)
                self.expect_sym(":")
                saved = getattr(self, "_min_col", 0)
                self._min_col = 0
                try:
                    ty = self.parse_expr()
                finally:
                    self._min_col = saved
                self.expect_sym(close_sym)
                binders.append(BinderGroup(names=names, ty=ty, implicit=implicit))
            if self.at_sym("×"):
                raise self.err("dependent Sigma `(x : A) × B` is not supported")
            self.expect_sym("→")
            cod = self.parse_expr()
            return EPi(binders=binders, cod=cod)

        left = self.parse_infix(min_prec=0)
        if not self.expr_ended() and self.at_sym("→"):
            self.bump()
            cod = self.parse_expr()
            return EArrow(dom=left, cod=cod)
        return left

    def peek_infix_op(self) -> Optional[Tuple[str, int, str]]:
        if self.expr_ended():
            return None
        t = self.cur()
        if t.kind in ("IDENT", "SYM") and t.text in INFIX_OPS:
            op = t.text
            if op not in self.active_ops:
                raise self.err(f"operator `{op}` used without corresponding import")
            prec, assoc = INFIX_OPS[op]
            return (op, prec, assoc)
        return None

    def parse_infix(self, min_prec: int) -> Expr:
        left = self.parse_app()
        while True:
            info = self.peek_infix_op()
            if info is None:
                break
            op, prec, assoc = info
            if prec < min_prec:
                break
            op_tok = self.bump()
            if self.at_kw("let") or self.at_sym("λ"):
                right = self.parse_expr()
            else:
                next_min = prec + 1 if assoc in ("left", "non") else prec
                right = self.parse_infix(next_min)
                if assoc == "non":
                    nxt = self.peek_infix_op()
                    if nxt is not None and nxt[1] == prec:
                        raise self.err(
                            f"non-associative operator `{op}` chained with `{nxt[0]}`",
                            op_tok,
                        )
            left = EBinOp(op=op, left=left, right=right)
        return left

    def can_start_atom(self) -> bool:
        if self.expr_ended():
            return False
        t = self.cur()
        if t.kind == "NUM":
            return True
        if t.kind == "SYM":
            return t.text in ("(", "{")
        if t.kind == "IDENT":
            if t.text in INFIX_OPS:
                return False
            if t.text in ("in", "where", "as"):
                return False
            return True
        return False

    def parse_app(self) -> Expr:
        fn = self.parse_atom_with_proj()
        while True:
            if self.expr_ended():
                break
            # Trailing `λ` or `let` may end an application spine without parens
            if self.at_sym("λ") or self.at_kw("let"):
                arg = self.parse_expr()
                fn = EApp(fn=fn, arg=arg)
                break
            if self.at_sym("{"):
                raise self.err("explicit named implicit argument `{x = e}` in expression is not supported")
            if not self.can_start_atom():
                break
            arg = self.parse_atom_with_proj()
            fn = EApp(fn=fn, arg=arg)
        return fn

    def parse_atom_with_proj(self) -> Expr:
        expr = self.parse_atom()
        # Postfix projections `.field` / `.0` / `.1` (must have no space before `.`)
        while (
            not self.at_eof()
            and self.at_sym(".")
            and not self.cur().space_before
        ):
            dot_tok = self.bump()
            ft = self.cur()
            if ft.space_before:
                raise self.err("unexpected whitespace after `.`", dot_tok)
            if ft.kind == "NUM":
                if ft.text not in ("0", "1"):
                    raise self.err(
                        f"flat tuple projection `.{ft.text}` (index >= 2) is not supported",
                        ft,
                    )
                self.bump()
                expr = EProj(base=expr, field=ft.text)
            elif ft.kind == "IDENT":
                self.bump()
                expr = EProj(base=expr, field=ft.text)
            else:
                raise self.err(f"expected field name after `.`, got `{ft.text}`", ft)
        return expr

    def parse_atom(self) -> Expr:
        t = self.cur()
        if t.kind == "NUM":
            self.bump()
            return ENum(value=int(t.text.replace("_", ""), 0))

        if self.at_sym("("):
            return self.parse_paren_or_tuple()

        if self.at_kw("Type"):
            self.expect_type0()
            return EType0()

        if self.at_kw("record"):
            return self.parse_record_expr()

        if self.at_kw("elim"):
            return self.parse_elim_expr()

        if self.at_sym("["):
            raise self.err("bracketed list literal `[ a, b ]` or system `[ ... ]` is not supported")

        if t.kind == "IDENT":
            if t.text in UNSUPPORTED_EXPR_TOKENS or t.text.startswith("?"):
                raise self.err(f"unsupported expression token `{t.text}`")
            if t.text == "_":
                raise self.err("wildcard `_` in expression position is not supported")
            if "◌" in t.text:
                raise self.err(f"operator section/name `{t.text}` as expression is not supported")
            self.bump()
            return EVar(name=t.text)

        raise self.err(f"unexpected token `{t.text or 'EOF'}` in expression")

    def parse_paren_or_tuple(self) -> Expr:
        open_tok = self.expect_sym("(")
        saved = getattr(self, "_min_col", 0)
        self._min_col = 0
        try:
            first = self.parse_expr()
            if self.at_sym(","):
                items = [first]
                while self.at_sym(","):
                    self.bump()
                    if self.at_sym(")"):
                        break
                    items.append(self.parse_expr())
                self.expect_sym(")")
                if len(items) != 2:
                    raise self.err(
                        f"flat {len(items)}-tuple is not supported (only 2-tuples)",
                        open_tok,
                    )
                return ETuple(fst=items[0], snd=items[1])
            self.expect_sym(")")
            return first
        finally:
            self._min_col = saved

    def parse_record_expr(self) -> Expr:
        rec_tok = self.expect_kw("record")
        base: Optional[Expr] = None
        if not self.at_sym("{"):
            base = self.parse_atom_with_proj()
        self.expect_sym("{")
        saved = getattr(self, "_min_col", 0)
        self._min_col = 0
        fields: List[Tuple[str, Expr]] = []
        try:
            while not self.at_sym("}"):
                fname_tok = self.expect_ident()
                if self.at_sym("."):
                    raise self.err("nested record update `f.g = e` is not supported")
                if self.at_sym(":"):
                    raise self.err("anonymous structural record types `record { f : T }` are not supported")
                self.expect_sym("=")
                fval = self.parse_expr()
                fields.append((fname_tok.text, fval))
                if self.at_sym(";"):
                    self.bump()
                else:
                    break
            self.expect_sym("}")
        finally:
            self._min_col = saved
        if not fields:
            raise self.err("empty `record {}` is not supported", rec_tok)
        return ERecord(base=base, fields=fields)

    def parse_elim_expr(self) -> Expr:
        elim_tok = self.expect_kw("elim")
        if self.at_sym("["):
            raise self.err("lambda-form `elim [ ... ]` is not supported", elim_tok)
        scrut = self.parse_atom_with_proj()
        if self.at_kw("as"):
            raise self.err("`elim ... as P [ ... ]` with explicit motive is not supported")
        self.expect_sym("[")
        saved = getattr(self, "_min_col", 0)
        self._min_col = 0
        arms: List[Tuple[Pat, Expr]] = []
        try:
            if self.at_sym("|"):
                self.bump()
            while not self.at_sym("]"):
                pat = self.parse_pat()
                self.expect_sym("↦")
                body = self.parse_expr()
                arms.append((pat, body))
                if self.at_sym("|"):
                    self.bump()
                else:
                    break
            self.expect_sym("]")
        finally:
            self._min_col = saved
        if not arms:
            raise self.err("empty absurd `elim e [ ]` is not supported", elim_tok)
        return EElim(scrut=scrut, arms=arms)


# ---------------------------------------------------------------------------
# Emitter (AST -> Lean 4)
# ---------------------------------------------------------------------------

def escape_ident(name: str) -> str:
    if name.startswith("«") and name.endswith("»"):
        return name
    if name in LEAN_KEYWORDS:
        return f"«{name}»"
    return name


class Emitter:
    def __init__(
        self,
        mod: ParsedModule,
        exported_by_sibling: Dict[str, Set[str]],
    ):
        self.mod = mod
        self.exported_by_sibling = exported_by_sibling
        # name -> Lean spelling (from external libs)
        self.ext_map: Dict[str, str] = dict(BUILTIN_SYMBOLS)
        # sibling module name -> list of imported exported names
        self.sibling_opens: List[Tuple[str, List[str]]] = []
        # track names imported only for proofs so we detect accidental use
        self.proof_only_names: Set[str] = set()
        self._resolve_imports()

    def _resolve_imports(self) -> None:
        prefix = "Rattle.cpu.specs."
        for imp in self.mod.imports:
            if imp.module.startswith(prefix):
                sib = imp.module[len(prefix) :]
                if sib in SKIPPED_MODULE_NAMES or sib.endswith(SKIPPED_MODULE_SUFFIXES):
                    raise ExportError(
                        f"{self.mod.path}:{imp.line}: definition module imports skipped module `{imp.module}`"
                    )
                if sib not in self.exported_by_sibling:
                    raise ExportError(
                        f"{self.mod.path}:{imp.line}: unknown sibling module `{imp.module}`"
                    )
                avail = self.exported_by_sibling[sib]
                opened = [escape_ident(it) for it in imp.items if it in avail]
                for it in imp.items:
                    if it not in avail:
                        self.proof_only_names.add(it)
                self.sibling_opens.append((sib, opened))
            else:
                for it in imp.items:
                    key = (imp.module, it)
                    if key in EXTERNAL_MAPPINGS:
                        target = EXTERNAL_MAPPINGS[key]
                        if target is not None:
                            self.ext_map[it] = target
                    elif it in PROOF_ONLY_IMPORTS.get(imp.module, set()):
                        self.proof_only_names.add(it)
                    else:
                        raise ExportError(
                            f"{self.mod.path}:{imp.line}: unsupported import `{it}` from `{imp.module}`"
                        )

    def emit_module(self) -> str:
        rel_src = f"crates/cpu/specs/{self.mod.name}.antt"
        lines: List[str] = [
            "/-",
            "  Generated by tools/lean/export.py -- DO NOT EDIT BY HAND.",
            f"  Source: {rel_src}",
            f"  Git blob: {self.mod.blob_hash}",
            "-/",
            "import RatnesModel.Prelude",
        ]
        seen_imports: Set[str] = set()
        for sib, _ in self.sibling_opens:
            if sib not in seen_imports:
                lines.append(f"import RatnesModel.Cpu.{sib}")
                seen_imports.add(sib)

        lines.append("")
        lines.append(f"namespace RatnesModel.Cpu.{self.mod.name}")
        lines.append("")
        lines.append("open RatnesModel.Prelude")
        for sib, opened in self.sibling_opens:
            if opened:
                lines.append(f"open RatnesModel.Cpu.{sib} ({' '.join(opened)})")
        lines.append("")

        for decl in self.mod.decls:
            if isinstance(decl, SkippedDecl):
                continue
            elif isinstance(decl, DataDecl):
                lines.extend(self.emit_data(decl))
                lines.append("")
            elif isinstance(decl, RecordDecl):
                lines.extend(self.emit_record(decl))
                lines.append("")
            elif isinstance(decl, AbbrevDecl):
                lines.extend(self.emit_abbrev(decl))
                lines.append("")
            else:
                raise ExportError(f"internal: unexpected decl node {type(decl)}")

        lines.append(f"end RatnesModel.Cpu.{self.mod.name}")
        lines.append("")
        return "\n".join(lines)

    def emit_binders(self, binders: Sequence[BinderGroup]) -> str:
        parts: List[str] = []
        for bg in binders:
            names = " ".join(escape_ident(n) for n in bg.names)
            ty_s = self.emit_expr(bg.ty)
            if bg.implicit:
                parts.append(f"{{{names} : {ty_s}}}")
            else:
                parts.append(f"({names} : {ty_s})")
        return " ".join(parts)

    def emit_data(self, d: DataDecl) -> List[str]:
        nm = escape_ident(d.name)
        params_s = (" " + self.emit_binders(d.params)) if d.params else ""
        out = [f"inductive {nm}{params_s} : Type where"]
        ctor_names: List[str] = []
        for c in d.ctors:
            ty_s = self.emit_expr(c.ty)
            for cn in c.names:
                ecn = escape_ident(cn)
                out.append(f"  | {ecn} : {ty_s}")
                ctor_names.append(ecn)
        out.append(f"export {nm} ({' '.join(ctor_names)})")
        return out

    def emit_record(self, r: RecordDecl) -> List[str]:
        nm = escape_ident(r.name)
        params_s = (" " + self.emit_binders(r.params)) if r.params else ""
        out = [f"structure {nm}{params_s} : Type where"]
        for f in r.fields:
            out.append(f"  {escape_ident(f.name)} : {self.emit_expr(f.ty)}")
        return out

    def peel_leading_implicits(self, ty: Expr) -> Tuple[List[BinderGroup], Expr]:
        implicits: List[BinderGroup] = []
        cur = ty
        while isinstance(cur, EPi):
            lead: List[BinderGroup] = []
            rest: List[BinderGroup] = []
            splitting = True
            for bg in cur.binders:
                if splitting and bg.implicit:
                    lead.append(bg)
                else:
                    splitting = False
                    rest.append(bg)
            if not lead:
                break
            implicits.extend(lead)
            if rest:
                cur = EPi(binders=rest, cod=cur.cod)
                break
            cur = cur.cod
        return implicits, cur

    def emit_abbrev(self, a: AbbrevDecl) -> List[str]:
        nm = escape_ident(a.name)
        implicits, rest_ty = self.peel_leading_implicits(a.ty)
        impl_names: List[str] = [n for bg in implicits for n in bg.names]

        # Validate any named implicit patterns `{S = S}` in clauses against lifted implicits
        for cl in a.clauses:
            for pname, bname in cl.implicit_pats:
                if pname not in impl_names:
                    raise ExportError(
                        f"{self.mod.path}:{cl.line}: implicit pattern `{{{pname} = {bname}}}` "
                        f"does not match any leading implicit parameter of `{a.name}`"
                    )
                if pname != bname:
                    raise ExportError(
                        f"{self.mod.path}:{cl.line}: renaming implicit pattern "
                        f"`{{{pname} = {bname}}}` is not supported"
                    )

        impl_s = (" " + self.emit_binders(implicits)) if implicits else ""
        ty_s = self.emit_expr(rest_ty)

        # 0-argument definitions (constants, type synonyms like `Mem`, eta aliases)
        if len(a.clauses) == 1 and not a.clauses[0].pats:
            kw = "abbrev" if isinstance(rest_ty, EType0) else "def"
            body_s = self.emit_expr(a.clauses[0].body)
            return [f"{kw} {nm}{impl_s} : {ty_s} :=\n  {body_s}"]

        out = [f"def {nm}{impl_s} : {ty_s}"]
        for cl in a.clauses:
            pats_s = ", ".join(self.emit_pat(p) for p in cl.pats)
            body_s = self.emit_expr(cl.body)
            out.append(f"  | {pats_s} =>\n    {body_s}")
        return out

    def emit_pat(self, p: Pat, nested: bool = False) -> str:
        if isinstance(p, PVar):
            if p.name == "_":
                return "_"
            if p.name in self.ext_map:
                return self.ext_map[p.name]
            return escape_ident(p.name)
        if isinstance(p, PCon):
            head = self.ext_map.get(p.head, escape_ident(p.head))
            args = " ".join(self.emit_pat(a, nested=True) for a in p.args)
            res = f"{head} {args}"
            return f"({res})" if nested else res
        if isinstance(p, PCons):
            res = f"{self.emit_pat(p.head, nested=True)} :: {self.emit_pat(p.tail, nested=False)}"
            return f"({res})" if nested else res
        raise ExportError(f"internal: unexpected pattern node {type(p)}")

    def flatten_app(self, e: Expr) -> Tuple[Expr, List[Expr]]:
        args: List[Expr] = []
        cur = e
        while isinstance(cur, EApp):
            args.append(cur.arg)
            cur = cur.fn
        args.reverse()
        return cur, args

    def emit_expr(self, e: Expr) -> str:
        if isinstance(e, EVar):
            if e.name in self.proof_only_names and e.name not in self.ext_map:
                raise ExportError(
                    f"{self.mod.path}: exported definition references proof-only/skipped name `{e.name}`"
                )
            if e.name in self.ext_map:
                return self.ext_map[e.name]
            return escape_ident(e.name)

        if isinstance(e, ENum):
            return str(e.value)

        if isinstance(e, EType0):
            return "Type"

        if isinstance(e, EProj):
            base = self.emit_atom_expr(e.base)
            if e.field == "0":
                return f"{base}.1"
            if e.field == "1":
                return f"{base}.2"
            return f"{base}.{escape_ident(e.field)}"

        if isinstance(e, ETuple):
            return f"({self.emit_expr(e.fst)}, {self.emit_expr(e.snd)})"

        if isinstance(e, ERecord):
            fields_s = ", ".join(
                f"{escape_ident(k)} := {self.emit_expr(v)}" for k, v in e.fields
            )
            if e.base is None:
                return f"{{ {fields_s} }}"
            return f"{{ {self.emit_expr(e.base)} with {fields_s} }}"

        if isinstance(e, ELet):
            nm = escape_ident(e.name)
            if e.ty is not None:
                return f"(let {nm} : {self.emit_expr(e.ty)} := {self.emit_expr(e.val)}; {self.emit_expr(e.body)})"
            return f"(let {nm} := {self.emit_expr(e.val)}; {self.emit_expr(e.body)})"

        if isinstance(e, ELam):
            ps: List[str] = []
            for nm, ty in e.params:
                enm = escape_ident(nm)
                if ty is None:
                    ps.append(enm)
                else:
                    ps.append(f"({enm} : {self.emit_expr(ty)})")
            return f"(fun {' '.join(ps)} => {self.emit_expr(e.body)})"

        if isinstance(e, EArrow):
            dom = self.emit_expr(e.dom)
            if isinstance(e.dom, (EArrow, EPi)):
                dom = f"({dom})"
            return f"{dom} → {self.emit_expr(e.cod)}"

        if isinstance(e, EPi):
            binders_s = " → ".join(self.emit_binders([bg]) for bg in e.binders)
            return f"{binders_s} → {self.emit_expr(e.cod)}"

        if isinstance(e, EElim):
            arms_s = " ".join(
                f"| {self.emit_pat(p)} => {self.emit_expr(b)}" for p, b in e.arms
            )
            return f"(match {self.emit_expr(e.scrut)} with {arms_s})"

        if isinstance(e, EApp):
            head, args = self.flatten_app(e)
            # Translate fully applied `cond c t e` to short-circuiting `match`
            if isinstance(head, EVar) and head.name == "cond" and len(args) >= 3:
                c, t, f = args[0], args[1], args[2]
                res = f"(match {self.emit_expr(c)} with | true => {self.emit_expr(t)} | false => {self.emit_expr(f)})"
                for extra in args[3:]:
                    res = f"({res} {self.emit_atom_expr(extra)})"
                return res
            head_s = self.emit_atom_expr(head)
            args_s = " ".join(self.emit_atom_expr(a) for a in args)
            return f"{head_s} {args_s}"

        if isinstance(e, EBinOp):
            return self.emit_binop(e)

        raise ExportError(f"internal: unexpected expr node {type(e)}")

    def emit_atom_expr(self, e: Expr) -> str:
        s = self.emit_expr(e)
        if isinstance(e, (EVar, ENum, EType0, EProj, ETuple, ERecord, ELet, ELam, EElim)):
            return s
        return f"({s})"

    def emit_binop(self, e: EBinOp) -> str:
        op = e.op
        l = self.emit_atom_expr(e.left)
        r = self.emit_atom_expr(e.right)
        if op in ("+", "-", "*", "/", "%", "^", "&&", "||", "++"):
            return f"({l} {op} {r})"
        if op == "∷":
            return f"({l} :: {r})"
        if op == "×":
            return f"({l} × {r})"
        if op == "⊎":
            return f"({l} ⊕ {r})"
        if op == "≡":
            return f"(AnTTEq {l} {r})"
        if op == "<":
            return f"(AnTTLt {l} {r})"
        if op == "≤":
            return f"(AnTTLe {l} {r})"
        if op == "+ℤ":
            return f"(intAdd {l} {r})"
        if op == "-ℤ":
            return f"(intSub {l} {r})"
        if op == "*ℤ":
            return f"(intMul {l} {r})"
        if op == "/ℤ":
            return f"(intDiv {l} {r})"
        if op == "%ℤ":
            return f"(intRem {l} {r})"
        raise ExportError(f"unsupported binary operator `{op}`")


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------

def collect_exported_names(mod: ParsedModule) -> Set[str]:
    names: Set[str] = set()
    for d in mod.decls:
        if isinstance(d, DataDecl):
            names.add(d.name)
            for c in d.ctors:
                names.update(c.names)
        elif isinstance(d, RecordDecl):
            names.add(d.name)
        elif isinstance(d, AbbrevDecl):
            names.add(d.name)
    return names


def parse_module_file(spec_dir: pathlib.Path, mod_name: str) -> ParsedModule:
    if mod_name in SKIPPED_MODULE_NAMES or mod_name.endswith(SKIPPED_MODULE_SUFFIXES):
        raise ExportError(f"refusing to export skipped proof/facts module `{mod_name}`")
    path = spec_dir / f"{mod_name}.antt"
    if not path.is_file():
        raise ExportError(f"missing spec file `{path}`")
    raw = path.read_bytes()
    src = raw.decode("utf-8")
    tokens = tokenize(src, str(path))
    parser = Parser(tokens, str(path))
    return parser.parse_file(mod_name, path, git_blob_hash(raw))


def load_closure(spec_dir: pathlib.Path, roots: Sequence[str]) -> List[ParsedModule]:
    """Parse roots and all transitively imported `Rattle.cpu.specs.*` modules in topological order."""
    parsed: Dict[str, ParsedModule] = {}
    order: List[str] = []
    visiting: Set[str] = set()
    prefix = "Rattle.cpu.specs."

    def visit(name: str) -> None:
        if name in parsed:
            return
        if name in visiting:
            raise ExportError(f"cyclic import involving `{name}`")
        visiting.add(name)
        mod = parse_module_file(spec_dir, name)
        for imp in mod.imports:
            if imp.module.startswith(prefix):
                dep = imp.module[len(prefix) :]
                visit(dep)
        visiting.remove(name)
        parsed[name] = mod
        order.append(name)

    for root in roots:
        visit(root)
    return [parsed[m] for m in order]


def export_cpu(
    repo_root: pathlib.Path,
    out_dir: pathlib.Path,
    root_modules: Sequence[str],
    check: bool = False,
) -> Dict[str, str]:
    spec_dir = repo_root / "crates" / "cpu" / "specs"
    modules = load_closure(spec_dir, root_modules)

    exported_by_sibling: Dict[str, Set[str]] = {}
    outputs: Dict[str, str] = {}
    for mod in modules:
        emitter = Emitter(mod, exported_by_sibling)
        outputs[f"{mod.name}.lean"] = emitter.emit_module()
        exported_by_sibling[mod.name] = collect_exported_names(mod)

    # Also generate umbrella `Cpu.lean` beside `Cpu/`? Keep all generated files under out_dir.
    if check:
        drifts: List[str] = []
        existing = {p.name for p in out_dir.glob("*.lean")} if out_dir.is_dir() else set()
        expected = set(outputs.keys())
        for extra in sorted(existing - expected):
            drifts.append(f"unexpected extra generated file: {out_dir / extra}")
        for fname, content in sorted(outputs.items()):
            target = out_dir / fname
            if not target.is_file():
                drifts.append(f"missing generated file: {target}")
            elif target.read_text(encoding="utf-8") != content:
                drifts.append(f"out-of-date generated file: {target}")
        if drifts:
            raise ExportError("generated Lean files drifted:\n  " + "\n  ".join(drifts))
    else:
        out_dir.mkdir(parents=True, exist_ok=True)
        # Remove stale generated `.lean` files not in expected set
        for stale in out_dir.glob("*.lean"):
            if stale.name not in outputs:
                stale.unlink()
        for fname, content in sorted(outputs.items()):
            (out_dir / fname).write_text(content, encoding="utf-8")

    return outputs


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--root",
        type=pathlib.Path,
        default=pathlib.Path(__file__).resolve().parents[2],
        help="Repository root directory",
    )
    ap.add_argument(
        "--out",
        type=pathlib.Path,
        default=None,
        help="Output directory (default: <root>/lean/RatnesModel/Cpu)",
    )
    ap.add_argument(
        "--modules",
        nargs="+",
        default=DEFAULT_ROOT_MODULES,
        help="Root CPU spec module names to export",
    )
    ap.add_argument(
        "--check",
        action="store_true",
        help="Verify generated files on disk match fresh export without writing",
    )
    args = ap.parse_args(argv)
    out_dir = args.out if args.out is not None else args.root / "lean" / "RatnesModel" / "Cpu"

    try:
        outputs = export_cpu(args.root, out_dir, args.modules, check=args.check)
    except ExportError as exc:
        print(f"export.py error: {exc}", file=sys.stderr)
        return 1

    action = "verified" if args.check else "exported"
    print(f"export.py: {action} {len(outputs)} modules into {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
