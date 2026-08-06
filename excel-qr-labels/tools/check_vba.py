#!/usr/bin/env python3
"""Static checks for the VBA modules in src/vba/.

Excel is not available in every environment where this repository is edited (CI,
Linux workstations), and the VBA project cannot be compiled without it. These
checks catch the classes of error that would otherwise only surface as a compile
failure in the VBE, so a broken module does not reach a lab machine:

  * unbalanced block constructs (Sub/Function, If, For, Do, Select, With)
  * calls to procedures that do not exist anywhere in the project
  * missing ``Option Explicit``
  * variables used without a Dim/Const/parameter declaration in scope
  * duplicate procedure names across modules (VBA resolves these silently)
  * suspiciously long lines, which usually mean a missing continuation

These checks are necessary but NOT sufficient. They do not prove the encoder is
correct -- that is what modSelfTest.RunAllSelfTests does, inside Excel, against
the frozen vectors. See docs/VALIDATION.md.

Usage:
    python tools/check_vba.py            # check all modules
    python tools/check_vba.py --quiet    # only report problems
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

VBA_DIR = Path(__file__).resolve().parent.parent / "src" / "vba"

MAX_LINE_LENGTH = 100

# Block openers mapped to their closers. VBA is not indentation sensitive, so
# balance is the only structural signal available.
BLOCK_OPENERS = {
    "sub": "end sub",
    "function": "end function",
    "property": "end property",
    "type": "end type",
    "enum": "end enum",
    "with": "end with",
    "select": "end select",
}

# VBA built-ins and Excel/Office members that are legitimately undeclared.
KNOWN_IDENTIFIERS = {
    # Statements / keywords that can appear where an identifier is expected.
    "true", "false", "nothing", "empty", "null", "me", "vbnullstring",
    "vbcrlf", "vbcr", "vblf", "vbtab", "vbnewline", "vbobjecterror",
    "vbbinarycompare", "vbtextcompare", "vbyes", "vbno", "vbyesno",
    "vbquestion", "vbexclamation", "vbcritical", "vbinformation", "vbokonly",
    "vbok", "vbcancel", "vbokcancel", "vbdefaultbutton2", "vbdirectory",
    "vbmodal", "vblongdate", "vbusesystem",
    # Functions and objects from VBA/Excel that the modules call.
    "abs", "asc", "ascw", "chr", "chrw", "cbyte", "cdbl", "cint", "clng",
    "cstr", "cvar", "cbool", "cdate", "date", "dateadd", "datediff", "day",
    "dir", "environ", "err", "error", "eof", "fix", "format", "freefile",
    "hour", "iif", "instr", "instrrev", "int", "isarray", "isdate", "isempty",
    "iserror", "ismissing", "isnull", "isnumeric", "isobject", "join", "lbound",
    "lcase", "left", "len", "loc", "lof", "ltrim", "mid", "minute", "month",
    "msgbox", "now", "replace", "right", "rnd", "round", "rtrim", "second",
    "space", "split", "sqr", "str", "strcomp", "strreverse", "string", "time",
    "timer", "trim", "typename", "ubound", "ucase", "val", "vartype", "weekday",
    "year", "inputbox", "createobject", "getobject", "shell", "sgn",
    "application", "activesheet", "activeworkbook", "thisworkbook", "workbooks",
    "worksheets", "sheets", "range", "cells", "selection", "activecell",
    "excel", "workbook", "worksheet", "shape", "shaperange", "chartobject",
    "xlup", "xldown", "xltoleft", "xltoright", "xlnone", "xlcontinuous",
    "xlthin", "xlmedium", "xlcenter", "xlleft", "xlright", "xltop", "xlbottom",
    "xlportrait", "xllandscape", "xlpaperletter", "xlvalues", "xlwhole",
    "xlbyrows", "xlnext", "xlprinter", "xlsheetveryhidden", "xlsheethidden",
    "xlsheetvisible", "xlmaximized", "xlcalculationautomatic",
    "xlcalculationmanual", "xledgeleft", "xledgetop", "xledgeright",
    "xledgebottom", "xlinsidevertical", "xlinsidehorizontal", "xlsolid",
    "xlpasteall", "xlpastevalues", "xlpastevaluesandnumberformats",
    "msofalse", "msotrue", "msoshaperectangle", "msoeditingauto",
    "msolinesolid", "msoscalefromtopleft", "msopicturecompressiondocdefault",
    "msoalignleft", "msoalignhcenter", "msoanchortop", "msoautosizenone",
    "msothemecolortext1", "msoshapetypemixed", "msogroup", "msopicture",
    "msoautoshape", "msotextbox", "msotextorientationhorizontal",
    "msoaligncenter", "msoalignright", "msoanchormiddle", "msoanchorbottom",
    "xlfreefloating", "xlmove", "xlmoveandsize", "array", "hex", "oct",
    "atn", "cos", "sin", "tan", "exp", "log", "asc b", "choose", "switch",
    "strconv", "vbfromunicode", "vbunicode", "vbupppercase", "vbuppercase",
    "vblowercase", "vbproper", "filelen", "filedatetime", "curdir",
    "vbmsgboxresult", "vbmsgboxstyle", "vbvariant", "vbnull", "vbempty",
    "vbstring", "vblong", "vbinteger", "vbdouble", "vbboolean",
    "inchestopoints", "centimeterstopoints", "points",
}

# Method/property names reached through a dot are not project procedures.
DOTTED = re.compile(r"\.\s*[A-Za-z_]")


def strip_comment(line: str) -> str:
    """Remove a trailing VBA comment, respecting string literals."""
    out = []
    in_string = False
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == '"':
            # A doubled quote inside a string is an escaped quote.
            if in_string and i + 1 < len(line) and line[i + 1] == '"':
                out.append('""')
                i += 2
                continue
            in_string = not in_string
            out.append(ch)
        elif ch == "'" and not in_string:
            break
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def strip_strings(text: str) -> str:
    """Replace string literals with spaces so they do not yield identifiers."""
    return re.sub(r'"(?:[^"]|"")*"', " ", text)


def strip_literals(text: str) -> str:
    """Remove string, hex and octal literals.

    VBA hex literals look like &H1F25& -- without removing them, the 'H1F25'
    part parses as an identifier and produces a flood of false positives.
    """
    text = strip_strings(text)
    text = re.sub(r"&[Hh][0-9A-Fa-f]+&?", " ", text)
    text = re.sub(r"&[Oo][0-7]+&?", " ", text)
    return text


def logical_lines(source: str) -> list[tuple[int, str]]:
    """Join VBA line continuations into single logical lines."""
    result: list[tuple[int, str]] = []
    buffer = ""
    start_lineno = 0
    for lineno, raw in enumerate(source.splitlines(), start=1):
        code = strip_comment(raw).rstrip()
        if not buffer:
            start_lineno = lineno
        if code.endswith(" _"):
            buffer += code[:-2] + " "
            continue
        buffer += code
        result.append((start_lineno, buffer))
        buffer = ""
    if buffer:
        result.append((start_lineno, buffer))
    return result


class ModuleInfo:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.name = path.stem
        self.source = path.read_text(encoding="latin-1")
        self.lines = logical_lines(self.source)
        self.procedures: dict[str, int] = {}      # name -> line
        self.module_level: set[str] = set()
        # Module-level names declared Public, visible from other modules.
        self.public_level: set[str] = set()
        self.problems: list[str] = []

    def report(self, lineno: int, message: str) -> None:
        self.problems.append(f"{self.path.name}:{lineno}: {message}")


PROC_START = re.compile(
    r"^\s*(?:Public\s+|Private\s+|Friend\s+)?(?:Static\s+)?"
    r"(Sub|Function|Property\s+(?:Get|Let|Set))\s+([A-Za-z_]\w*)",
    re.IGNORECASE,
)
DECL = re.compile(
    r"^\s*(?:Public\s+|Private\s+|Global\s+)?(Dim|Const|Static|ReDim)\s+(.*)$",
    re.IGNORECASE,
)
# Module-level 'Private x As Long' / 'Public y() As Byte' -- VBA allows these
# without a Dim keyword, so they need their own pattern.
BARE_MODULE_DECL = re.compile(
    r"^\s*(?:Public|Private|Global)\s+(?!Sub\b|Function\b|Property\b|Type\b"
    r"|Enum\b|Const\b|Declare\b|Static\b|WithEvents\b)"
    r"([A-Za-z_]\w*)",
    re.IGNORECASE,
)
BARE_MODULE_WITHEVENTS = re.compile(
    r"^\s*(?:Public|Private)\s+WithEvents\s+([A-Za-z_]\w*)", re.IGNORECASE)

TYPE_START = re.compile(r"^\s*(?:Public\s+|Private\s+)?Type\s+([A-Za-z_]\w*)",
                        re.IGNORECASE)
ENUM_START = re.compile(r"^\s*(?:Public\s+|Private\s+)?Enum\s+([A-Za-z_]\w*)",
                        re.IGNORECASE)


def declared_names(decl_body: str) -> set[str]:
    """Extract variable names from a Dim/Const/ReDim clause."""
    names: set[str] = set()
    body = strip_literals(decl_body)
    # Split on commas that are not inside parentheses.
    depth = 0
    current = ""
    parts = []
    for ch in body:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += ch
    parts.append(current)
    for part in parts:
        m = re.match(r"\s*([A-Za-z_]\w*)", part)
        if m:
            names.add(m.group(1).lower())
    return names


def collect(module: ModuleInfo) -> None:
    """First pass: record procedure and module-level names, and Type members."""
    in_proc = False
    in_type = False
    for lineno, line in module.lines:
        stripped = line.strip()
        if not stripped:
            continue

        if TYPE_START.match(stripped) or ENUM_START.match(stripped):
            in_type = True
            m = TYPE_START.match(stripped) or ENUM_START.match(stripped)
            module.module_level.add(m.group(1).lower())
            if re.match(r"^\s*Public\b", stripped, re.IGNORECASE):
                module.public_level.add(m.group(1).lower())
            continue
        if in_type:
            if re.match(r"^\s*End\s+(Type|Enum)\b", stripped, re.IGNORECASE):
                in_type = False
            else:
                m = re.match(r"\s*([A-Za-z_]\w*)", stripped)
                if m:
                    module.module_level.add(m.group(1).lower())
            continue

        m = PROC_START.match(stripped)
        if m and not re.match(r"^\s*End\b", stripped, re.IGNORECASE):
            name = m.group(2)
            if name.lower() in module.procedures:
                module.report(lineno, f"duplicate procedure name '{name}'")
            module.procedures[name.lower()] = lineno
            in_proc = True
            continue

        if re.match(r"^\s*End\s+(Sub|Function|Property)\b", stripped, re.IGNORECASE):
            in_proc = False
            continue

        if in_proc:
            # Statement labels (On Error GoTo Handler / GoTo NextRow targets).
            if re.match(r"^[A-Za-z_]\w*:\s*$", stripped):
                module.module_level.add(stripped.rstrip(":").strip().lower())

        if not in_proc:
            is_public = bool(re.match(r"^\s*(?:Public|Global)\b", stripped,
                                      re.IGNORECASE))
            found: set[str] = set()
            d = DECL.match(stripped)
            if d:
                found = declared_names(d.group(2))
            else:
                bare = BARE_MODULE_DECL.match(stripped)
                if bare:
                    found = declared_names(stripped.split(None, 1)[1])
                we = BARE_MODULE_WITHEVENTS.match(stripped)
                if we:
                    found = {we.group(1).lower()}
            module.module_level |= found
            if is_public:
                module.public_level |= found
            # Declare statements for API calls.
            dm = re.match(r"^\s*(?:Public\s+|Private\s+)?Declare\s+"
                          r"(?:PtrSafe\s+)?(?:Sub|Function)\s+([A-Za-z_]\w*)",
                          stripped, re.IGNORECASE)
            if dm:
                module.procedures[dm.group(1).lower()] = lineno


def check_blocks(module: ModuleInfo) -> None:
    """Verify block constructs are balanced."""
    stack: list[tuple[str, int]] = []
    for lineno, line in module.lines:
        s = strip_literals(line).strip()
        if not s:
            continue
        low = s.lower()

        # Single-line If ... Then <statement> does not open a block.
        m = re.match(r"^if\b.*\bthen\b(.*)$", low)
        if m:
            if not m.group(1).strip():
                stack.append(("if", lineno))
            continue
        if re.match(r"^else\s*if\b.*\bthen\b\s*$", low) or low.startswith("elseif"):
            continue
        if low == "else" or low.startswith("case "):
            continue
        if low == "end if":
            if not stack or stack[-1][0] != "if":
                module.report(lineno, "'End If' without a matching 'If'")
            else:
                stack.pop()
            continue

        if re.match(r"^for\b", low):
            stack.append(("for", lineno))
            continue
        if re.match(r"^next\b", low):
            if not stack or stack[-1][0] != "for":
                module.report(lineno, "'Next' without a matching 'For'")
            else:
                stack.pop()
            continue

        if re.match(r"^do\b", low):
            # Do ... Loop While / Do While ... Loop both open a block.
            stack.append(("do", lineno))
            continue
        if re.match(r"^loop\b", low):
            if not stack or stack[-1][0] != "do":
                module.report(lineno, "'Loop' without a matching 'Do'")
            else:
                stack.pop()
            continue
        if re.match(r"^while\b", low):
            stack.append(("while", lineno))
            continue
        if low == "wend":
            if not stack or stack[-1][0] != "while":
                module.report(lineno, "'Wend' without a matching 'While'")
            else:
                stack.pop()
            continue

        for keyword, closer in BLOCK_OPENERS.items():
            if low == closer or low.startswith(closer + " "):
                if not stack or stack[-1][0] != keyword:
                    got = stack[-1][0] if stack else "nothing"
                    module.report(lineno,
                                  f"'{closer}' closes '{keyword}' but "
                                  f"'{got}' is open")
                else:
                    stack.pop()
                break
        else:
            if PROC_START.match(s):
                kind = "function" if re.search(r"\bfunction\b", low) else (
                    "property" if re.search(r"\bproperty\b", low) else "sub")
                stack.append((kind, lineno))
            elif re.match(r"^(?:public\s+|private\s+)?type\b", low):
                stack.append(("type", lineno))
            elif re.match(r"^(?:public\s+|private\s+)?enum\b", low):
                stack.append(("enum", lineno))
            elif re.match(r"^with\b", low):
                stack.append(("with", lineno))
            elif re.match(r"^select\s+case\b", low):
                stack.append(("select", lineno))

    for kind, lineno in stack:
        module.report(lineno, f"unclosed '{kind}' block")


def check_option_explicit(module: ModuleInfo) -> None:
    if not re.search(r"^\s*Option\s+Explicit\s*$", module.source,
                     re.IGNORECASE | re.MULTILINE):
        module.report(1, "missing 'Option Explicit'")


def check_line_length(module: ModuleInfo) -> None:
    # Generated modules may carry long data literals by design; VBA's own limit
    # is 1023 characters per physical line, which is what matters there.
    limit = 1000 if "GENERATED FILE" in module.source else MAX_LINE_LENGTH
    for lineno, raw in enumerate(module.source.splitlines(), start=1):
        if len(raw.rstrip()) > limit:
            module.report(lineno,
                          f"line is {len(raw.rstrip())} characters "
                          f"(over {limit}); missing a continuation?")


def check_variables_and_calls(module: ModuleInfo, all_procs: dict[str, str],
                              project_public: set[str]) -> None:
    """Flag identifiers that are neither declared, built-in, nor a project proc."""
    in_proc = False
    in_type = False
    scope: set[str] = set()
    proc_name = ""
    proc_line = 0

    for lineno, line in module.lines:
        s = line.strip()
        if not s:
            continue

        if re.match(r"^\s*(?:Public\s+|Private\s+)?(Type|Enum)\b", s, re.IGNORECASE):
            in_type = True
            continue
        if in_type:
            if re.match(r"^\s*End\s+(Type|Enum)\b", s, re.IGNORECASE):
                in_type = False
            continue

        m = PROC_START.match(s)
        if m:
            in_proc = True
            proc_name = m.group(2)
            proc_line = lineno
            scope = set()
            # Parameters. Drop the return-type suffix first so the closing
            # paren of "As Byte()" is not mistaken for the end of the list.
            sig = re.sub(r"\)\s*As\s+[A-Za-z_]\w*\s*(\(\s*\))?\s*$", ")", s)
            params = sig[sig.find("(") + 1:sig.rfind(")")] if "(" in sig else ""
            for part in re.split(r",", strip_literals(params)):
                # Strip passing-convention keywords before reading the name.
                part = re.sub(r"^\s*(?:Optional\s+)?(?:ByVal|ByRef|ParamArray)?\s*",
                              "", part, flags=re.IGNORECASE)
                pm = re.match(r"\s*([A-Za-z_]\w*)", part)
                if pm:
                    scope.add(pm.group(1).lower())
            # A Function may assign to its own name to set the return value.
            scope.add(proc_name.lower())
            continue

        if re.match(r"^\s*End\s+(Sub|Function|Property)\b", s, re.IGNORECASE):
            in_proc = False
            continue

        if not in_proc:
            continue

        d = DECL.match(s)
        if d:
            scope |= declared_names(d.group(2))
            if d.group(1).lower() == "redim":
                pass  # ReDim of an already-Dim'd array is normal.
            continue

        # Labels for On Error GoTo.
        if re.match(r"^[A-Za-z_]\w*:\s*$", s):
            scope.add(s.rstrip(":").strip().lower())
            continue

        code = strip_literals(s)
        # Remove anything after a dot so member names are not treated as vars.
        code = re.sub(r"\.\s*[A-Za-z_]\w*", "", code)
        # Remove named-argument syntax (name:=value).
        code = re.sub(r"[A-Za-z_]\w*\s*:=", "", code)
        # Remove type suffixes on declarations we already handled.
        code = re.sub(r"\bAs\s+[A-Za-z_]\w*", "", code, flags=re.IGNORECASE)

        for ident in re.findall(r"\b([A-Za-z_]\w*)\$?\b", code):
            low = ident.lower()
            if low in VBA_KEYWORDS or low in KNOWN_IDENTIFIERS:
                continue
            if low in scope or low in module.module_level:
                continue
            if low in project_public:
                continue
            if low in all_procs:
                continue
            if low in module.procedures:
                continue
            module.report(lineno,
                          f"'{ident}' is not declared, not a project procedure, "
                          f"and not a known built-in (in {proc_name} at line "
                          f"{proc_line})")


VBA_KEYWORDS = {
    "and", "as", "byref", "byval", "call", "case", "const", "dim", "do",
    "each", "else", "elseif", "end", "enum", "eqv", "erase", "exit", "for",
    "friend", "function", "get", "global", "gosub", "goto", "if", "imp", "in",
    "is", "let", "like", "long", "loop", "me", "mod", "new", "next", "not",
    "on", "option", "optional", "or", "paramarray", "preserve", "private",
    "property", "public", "raiseevent", "redim", "rem", "resume", "return",
    "select", "set", "static", "step", "stop", "sub", "then", "to", "type",
    "until", "wend", "while", "with", "withevents", "xor", "explicit", "base",
    "compare", "binary", "text", "declare", "lib", "alias", "ptrsafe",
    "attribute", "vb_name", "error", "close", "open", "print", "write",
    "input", "output", "append", "random", "binary", "lock", "unlock", "seek",
    "line", "spc", "tab", "shared", "read", "byte", "boolean", "integer",
    "single", "double", "currency", "decimal", "string", "variant", "object",
    "date", "any", "lenb", "false", "true", "nothing", "empty", "null",
    "access", "kill", "name", "mkdir", "rmdir", "fileattr", "getattr",
    "setattr", "width", "reset", "freefile", "put", "sendkeys", "beep",
    "randomize", "load", "unload",
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quiet", action="store_true",
                        help="only print problems")
    args = parser.parse_args()

    paths = sorted(VBA_DIR.glob("*.bas")) + sorted(VBA_DIR.glob("*.cls"))
    if not paths:
        print(f"no VBA modules found in {VBA_DIR}", file=sys.stderr)
        return 1

    modules = [ModuleInfo(p) for p in paths]

    all_procs: dict[str, str] = {}
    for module in modules:
        collect(module)
    for module in modules:
        for name in module.procedures:
            if name in all_procs and all_procs[name] != module.name:
                module.report(module.procedures[name],
                              f"procedure '{name}' also defined in "
                              f"{all_procs[name]}; VBA resolves this silently")
            all_procs[name] = module.name

    project_public: set[str] = set()
    for module in modules:
        project_public |= module.public_level

    for module in modules:
        check_option_explicit(module)
        check_line_length(module)
        check_blocks(module)
        check_variables_and_calls(module, all_procs, project_public)

    total = 0
    for module in modules:
        if module.problems:
            total += len(module.problems)
            print(f"\n{module.name}: {len(module.problems)} problem(s)")
            for problem in module.problems:
                print(f"  {problem}")
        elif not args.quiet:
            print(f"{module.name}: OK "
                  f"({len(module.procedures)} procedures, "
                  f"{len(module.lines)} logical lines)")

    if total:
        print(f"\n{total} problem(s) found")
        return 1
    if not args.quiet:
        print(f"\nall {len(modules)} module(s) passed static checks")
        print("NOTE: static checks cannot prove the encoder is correct. Run")
        print("      modSelfTest.RunAllSelfTests inside Excel before production use.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
