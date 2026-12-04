"""
Static verifier for LAB-CODE-001 across Python, C, RTL, MATLAB, and Wolfram sources.

Module Metadata
---------------
Layer          : tests
Domain / Units : scalar counts of lines, bytes, and syntax-tree nodes
Timing         : offline, one pass over the repository
Depends On     : standard library only
"""

import ast
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Sequence

# [UNIT: chars] [REF: LAB-CODE-001, Section 9.1]
MAX_LINE_LENGTH_CHARS: Final[int] = 120

# [UNIT: lines] [REF: LAB-CODE-001, Section 7.1]
MAX_FUNCTION_EXEC_LINES_ND: Final[int] = 60

# [UNIT: ND] [REF: LAB-CODE-001, Section 7.1]
MAX_CYCLOMATIC_COMPLEXITY_ND: Final[int] = 10

# [UNIT: ND] [REF: LAB-CODE-001, Section 7.1]
MAX_NESTING_DEPTH_ND: Final[int] = 3

# [UNIT: ND] [REF: LAB-CODE-001, Section 7.1]
MAX_BOOLEAN_CONDITIONS_ND: Final[int] = 3

# [UNIT: ND] [REF: LAB-CODE-001, Section 7.1]
MAX_PARAMETERS_ND: Final[int] = 7

# [UNIT: ND] [REF: LAB-CODE-001, Section 7.1]
MIN_GUARDS_ND: Final[int] = 2

# [UNIT: lines] [REF: LAB-CODE-001, Section 7.1]
GUARD_LINE_THRESHOLD_ND: Final[int] = 10

# [UNIT: lines] [REF: LAB-CODE-001, Section 9.3]
BLANK_CADENCE_MIN_LINES_ND: Final[int] = 6

# [UNIT: lines] [REF: LAB-CODE-001, Section 3.3]
OVERFLOW_GUARD_LOOKBACK_LINES: Final[int] = 3

# [UNIT: bytes] [REF: LAB-CODE-001, Section 9.1]
ASCII_MIN_PRINTABLE_BYTE: Final[int] = 32

# [UNIT: bytes] [REF: LAB-CODE-001, Section 9.1]
ASCII_MAX_PRINTABLE_BYTE: Final[int] = 126

# [UNIT: bytes] [REF: LAB-CODE-001, Section 9.1, tab, newline, carriage return]
ASCII_WHITESPACE_BYTES: Final[frozenset[int]] = frozenset({9, 10, 13})

# [UNIT: ND] [REF: LAB-CODE-001, Section 2.3]
PERMITTED_INT_LITERALS: Final[frozenset[int]] = frozenset({0, 1, 2, 3, 4})

# [UNIT: ND] [REF: LAB-CODE-001, Section 2.3]
PERMITTED_FLOAT_LITERALS: Final[frozenset[float]] = frozenset({0.0, 0.5, 1.0, 2.0, 3.0, 4.0})

# [UNIT: ND] [REF: LAB-CODE-001, Section 8.1]
LAYER_OF_DIR: Final[dict[str, int]] = {
    "core": 0, "models": 1, "runtime": 2, "bsp": 2, "rtl": 2, "tests": 3, "examples": 3, "experiments": 3,
    "app": 3, "docs": 4, "data": 5, "results": 5, "paper": 5,
}

# [UNIT: ND] [REF: LAB-CODE-001, Section 8.2, folders that hold no code]
NO_CODE_DIRS: Final[frozenset[str]] = frozenset({"data", "results", "paper"})

# [UNIT: ND] [REF: LAB-CODE-001, Section 8.2, files permitted at the repository root]
ROOT_ALLOWED_FILES: Final[frozenset[str]] = frozenset({
    "README.md", "LICENSE", "CITATION.cff", "CHANGELOG.md", "pyproject.toml", "CMakeLists.txt",
})

# [UNIT: ND] [REF: LAB-CODE-001, Section 8.2, MATLAB project file at the root]
ROOT_ALLOWED_SUFFIXES: Final[frozenset[str]] = frozenset({".prj"})

# [UNIT: ND] [REF: LAB-CODE-001, Section 8.3, binary model file -> required text twin suffix]
BINARY_TWIN_SUFFIX: Final[dict[str, str]] = {".mlapp": "_exported.m", ".slx": "_blocks.md"}

# [UNIT: ND] [REF: LAB-CODE-001, Section 8.3, header underline accepted inside comments]
UNDERLINE_RE: Final[str] = r"^-{3,}$"

# [UNIT: lines] [REF: LAB-CODE-001, Section 8.3]
MAX_README_LINES_ND: Final[int] = 15

# [UNIT: ND] [REF: LAB-CODE-001, Section 8.3]
NUMBERED_FOLDER_RE: Final[str] = r"^\d{2}_[a-z0-9]+(?:_[a-z0-9]+){1,5}$"

# [UNIT: ND] [REF: LAB-CODE-001, Section 8.3, files every numbered folder must hold]
REQUIRED_FOLDER_FILES: Final[dict[str, tuple[str, ...]]] = {
    "examples": ("README.md", "example.py", "expected_output.txt"),
    "experiments": ("README.md", "config.yaml", "run.py"),
}

# [UNIT: ND] [REF: LAB-CODE-001, Section 8.3, result files that are not themselves results]
RESULTS_INDEX_FILES: Final[frozenset[str]] = frozenset({"RESULTS.md", "README.md", "manifest.json"})

# [UNIT: ND] [REF: LAB-CODE-001, Section 8.1]
PRODUCTION_LAYER_MAX_ND: Final[int] = 2

# [UNIT: ND] [REF: LAB-CODE-001, Section 13, the verifier holds the banned lists it enforces]
SELF_EXEMPT_PATH: Final[str] = "tests/verify_lab_standard.py"

# [UNIT: ND] [REF: LAB-CODE-001, Section 8.1]
BANNED_DIR_NAMES: Final[frozenset[str]] = frozenset({
    "utils", "helpers", "common", "misc", "scripts", "lib", "src", "old", "backup", "tmp", "experimental",
    "v2", "new", "engine", "apps", "optional", "notebooks",
})

# [UNIT: ND] [REF: LAB-CODE-001, Section 8.1]
BANNED_FILE_STEMS: Final[frozenset[str]] = frozenset({"utils", "helpers", "common", "misc", "tools", "functions"})

# [UNIT: ND] [REF: LAB-CODE-001, Section 8.1]
BANNED_FILE_SUFFIX_RE: Final[str] = r"(_old|_backup|_copy|_new|_final|_fixed|_v\d+|_test\d+)$|^untitled"

# [UNIT: ND] [REF: LAB-CODE-001, Section 0]
SOURCE_SUFFIXES: Final[frozenset[str]] = frozenset({".py", ".c", ".h", ".sv", ".v", ".vhd", ".m", ".wl"})

# [UNIT: ND] [REF: LAB-CODE-001, Section 3, comment leader by file suffix]
COMMENT_LEADER_BY_SUFFIX: Final[dict[str, str]] = {
    ".py": r"#", ".c": r"//|/\*", ".h": r"//|/\*", ".sv": r"//|/\*", ".v": r"//|/\*", ".vhd": r"--",
    ".m": r"%", ".wl": r"\(\*",
}

# [UNIT: ND] [REF: LAB-CODE-001, Section 3.2 item 1]
FORBIDDEN_COMMENT_VERBS: Final[tuple[str, ...]] = (
    "calculate", "compute", "assign", "check", "initialize", "loop", "iterate", "filter", "update", "validate",
    "set", "get", "return", "create", "define", "call", "convert", "increment", "extract", "multiply", "divide",
    "add", "subtract", "store", "fetch", "parse", "plot", "simplify", "latch", "handle", "process", "perform",
    "ensure", "make", "do", "use", "apply", "run", "build", "generate", "load", "save", "read", "write", "send",
    "receive", "print", "log", "wrap", "helper", "utility",
)

# [UNIT: ND] [REF: LAB-CODE-001, Section 3.2 item 2]
FORBIDDEN_COMMENT_OPENERS: Final[tuple[str, ...]] = (
    r"the\s+(?:loop|index|counter|value|result|function|method|code|block|step)\b",
    r"this\s+(?:variable|function|method|register|module|class|block|code|step|section)\b",
    r"here\s+we\b", r"here,", r"now\s+we\b", r"now,", r"next,", r"then,", r"finally,", r"first,", r"second,",
    r"step\s+\d+", r"note:", r"note\s+that\b", r"important:", r"as\s+mentioned\b", r"as\s+you\s+can\s+see\b",
    r"basically\b", r"simply\b", r"just\b",
)

# [UNIT: ND] [REF: LAB-CODE-001, Section 3.2 items 4 and 5]
BANNER_COMMENT_RE: Final[str] = r"^[-=*#]{3,}|^(?:setup|validation|cleanup|main loop|return result|end of|done)\b"

# [UNIT: ND] [REF: LAB-CODE-001, Section 12.2 R12-12]
CONVERSATIONAL_RE: Final[str] = r"\b(?:you|your|we|our)\b|[!?]|:\)"

# [UNIT: ND] [REF: LAB-CODE-001, Section 9.1]
BRITISH_SPELLINGS: Final[tuple[str, ...]] = (
    "colour", "behaviour", "centre", "metre", "metres", "kilometre", "normalise", "normalised", "normalising",
    "initialise", "initialised", "initialising", "vectorise", "vectorised", "optimise", "optimised",
    "optimisation", "analyse", "analysed", "modelled", "modelling", "cancelled", "cancelling", "labelled",
    "labelling", "parameterise", "parameterised", "stabilise", "stabilised", "serialise", "serialised",
    "visualise", "visualised", "synchronise", "synchronised", "minimise", "maximise", "utilise", "utilised",
    "grey", "catalogue", "programme", "defence", "offence",
)

# [UNIT: ND] [REF: LAB-CODE-001, Section 9.2 row 2]
BANNED_EVERYWHERE: Final[tuple[str, ...]] = (
    "ai", "agent", "agentic", "llm", "gpt", "chatgpt", "claude", "gemini", "copilot", "openai", "anthropic",
    "vibe", "prompt", "assistant",
)

# [UNIT: ND] [REF: LAB-CODE-001, Section 9.2 rows 1 and 3]
BANNED_IN_PRODUCTION: Final[tuple[str, ...]] = (
    "array", "arrays", "todo", "fixme", "hack", "xxx", "wip", "tbd", "tba", "placeholder", "dummy", "mock",
    "stub", "temp", "tmp", "foo", "bar", "baz", "test123", "asdf", "lorem",
)

# [UNIT: ND] [REF: LAB-CODE-001, Section 9.2 rows 4 and 5, Section 12.2]
BANNED_PHRASES: Final[tuple[str, ...]] = (
    "robust", "robustly", "seamless", "seamlessly", "efficiently", "elegant", "elegantly", "powerful",
    "sophisticated", "comprehensive", "cutting-edge", "state-of-the-art", "leverage", "leverages", "leveraging",
    "utilize", "utilizes", "utilizing", "streamline", "streamlined", "enhanced", "enhance", "advanced", "smart",
    "intelligent", "easy", "simple", "clean", "nice", "handy", "convenient", "best practice", "best practices",
    "production-ready", "enterprise-grade", "battle-tested", "world-class", "delve", "crucial", "vital",
    "pivotal", "various", "etc.", "should work", "might work", "hopefully", "probably", "i think", "i believe",
    "we think", "let's", "let us", "you can", "you may want", "feel free", "please note", "as requested",
    "as per", "per your", "here is", "here's", "below is", "the following code", "this implementation",
    "this approach", "in this version", "updated version", "new version", "improved version",
    "refactored version", "example usage", "sample usage", "usage example", "for demonstration",
    "for illustration", "in a real", "in production you", "in practice you", "replace this with", "your actual",
    "your own", "adjust as needed", "modify as needed", "customize", "tweak", "boilerplate", "scaffold",
    "skeleton", "not sure", "might break", "hacky", "quick fix", "temporary fix", "temporary hack",
    "temporary workaround", "temporary solution", "for now", "updated to fix",
    "changed from", "added by", "previously this", "refactored", "something went wrong", "invalid input",
    "unexpected error", "an error occurred", "bad value", "oops",
)

# [UNIT: ND] [REF: LAB-CODE-001, Section 9.2, built-in domain exemptions: token -> line pattern that clears it]
TOKEN_EXEMPTIONS: Final[tuple[tuple[str, str], ...]] = (
    ("prompt", r"\b(?:early|late|correlator|replica|tap|code|c/?n0|cn0|carrier|tracking)\b"),
    ("agent", r"user-agent"),
    ("bar", r"\b(?:status|bottom|top|menu|tool|side|progress|error|scroll|color)\s*bars?\b|"
            r"\bbars?\s*(?:chart|plot|graph)\b|errorbar|\bbar\("),
    ("temp", r"\btemp\b\s*(?:dir|folder|path|file)|%temp%|\$temp|tempfile|tempdir|/temp/|\\temp\\"),
    ("tmp", r"/tmp|tmp(?:file|dir|path|name)|\.tmp\b|mkstemp|mkdtemp"),
    ("array", r"np\.(?:as)?array\(|np\.array_(?:equal|like|split|str|repr)|ndarray|bytearray|array\.array|array_like"),
    ("arrays", r"ndarray"),
)

# [UNIT: ND] [REF: LAB-CODE-001, Section 9.2, per-repository exemption file: token, tab, regex, tab, reason]
TOKEN_EXEMPTION_FILE: Final[str] = "docs/TOKEN_EXEMPTIONS.txt"

# [UNIT: ND] [REF: LAB-CODE-001, Section 9.1, string literal forms removed before a comment leader is sought]
STRING_LITERAL_RE: Final[str] = r"\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'"

# [UNIT: ND] [REF: LAB-CODE-001, Section 6.1, complex-domain markers that exempt the clamp rule]
COMPLEX_MARKERS: Final[tuple[str, ...]] = ("cmath.", "1j", "complex")

# [UNIT: ND] [REF: LAB-CODE-001, Section 1.2, docstring key that marks a permitted single-use helper]
SPLIT_HELPER_KEY: Final[str] = "Parent"

# [UNIT: ND] [REF: LAB-CODE-001, Section 5.1]
BANNED_LOOP_CALLS: Final[frozenset[str]] = frozenset({
    "append", "extend", "insert", "pop", "remove", "copy", "list", "dict", "set", "tuple", "concatenate",
    "stack", "vstack", "hstack", "column_stack", "row_stack", "resize", "delete", "zeros", "ones", "empty",
    "full", "eye", "asarray", "linspace", "arange",
})

# [UNIT: ND] [REF: LAB-CODE-001, Section 7.3]
BANNED_CALL_NAMES: Final[frozenset[str]] = frozenset({
    "eval", "exec", "compile", "__import__", "globals", "locals", "print", "exit", "quit",
})

# [UNIT: ND] [REF: LAB-CODE-001, Section 6.1]
CLAMPED_CALL_NAMES: Final[frozenset[str]] = frozenset({"acos", "asin", "arccos", "arcsin"})

# [UNIT: ND] [REF: LAB-CODE-001, Section 6.1]
CLAMP_MARKER: Final[str] = "min(1.0"

# [UNIT: ND] [REF: LAB-CODE-001, Section 9.4]
BANNED_IDENTIFIERS: Final[frozenset[str]] = frozenset({
    "data", "result", "results", "res", "ret", "retval", "output", "out", "value", "val", "item", "obj",
    "thing", "stuff", "info", "temp", "tmp", "flag", "var", "var1",
})

# [UNIT: ND] [REF: LAB-CODE-001, Section 9.4]
BANNED_IDENTIFIER_RE: Final[str] = (
    r"^(?:my_|new_|old_|do_|handle_|run_|main_).+|"
    r".+_(?:v\d+|new|final|copy|backup|fixed|updated|improved|enhanced|better|tmp|helper|util|utils|wrapper|"
    r"manager|handler)$"
)

# [UNIT: ND] [REF: LAB-CODE-001, Section 9.4]
BANNED_CLASS_RE: Final[str] = (
    r"(?:Manager|Handler|Helper|Util|Utils|Service|Factory|Base|Impl|Wrapper|System|Thing)$|^Abstract"
)

# [UNIT: ND] [REF: LAB-CODE-001, Section 4.2, Python summary-line preambles]
DOCSTRING_PREAMBLE_RE: Final[str] = (
    r"^\s*(?:this\s+(?:function|method)|the\s+purpose|helper\s+to|used\s+to|function\s+that|a\s+function\s+to|"
    r"returns\s+the)"
)

# [UNIT: ND] [REF: LAB-CODE-001, Section 4.1]
MODULE_HEADER_FIELDS: Final[tuple[str, ...]] = ("Module Metadata", "Layer", "Domain / Units", "Timing", "Depends On")

# [UNIT: ND] [REF: LAB-CODE-001, Section 4.2]
NUMPYDOC_SECTIONS: Final[tuple[str, ...]] = ("Parameters", "Returns", "Raises", "Notes")

# [UNIT: ND] [REF: LAB-CODE-001, Section 10.1]
FAULT_MESSAGE_RE: Final[str] = r"^\[[A-Za-z0-9_.]+\]: .+This occurred because .+To resolve this, .+"

# [UNIT: ND] [REF: LAB-CODE-001, Section 0]
KERNEL_PREFIXES: Final[tuple[str, ...]] = ("step_", "propagate_", "update_", "execute_", "solve_", "process_")

# [UNIT: ND] [REF: LAB-CODE-001, Section 9.1, assembled so this file does not contain the banned sequence]
DOUBLE_HYPHEN_DASH: Final[str] = " -" + "- "

# [UNIT: ND] [REF: LAB-CODE-001, Section 15]
WAIVER_RE: Final[str] = r"\[WAIVER:\s*(LAB-\d\d)"


@dataclass(frozen=True)
class Violation:
    """
    One rule violation at one location.

    Parameters
    ----------
    rule : str
        Rule identifier such as 'LAB-03'. [Unit: ND] [Domain: Scalar] [Range: N/A]
    path : str
        Repository-relative file path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    line : int
        One-based line number. [Unit: lines] [Domain: Scalar] [Range: 1, 1000000]
    text : str
        What failed and what to change. [Unit: ND] [Domain: Scalar] [Range: N/A]
    """

    rule: str
    path: str
    line: int
    text: str


def comment_body(line: str, suffix: str) -> str:
    """
    Comment text of one source line after its leader, or an empty string when the line holds no comment.

    Parameters
    ----------
    line : str
        One physical source line. [Unit: ND] [Domain: Scalar] [Range: N/A]
    suffix : str
        File suffix selecting the comment leader, such as '.py'. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    str
        Comment text with the leader stripped; empty for code-only lines and directive tags.
        [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If suffix is not a supported source suffix.

    Notes
    -----
    Pre-conditions : line contains no newline.
    Post-conditions: directive tags (text starting with '[') are returned as empty.
    Complexity     : O(len(line)) time, O(1) auxiliary.
    References     : LAB-CODE-001, Section 3.3.
    """
    if suffix not in COMMENT_LEADER_BY_SUFFIX:
        raise ValueError(
            f"[verify_lab_standard.comment_body]: suffix '{suffix}' has no comment leader. "
            "This occurred because an unsupported file type reached the comment scanner. "
            "To resolve this, filter files by SOURCE_SUFFIXES before scanning comments."
        )
    stripped = re.sub(STRING_LITERAL_RE, '""', line)
    match = re.search(r"(?:" + COMMENT_LEADER_BY_SUFFIX[suffix] + r")\s*(.*)$", stripped)
    if match is None:
        return ""
    body = match.group(1).strip().rstrip("*/)").strip()
    if body.startswith("[") or re.match(UNDERLINE_RE, body) or body in NUMPYDOC_SECTIONS:
        return ""
    return body


def audit_bytes_and_lines(path: str, raw: bytes, lines: Sequence[str]) -> list[Violation]:
    """
    Character-set, line-length, double-hyphen, and trailing-whitespace checks for one file.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    raw : bytes
        File contents as read from disk. [Unit: bytes] [Domain: Scalar] [Range: 1, 10485760]
    lines : Sequence[str]
        Decoded lines. [Unit: lines] [Domain: Scalar] [Range: 1, 1000000]

    Returns
    -------
    list[Violation]
        LAB-09 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If lines is empty.

    Notes
    -----
    Pre-conditions : raw decodes to lines.
    Post-conditions: at most one non-ASCII violation is reported per file.
    Complexity     : O(len(raw)) time.
    References     : LAB-CODE-001, Section 9.1.
    """
    if len(lines) == 0:
        raise ValueError(
            f"[verify_lab_standard.audit_bytes_and_lines]: {path} has 0 lines. "
            "This occurred because an empty file was staged. "
            "To resolve this, delete the file or give it the Section 4.1 header."
        )
    found: list[Violation] = []
    for offset, byte in enumerate(raw):
        printable = ASCII_MIN_PRINTABLE_BYTE <= byte <= ASCII_MAX_PRINTABLE_BYTE
        if not printable and byte not in ASCII_WHITESPACE_BYTES:
            found.append(Violation("LAB-09", path, raw[:offset].count(b"\n") + 1, f"non-ASCII byte 0x{byte:02X}"))
            break
    for idx, line in enumerate(lines):
        if len(line) > MAX_LINE_LENGTH_CHARS:
            found.append(Violation("LAB-09", path, idx + 1, f"{len(line)} chars exceeds {MAX_LINE_LENGTH_CHARS}"))
        if DOUBLE_HYPHEN_DASH in line:
            found.append(Violation("LAB-09", path, idx + 1, "double hyphen used as a dash"))
        if line != line.rstrip():
            found.append(Violation("LAB-09", path, idx + 1, "trailing whitespace"))
    return found


def token_exempt(token: str, line: str, exemptions: Sequence[tuple[str, str]]) -> bool:
    """
    Whether a banned-token hit on this line is cleared by a domain exemption.

    Parameters
    ----------
    token : str
        The matched token, lower case. [Unit: ND] [Domain: Scalar] [Range: N/A]
    line : str
        The source line. [Unit: ND] [Domain: Scalar] [Range: N/A]
    exemptions : Sequence[tuple[str, str]]
        (token, line pattern) pairs; built-in pairs plus the repository file. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    bool
        True when some pattern for this token matches the line. [Unit: ND] [Domain: Flag]

    Raises
    ------
    ValueError
        If token is empty.

    Notes
    -----
    Pre-conditions : patterns are valid regular expressions.
    Post-conditions: matching is case-insensitive.
    Complexity     : O(patterns * len(line)).
    References     : LAB-CODE-001, Section 9.2.
    """
    if not token:
        raise ValueError(
            "[verify_lab_standard.token_exempt]: token is empty. "
            "This occurred because a zero-length regex match was dispatched. "
            "To resolve this, pass the matched token text."
        )
    return any(t == token and re.search(pattern, line, re.I) for t, pattern in exemptions)


def load_token_exemptions(root: Path) -> list[tuple[str, str]]:
    """
    Built-in exemptions plus the repository's docs/TOKEN_EXEMPTIONS.txt entries.

    Parameters
    ----------
    root : Path
        Repository root. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    list[tuple[str, str]]
        (token, line pattern) pairs. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If a file line does not have three tab-separated fields.

    Notes
    -----
    Pre-conditions : the file, when present, has lines of the form token TAB regex TAB reason; '#' lines are skipped.
    Post-conditions: built-in pairs come first.
    Complexity     : O(file lines).
    References     : LAB-CODE-001, Section 9.2.
    """
    pairs = list(TOKEN_EXEMPTIONS)
    file_path = root / TOKEN_EXEMPTION_FILE
    if not file_path.is_file():
        return pairs
    for number, text in enumerate(file_path.read_text(encoding="utf-8").splitlines(), start=1):
        if not text.strip() or text.startswith("#"):
            continue
        fields = text.split("\t")
        if len(fields) != 3:
            raise ValueError(
                f"[verify_lab_standard.load_token_exemptions]: line {number} of {TOKEN_EXEMPTION_FILE} has "
                f"{len(fields)} fields, not 3. "
                "This occurred because the line is not token, tab, regex, tab, reason. "
                "To resolve this, separate the three fields with single tab characters."
            )
        pairs.append((fields[0].strip().lower(), fields[1].strip()))
    return pairs


def audit_tokens(
    path: str, lines: Sequence[str], production: bool, exemptions: Sequence[tuple[str, str]]
) -> list[Violation]:
    """
    Spelling and banned-word checks for one file.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    lines : Sequence[str]
        Decoded lines. [Unit: lines] [Domain: Scalar] [Range: 1, 1000000]
    production : bool
        True under a production directory. [Unit: ND] [Domain: Flag] [Range: N/A]
    exemptions : Sequence[tuple[str, str]]
        (token, line pattern) pairs from load_token_exemptions. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    list[Violation]
        LAB-09 token violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If path is empty.

    Notes
    -----
    Pre-conditions : none beyond types.
    Post-conditions: the verifier's own path is skipped because it holds the lists.
    Complexity     : O(total characters) time.
    References     : LAB-CODE-001, Sections 9.1 and 9.2.
    """
    if not path:
        raise ValueError(
            "[verify_lab_standard.audit_tokens]: path is empty. "
            "This occurred because the caller lost the file path. "
            "To resolve this, pass the repository-relative path."
        )
    if path == SELF_EXEMPT_PATH:
        return []
    found: list[Violation] = []
    british_re = re.compile(r"\b(?:" + "|".join(BRITISH_SPELLINGS) + r")\b", re.I)
    everywhere_re = re.compile(r"\b(?:" + "|".join(BANNED_EVERYWHERE) + r")\b", re.I)
    production_re = re.compile(r"\b(?:" + "|".join(BANNED_IN_PRODUCTION) + r")\b", re.I)
    patterns = [british_re, everywhere_re] + ([production_re] if production else [])
    for idx, line in enumerate(lines):
        for pattern in patterns:
            hit = pattern.search(line)
            if hit is not None and not token_exempt(hit.group(0).lower(), line, exemptions):
                found.append(Violation("LAB-09", path, idx + 1, f"banned token '{hit.group(0)}'"))
    return found


def audit_comment_wording(path: str, lines: Sequence[str], suffix: str) -> list[Violation]:
    """
    Narration, banner, chat-phrase, and register checks on every comment in one file.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    lines : Sequence[str]
        Decoded lines. [Unit: lines] [Domain: Scalar] [Range: 1, 1000000]
    suffix : str
        File suffix selecting the comment leader. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    list[Violation]
        LAB-03 and LAB-12 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If suffix is unsupported (propagated from comment_body).

    Notes
    -----
    Pre-conditions : suffix is in SOURCE_SUFFIXES.
    Post-conditions: directive tags are never reported.
    Complexity     : O(total characters) time.
    References     : LAB-CODE-001, Sections 3.2 and 12.2.
    """
    if path == SELF_EXEMPT_PATH:
        return []
    found: list[Violation] = []
    verb_re = re.compile(r"^(?:" + "|".join(FORBIDDEN_COMMENT_VERBS) + r")(?:s|es|ing)?\b", re.I)
    opener_re = re.compile(r"^(?:" + "|".join(FORBIDDEN_COMMENT_OPENERS) + r")", re.I)
    banner_re = re.compile(BANNER_COMMENT_RE, re.I)
    phrase_re = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(p) for p in BANNED_PHRASES) + r")(?!\w)", re.I)
    register_re = re.compile(CONVERSATIONAL_RE, re.I)
    for idx, line in enumerate(lines):
        body = comment_body(line, suffix)
        if not body:
            continue
        narrates = verb_re.search(body) or opener_re.search(body) or banner_re.search(body)
        if narrates:
            found.append(Violation("LAB-03", path, idx + 1, f"comment narrates mechanics: '{body[:60]}'"))
        hit = phrase_re.search(body)
        if hit is not None:
            found.append(Violation("LAB-12", path, idx + 1, f"chat or marketing phrase '{hit.group(0)}'"))
        if register_re.search(body):
            found.append(Violation("LAB-12", path, idx + 1, "conversational register in comment"))
    return found


def callee_name(node: ast.Call) -> str:
    """
    Simple name of the callee of a call node.

    Parameters
    ----------
    node : ast.Call
        Call expression. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    str
        Function or attribute name, empty for calls on arbitrary expressions. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    TypeError
        If node is not an ast.Call.

    Notes
    -----
    Pre-conditions : node came from ast.parse.
    Post-conditions: 'np.zeros(...)' yields 'zeros'.
    Complexity     : O(1).
    References     : LAB-CODE-001, Section 5.1.
    """
    if not isinstance(node, ast.Call):
        raise TypeError(
            "[verify_lab_standard.callee_name]: node is not a Call. "
            "This occurred because a non-call node was dispatched. "
            "To resolve this, filter nodes with isinstance(node, ast.Call) first."
        )
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return ""


def loop_line_set(func: ast.FunctionDef) -> set[int]:
    """
    Line numbers covered by any for or while loop inside one callable.

    Parameters
    ----------
    func : ast.FunctionDef
        Callable under audit. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    set[int]
        One-based line numbers inside loop bodies. [Unit: lines] [Domain: Scalar]

    Raises
    ------
    TypeError
        If func is not a function definition.

    Notes
    -----
    Pre-conditions : func has end_lineno attributes.
    Post-conditions: nested loops are covered once.
    Complexity     : O(nodes + loop lines).
    References     : LAB-CODE-001, Section 5.1.
    """
    if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
        raise TypeError(
            "[verify_lab_standard.loop_line_set]: node is not a function definition. "
            "This occurred because a non-callable node was dispatched. "
            "To resolve this, filter nodes to FunctionDef before calling loop_line_set."
        )
    covered: set[int] = set()
    for node in ast.walk(func):
        if isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
            covered.update(range(node.lineno, node.end_lineno + 1))
    return covered


def complexity_metrics(func: ast.FunctionDef) -> tuple[int, int, int]:
    """
    McCabe complexity, maximum nesting depth, and widest boolean condition of one callable.

    Parameters
    ----------
    func : ast.FunctionDef
        Callable under audit. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    tuple[int, int, int]
        (complexity, nesting_depth, max_boolean_terms). [Unit: ND] [Domain: Scalar]

    Raises
    ------
    TypeError
        If func is not a function definition node.

    Notes
    -----
    Pre-conditions : func came from ast.parse.
    Post-conditions: complexity >= 1.
    Complexity     : O(nodes) time, O(depth) auxiliary; iterative so the verifier obeys Section 5.
    References     : LAB-CODE-001, Section 7.1.
    """
    if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
        raise TypeError(
            "[verify_lab_standard.complexity_metrics]: node is not a function definition. "
            "This occurred because a non-callable node was dispatched. "
            "To resolve this, filter nodes to FunctionDef before calling complexity_metrics."
        )
    branch_types = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.IfExp, ast.ExceptHandler)
    nesting_types = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.With, ast.Match)
    complexity = 1
    widest = 0
    deepest = 0
    stack: list[tuple[ast.AST, int]] = [(child, 0) for child in func.body]
    while stack:
        node, depth = stack.pop()
        next_depth = depth + 1 if isinstance(node, nesting_types) else depth
        deepest = max(deepest, next_depth)
        if isinstance(node, branch_types):
            complexity += 1
        if isinstance(node, ast.BoolOp):
            complexity += len(node.values) - 1
            widest = max(widest, len(node.values))
        stack.extend((child, next_depth) for child in ast.iter_child_nodes(node))
    return complexity, deepest, widest


def message_text(node: ast.AST) -> str:
    """
    Static text of a string or f-string node with interpolated fields replaced by '<val>'.

    Parameters
    ----------
    node : ast.AST
        First argument of an exception constructor. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    str
        Flattened text, empty when the node is not a string. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    TypeError
        If node is None.

    Notes
    -----
    Pre-conditions : node is an expression.
    Post-conditions: result is suitable for FAULT_MESSAGE_RE.
    Complexity     : O(fragments).
    References     : LAB-CODE-001, Section 10.
    """
    if node is None:
        raise TypeError(
            "[verify_lab_standard.message_text]: node is None. "
            "This occurred because the exception was raised with no arguments. "
            "To resolve this, pass the three-sentence message as the first argument."
        )
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "<val>" for v in node.values)
    return ""


def parameter_has_tags(doc: str, param: str) -> bool:
    """
    Whether a Numpydoc parameter entry carries both [Unit:] and [Domain:] tags.

    Parameters
    ----------
    doc : str
        Docstring text. [Unit: ND] [Domain: Scalar] [Range: N/A]
    param : str
        Parameter name to look up. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    bool
        True when the entry exists and both tags appear before the next entry. [Unit: ND] [Domain: Flag]

    Raises
    ------
    ValueError
        If param is empty.

    Notes
    -----
    Pre-conditions : doc follows Numpydoc layout.
    Post-conditions: a missing entry yields False.
    Complexity     : O(len(doc)).
    References     : LAB-CODE-001, Section 4.2.
    """
    if not param:
        raise ValueError(
            "[verify_lab_standard.parameter_has_tags]: param is empty. "
            "This occurred because an unnamed argument reached the docstring check. "
            "To resolve this, pass the parameter identifier from the function signature."
        )
    doc_lines = doc.splitlines()
    entry_re = re.compile(r"^\s*" + re.escape(param) + r"\s*:")
    next_entry_re = re.compile(r"^\s*\w+\s*:|^\s*-{3,}|^\s*[A-Z][a-z]+$")
    collecting = False
    block = ""
    for text in doc_lines:
        if collecting and next_entry_re.match(text):
            break
        if collecting:
            block += text
        if entry_re.match(text):
            collecting = True
    return "[Unit:" in block and "[Domain:" in block


def docstring_section_problems(doc: str, has_params: bool) -> list[str]:
    """
    Missing or misordered Numpydoc sections in one docstring.

    Parameters
    ----------
    doc : str
        Docstring text. [Unit: ND] [Domain: Scalar] [Range: N/A]
    has_params : bool
        True when the callable has parameters other than self or cls. [Unit: ND] [Domain: Flag] [Range: N/A]

    Returns
    -------
    list[str]
        One short description per problem. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    TypeError
        If doc is not a string.

    Notes
    -----
    Pre-conditions : none beyond types.
    Post-conditions: an empty list means all required sections exist in order.
    Complexity     : O(len(doc)).
    References     : LAB-CODE-001, Section 4.2.
    """
    if not isinstance(doc, str):
        raise TypeError(
            "[verify_lab_standard.docstring_section_problems]: doc is not a string. "
            "This occurred because a missing docstring reached the section check. "
            "To resolve this, report the missing docstring before calling docstring_section_problems."
        )
    positions = [doc.find(section) for section in NUMPYDOC_SECTIONS]
    present = [p for p in positions if p >= 0]
    problems: list[str] = []
    if has_params and positions[0] < 0:
        problems.append("missing Parameters section")
    if positions[2] < 0:
        problems.append("missing Raises section")
    if present != sorted(present):
        problems.append("Numpydoc sections out of order")
    return problems


def audit_docstring(path: str, func: ast.FunctionDef, doc: str | None) -> list[Violation]:
    """
    Numpydoc presence, preamble, section, example, and parameter-tag checks for one callable.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    func : ast.FunctionDef
        Callable under audit. [Unit: ND] [Domain: Scalar] [Range: N/A]
    doc : str | None
        Docstring text, None when absent. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    list[Violation]
        LAB-04 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If path is empty.

    Notes
    -----
    Pre-conditions : none beyond types.
    Post-conditions: one violation per missing element.
    Complexity     : O(len(doc) * parameters).
    References     : LAB-CODE-001, Section 4.2.
    """
    if not path:
        raise ValueError(
            "[verify_lab_standard.audit_docstring]: path is empty. "
            "This occurred because the caller lost the file path. "
            "To resolve this, pass the repository-relative path."
        )
    name = func.name
    if doc is None:
        return [Violation("LAB-04", path, func.lineno, f"{name}: no docstring")]
    found: list[Violation] = []
    params = [a.arg for a in func.args.args + func.args.kwonlyargs if a.arg not in ("self", "cls")]
    if re.search(DOCSTRING_PREAMBLE_RE, doc, re.I):
        found.append(Violation("LAB-04", path, func.lineno, f"{name}: conversational summary line"))
    if ">>>" in doc or "Example" in doc:
        found.append(Violation("LAB-04", path, func.lineno, f"{name}: examples belong in tests/"))
    for problem in docstring_section_problems(doc, len(params) > 0):
        found.append(Violation("LAB-04", path, func.lineno, f"{name}: {problem}"))
    for param in params:
        if not parameter_has_tags(doc, param):
            found.append(Violation("LAB-04", path, func.lineno, f"{name}: '{param}' lacks [Unit:] and [Domain:]"))
    return found


def function_shape_metrics(func: ast.FunctionDef, lines: Sequence[str]) -> dict[str, int]:
    """
    Executable lines, blank lines, complexity, nesting depth, boolean width, and parameter count of one callable.

    Parameters
    ----------
    func : ast.FunctionDef
        Callable under audit. [Unit: ND] [Domain: Scalar] [Range: N/A]
    lines : Sequence[str]
        Source lines of the module. [Unit: lines] [Domain: Scalar] [Range: 1, 1000000]

    Returns
    -------
    dict[str, int]
        Keys exec, blank, complexity, depth, widest, params. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If func lacks line numbers.

    Notes
    -----
    Pre-conditions : func came from ast.parse with positions.
    Post-conditions: executable lines exclude the docstring and comment-only lines.
    Complexity     : O(nodes + body lines).
    References     : LAB-CODE-001, Section 7.1.
    """
    if getattr(func, "lineno", 0) <= 0:
        raise ValueError(
            "[verify_lab_standard.function_shape_metrics]: function node has no line number. "
            "This occurred because the tree was built without source positions. "
            "To resolve this, parse the file with ast.parse so positions are attached."
        )
    body_start = func.body[0].end_lineno if ast.get_docstring(func) is not None else func.lineno
    body = [lines[k].strip() for k in range(body_start, func.end_lineno)]
    code_lines = [text for text in body if text]
    complexity, depth, widest = complexity_metrics(func)
    params = [a for a in func.args.args + func.args.kwonlyargs if a.arg not in ("self", "cls")]
    return {
        "exec": sum(1 for text in code_lines if not text.startswith("#")),
        "blank": len(body) - len(code_lines),
        "complexity": complexity,
        "depth": depth,
        "widest": widest,
        "params": len(params),
    }


def audit_function_shape(path: str, func: ast.FunctionDef, lines: Sequence[str]) -> list[Violation]:
    """
    Shape limits of Section 7.1, blank-line cadence of Section 9.3, and function name of Section 9.4.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    func : ast.FunctionDef
        Callable under audit. [Unit: ND] [Domain: Scalar] [Range: N/A]
    lines : Sequence[str]
        Source lines of the module. [Unit: lines] [Domain: Scalar] [Range: 1, 1000000]

    Returns
    -------
    list[Violation]
        LAB-07 and LAB-09 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If func lacks line numbers (propagated from function_shape_metrics).

    Notes
    -----
    Pre-conditions : func came from ast.parse with positions.
    Post-conditions: one violation per exceeded limit.
    Complexity     : O(nodes + body lines).
    References     : LAB-CODE-001, Sections 7.1, 9.3, 9.4.
    """
    name = func.name
    line = func.lineno
    m = function_shape_metrics(func, lines)
    found: list[Violation] = []
    if m["exec"] > MAX_FUNCTION_EXEC_LINES_ND:
        found.append(Violation("LAB-07", path, line, f"{name}: {m['exec']} executable lines"))
    if m["exec"] > BLANK_CADENCE_MIN_LINES_ND and m["blank"] > (m["exec"] // 3) + 2:
        found.append(Violation("LAB-09", path, line, f"{name}: {m['blank']} blank lines in {m['exec']}"))
    if m["complexity"] > MAX_CYCLOMATIC_COMPLEXITY_ND:
        found.append(Violation("LAB-07", path, line, f"{name}: complexity {m['complexity']}"))
    if m["depth"] > MAX_NESTING_DEPTH_ND:
        found.append(Violation("LAB-07", path, line, f"{name}: nesting depth {m['depth']}"))
    if m["widest"] > MAX_BOOLEAN_CONDITIONS_ND:
        found.append(Violation("LAB-07", path, line, f"{name}: {m['widest']} boolean terms in one condition"))
    if m["params"] > MAX_PARAMETERS_ND:
        found.append(Violation("LAB-07", path, line, f"{name}: {m['params']} parameters"))
    if re.search(BANNED_IDENTIFIER_RE, name):
        found.append(Violation("LAB-09", path, line, f"banned function name '{name}'"))
    return found


def audit_literals(path: str, func: ast.FunctionDef) -> list[Violation]:
    """
    Inline numeric literals outside the permitted set inside one production callable.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    func : ast.FunctionDef
        Callable under audit. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    list[Violation]
        LAB-02 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    TypeError
        If func is not a function definition.

    Notes
    -----
    Pre-conditions : caller applies this only to production code.
    Post-conditions: booleans are not treated as integers.
    Complexity     : O(nodes).
    References     : LAB-CODE-001, Section 2.3.
    """
    if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
        raise TypeError(
            "[verify_lab_standard.audit_literals]: node is not a function definition. "
            "This occurred because a non-callable node was dispatched. "
            "To resolve this, filter nodes to FunctionDef before calling audit_literals."
        )
    found: list[Violation] = []
    for node in ast.walk(func):
        if not isinstance(node, ast.Constant):
            continue
        value = node.value
        permitted = PERMITTED_INT_LITERALS if type(value) is int else PERMITTED_FLOAT_LITERALS
        if type(value) in (int, float) and value not in permitted:
            found.append(Violation("LAB-02", path, node.lineno, f"{func.name}: inline literal {value!r}"))
    return found


def audit_numeric_call(path: str, name: str, node: ast.Call, lines: Sequence[str]) -> list[Violation]:
    """
    atan, inv, and unclamped inverse-trigonometric calls.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    name : str
        Enclosing function name. [Unit: ND] [Domain: Scalar] [Range: N/A]
    node : ast.Call
        Call under audit. [Unit: ND] [Domain: Scalar] [Range: N/A]
    lines : Sequence[str]
        Source lines of the module. [Unit: lines] [Domain: Scalar] [Range: 1, 1000000]

    Returns
    -------
    list[Violation]
        Zero or one LAB-06 violation. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    TypeError
        If node is not a Call (propagated from callee_name).

    Notes
    -----
    Pre-conditions : node came from ast.parse.
    Post-conditions: a clamp on the same line or the line above satisfies the acos/asin rule.
    Complexity     : O(1).
    References     : LAB-CODE-001, Section 6.1.
    """
    callee = callee_name(node)
    line = node.lineno
    if callee in ("atan", "inv"):
        return [Violation("LAB-06", path, line, f"{name}: '{callee}' banned, use atan2 or a solver")]
    context = lines[line - 1] + lines[line - 2]
    complex_domain = any(marker in context for marker in COMPLEX_MARKERS)
    if callee in CLAMPED_CALL_NAMES and CLAMP_MARKER not in context and not complex_domain:
        return [Violation("LAB-06", path, line, f"{name}: '{callee}' argument not clamped")]
    return []


def audit_calls(path: str, func: ast.FunctionDef, lines: Sequence[str], production: bool) -> list[Violation]:
    """
    Recursion, loop allocation, and numerical-domain checks on every call in one callable.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    func : ast.FunctionDef
        Callable under audit. [Unit: ND] [Domain: Scalar] [Range: N/A]
    lines : Sequence[str]
        Source lines of the module. [Unit: lines] [Domain: Scalar] [Range: 1, 1000000]
    production : bool
        True under a production directory. [Unit: ND] [Domain: Flag] [Range: N/A]

    Returns
    -------
    list[Violation]
        LAB-05 and LAB-06 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If lines is empty.

    Notes
    -----
    Pre-conditions : func came from ast.parse.
    Post-conditions: allocation rules apply inside kernels only (Section 5.1).
    Complexity     : O(nodes).
    References     : LAB-CODE-001, Sections 5.1 and 6.1.
    """
    if len(lines) == 0:
        raise ValueError(
            "[verify_lab_standard.audit_calls]: lines is empty. "
            "This occurred because the module text was not passed through. "
            "To resolve this, pass the decoded source lines."
        )
    name = func.name
    kernel = production and name.startswith(KERNEL_PREFIXES)
    found: list[Violation] = []
    for node in ast.walk(func):
        if not isinstance(node, ast.Call):
            continue
        callee = callee_name(node)
        allocating = kernel and callee in BANNED_LOOP_CALLS
        if callee == name:
            found.append(Violation("LAB-05", path, node.lineno, f"{name}: recursion"))
        if allocating:
            found.append(Violation("LAB-05", path, node.lineno, f"{name}: '{callee}()' allocates in loop or kernel"))
        found.extend(audit_numeric_call(path, name, node, lines))
    return found


def audit_loop_bodies(path: str, func: ast.FunctionDef, lines: Sequence[str]) -> list[Violation]:
    """
    Comprehensions and unguarded accumulators anywhere inside one production kernel.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    func : ast.FunctionDef
        Callable under audit. [Unit: ND] [Domain: Scalar] [Range: N/A]
    lines : Sequence[str]
        Source lines of the module. [Unit: lines] [Domain: Scalar] [Range: 1, 1000000]

    Returns
    -------
    list[Violation]
        LAB-05 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If lines is empty.

    Notes
    -----
    Pre-conditions : caller applies this only to production code.
    Post-conditions: the overflow-guard window is the 3 lines above the accumulator.
    Complexity     : O(nodes).
    References     : LAB-CODE-001, Sections 3.3 and 5.1.
    """
    if len(lines) == 0:
        raise ValueError(
            "[verify_lab_standard.audit_loop_bodies]: lines is empty. "
            "This occurred because the module text was not passed through. "
            "To resolve this, pass the decoded source lines."
        )
    name = func.name
    comprehension_types = (ast.ListComp, ast.DictComp, ast.SetComp, ast.GeneratorExp)
    found: list[Violation] = []
    if not name.startswith(KERNEL_PREFIXES):
        return found
    for node in ast.walk(func):
        line = getattr(node, "lineno", func.lineno)
        if isinstance(node, comprehension_types):
            found.append(Violation("LAB-05", path, line, f"{name}: comprehension inside loop or kernel"))
        window = " ".join(lines[max(0, line - 1 - OVERFLOW_GUARD_LOOKBACK_LINES):line - 1])
        if isinstance(node, ast.AugAssign) and "[OVERFLOW-GUARD]:" not in window:
            found.append(Violation("LAB-05", path, line, f"{name}: accumulator without [OVERFLOW-GUARD]:"))
    return found


def audit_unbounded_and_float_compare(path: str, func: ast.FunctionDef) -> list[Violation]:
    """
    while True loops and float equality comparisons in one callable, any layer.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    func : ast.FunctionDef
        Callable under audit. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    list[Violation]
        LAB-05 and LAB-06 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    TypeError
        If func is not a function definition.

    Notes
    -----
    Pre-conditions : func came from ast.parse.
    Post-conditions: only comparisons against a float literal are detectable statically.
    Complexity     : O(nodes).
    References     : LAB-CODE-001, Sections 5.1 and 6.1.
    """
    if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
        raise TypeError(
            "[verify_lab_standard.audit_unbounded_and_float_compare]: node is not a function definition. "
            "This occurred because a non-callable node was dispatched. "
            "To resolve this, filter nodes to FunctionDef before calling this audit."
        )
    name = func.name
    found: list[Violation] = []
    for node in ast.walk(func):
        line = getattr(node, "lineno", func.lineno)
        unbounded = isinstance(node, ast.While) and isinstance(node.test, ast.Constant)
        if unbounded and node.test.value in (True, 1):
            found.append(Violation("LAB-05", path, line, f"{name}: unbounded while"))
        if not isinstance(node, ast.Compare):
            continue
        equality = any(isinstance(op, (ast.Eq, ast.NotEq)) for op in node.ops)
        operands = [node.left] + list(node.comparators)
        float_literal = any(isinstance(o, ast.Constant) and type(o.value) is float for o in operands)
        if equality and float_literal:
            found.append(Violation("LAB-06", path, line, f"{name}: float compared with == or !="))
    return found


def audit_banned_statements(path: str, func: ast.FunctionDef) -> list[Violation]:
    """
    assert, lambda, global, nonlocal, and banned builtin calls in one production callable.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    func : ast.FunctionDef
        Callable under audit. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    list[Violation]
        LAB-07 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    TypeError
        If func is not a function definition.

    Notes
    -----
    Pre-conditions : caller applies this only to production code.
    Post-conditions: one violation per banned node.
    Complexity     : O(nodes).
    References     : LAB-CODE-001, Section 7.3.
    """
    if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
        raise TypeError(
            "[verify_lab_standard.audit_banned_statements]: node is not a function definition. "
            "This occurred because a non-callable node was dispatched. "
            "To resolve this, filter nodes to FunctionDef before calling audit_banned_statements."
        )
    name = func.name
    banned_types = (ast.Assert, ast.Lambda, ast.Global, ast.Nonlocal)
    found: list[Violation] = []
    for node in ast.walk(func):
        line = getattr(node, "lineno", func.lineno)
        if isinstance(node, banned_types):
            found.append(Violation("LAB-07", path, line, f"{name}: {type(node).__name__} not permitted"))
        if isinstance(node, ast.Call) and callee_name(node) in BANNED_CALL_NAMES:
            found.append(Violation("LAB-07", path, line, f"{name}: call to '{callee_name(node)}'"))
    return found


def audit_exceptions(path: str, func: ast.FunctionDef, production: bool) -> list[Violation]:
    """
    Exception handlers, raise messages, and guard density in one callable.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    func : ast.FunctionDef
        Callable under audit. [Unit: ND] [Domain: Scalar] [Range: N/A]
    production : bool
        True under a production directory. [Unit: ND] [Domain: Flag] [Range: N/A]

    Returns
    -------
    list[Violation]
        LAB-07 and LAB-10 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    TypeError
        If func is not a function definition.

    Notes
    -----
    Pre-conditions : func came from ast.parse.
    Post-conditions: guard density is enforced only in production callables over the line threshold.
    Complexity     : O(nodes).
    References     : LAB-CODE-001, Sections 7.2, 7.3, 10.
    """
    if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
        raise TypeError(
            "[verify_lab_standard.audit_exceptions]: node is not a function definition. "
            "This occurred because a non-callable node was dispatched. "
            "To resolve this, filter nodes to FunctionDef before calling audit_exceptions."
        )
    name = func.name
    found: list[Violation] = []
    raises = 0
    for node in ast.walk(func):
        if isinstance(node, ast.ExceptHandler):
            found.extend(audit_except_clause(path, name, node))
        if isinstance(node, ast.Raise):
            raises += 1
            found.extend(audit_raise(path, name, node))
    long_enough = (func.end_lineno - func.lineno) > GUARD_LINE_THRESHOLD_ND
    if production and long_enough and raises < MIN_GUARDS_ND:
        found.append(Violation("LAB-07", path, func.lineno, f"{name}: {raises} guard(s), {MIN_GUARDS_ND} required"))
    return found


def audit_except_clause(path: str, name: str, node: ast.ExceptHandler) -> list[Violation]:
    """
    Generic or swallowing except handler check.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    name : str
        Enclosing function name. [Unit: ND] [Domain: Scalar] [Range: N/A]
    node : ast.ExceptHandler
        Handler under audit. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    list[Violation]
        Zero or one LAB-07 violation. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    TypeError
        If node is not an ExceptHandler.

    Notes
    -----
    Pre-conditions : none beyond types.
    Post-conditions: 'except Exception' and 'except: pass' are both reported.
    Complexity     : O(1).
    References     : LAB-CODE-001, Section 7.3.
    """
    if not isinstance(node, ast.ExceptHandler):
        raise TypeError(
            "[verify_lab_standard.audit_except_clause]: node is not an ExceptHandler. "
            "This occurred because a non-handler node was dispatched. "
            "To resolve this, filter nodes with isinstance before calling audit_except_clause."
        )
    generic_name = isinstance(node.type, ast.Name) and node.type.id in ("Exception", "BaseException")
    generic = node.type is None or generic_name
    swallow = len(node.body) == 1 and isinstance(node.body[0], (ast.Pass, ast.Continue))
    if generic or swallow:
        return [Violation("LAB-07", path, node.lineno, f"{name}: generic or swallowing except")]
    return []


def audit_raise(path: str, name: str, node: ast.Raise) -> list[Violation]:
    """
    Three-sentence message check on one raise statement.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    name : str
        Enclosing function name. [Unit: ND] [Domain: Scalar] [Range: N/A]
    node : ast.Raise
        Raise statement under audit. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    list[Violation]
        Zero or one LAB-10 violation. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    TypeError
        If node is not a Raise.

    Notes
    -----
    Pre-conditions : none beyond types.
    Post-conditions: a bare re-raise (no exception expression) is accepted here and judged by context in review.
    Complexity     : O(message fragments).
    References     : LAB-CODE-001, Section 10.
    """
    if not isinstance(node, ast.Raise):
        raise TypeError(
            "[verify_lab_standard.audit_raise]: node is not a Raise. "
            "This occurred because a non-raise node was dispatched. "
            "To resolve this, filter nodes with isinstance before calling audit_raise."
        )
    if node.exc is None or not isinstance(node.exc, ast.Call):
        return []
    if not node.exc.args:
        return [Violation("LAB-10", path, node.lineno, f"{name}: exception raised without a message")]
    if not re.match(FAULT_MESSAGE_RE, message_text(node.exc.args[0]), re.S):
        return [Violation("LAB-10", path, node.lineno, f"{name}: message is not the three-sentence form")]
    return []


def audit_module_header(path: str, tree: ast.Module) -> list[Violation]:
    """
    Presence of the four Section 4.1 header fields in one Python module.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    tree : ast.Module
        Parsed module. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    list[Violation]
        LAB-04 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    TypeError
        If tree is not an ast.Module.

    Notes
    -----
    Pre-conditions : tree came from ast.parse.
    Post-conditions: every missing field is reported separately.
    Complexity     : O(len(header)).
    References     : LAB-CODE-001, Section 4.1.
    """
    if not isinstance(tree, ast.Module):
        raise TypeError(
            "[verify_lab_standard.audit_module_header]: tree is not an ast.Module. "
            "This occurred because a sub-node was dispatched instead of the parsed file. "
            "To resolve this, pass the result of ast.parse."
        )
    header = ast.get_docstring(tree) or ""
    return [Violation("LAB-04", path, 1, f"module header lacks '{f}'") for f in MODULE_HEADER_FIELDS if f not in header]


def audit_imports(path: str, tree: ast.Module, layer: int) -> list[Violation]:
    """
    Wildcard imports and upward imports in one Python module.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    tree : ast.Module
        Parsed module. [Unit: ND] [Domain: Scalar] [Range: N/A]
    layer : int
        Layer index of the file's top directory. [Unit: ND] [Domain: Scalar] [Range: 0, 4]

    Returns
    -------
    list[Violation]
        LAB-07 and LAB-08 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If layer is outside the layer range.

    Notes
    -----
    Pre-conditions : tree came from ast.parse.
    Post-conditions: an import whose top package is not a lab layer is ignored.
    Complexity     : O(nodes).
    References     : LAB-CODE-001, Sections 7.3 and 8.2.
    """
    if layer < 0 or layer > max(LAYER_OF_DIR.values()):
        raise ValueError(
            f"[verify_lab_standard.audit_imports]: layer={layer} is outside the layer range. "
            "This occurred because the file sits outside the Section 8.1 directories. "
            "To resolve this, move the file into core/, models/, runtime/, bsp/, rtl/, tests/, or docs/."
        )
    found: list[Violation] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom):
            continue
        root = (node.module or "").split(".")[0]
        if any(alias.name == "*" for alias in node.names):
            found.append(Violation("LAB-07", path, node.lineno, "wildcard import"))
        if LAYER_OF_DIR.get(root, -1) > layer:
            found.append(Violation("LAB-08", path, node.lineno, f"upward import of '{node.module}'"))
    return found


def tree_source(tree: ast.Module) -> str:
    """
    Source text attached to a parsed module by audit_python_module.

    Parameters
    ----------
    tree : ast.Module
        Parsed module carrying a lab_source attribute. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    str
        The module source. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If the tree carries no source.

    Notes
    -----
    Pre-conditions : tree came from audit_python_module.
    Post-conditions: ast.get_source_segment works on the result.
    Complexity     : O(1).
    References     : LAB-CODE-001, Section 1.2.
    """
    source = getattr(tree, "lab_source", None)
    if source is None:
        raise ValueError(
            "[verify_lab_standard.tree_source]: tree has no lab_source attribute. "
            "This occurred because the tree was parsed outside audit_python_module. "
            "To resolve this, set tree.lab_source to the module text after ast.parse."
        )
    return source


def is_split_step(tree: ast.Module, node: ast.FunctionDef) -> bool:
    """
    Whether a private function is a documented split step permitted by Section 1.2.

    Parameters
    ----------
    tree : ast.Module
        Parsed module carrying its source. [Unit: ND] [Domain: Scalar] [Range: N/A]
    node : ast.FunctionDef
        Private function definition. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    bool
        True when the docstring names a Parent and the body carries a [SPEC-REF]: tag. [Unit: ND] [Domain: Flag]

    Raises
    ------
    ValueError
        If the tree carries no source (propagated from tree_source).

    Notes
    -----
    Pre-conditions : node belongs to tree.
    Post-conditions: a missing docstring yields False.
    Complexity     : O(len(function source)).
    References     : LAB-CODE-001, Section 1.2.
    """
    doc = ast.get_docstring(node) or ""
    segment = ast.get_source_segment(tree_source(tree), node) or ""
    return SPLIT_HELPER_KEY in doc and "[SPEC-REF]:" in segment


def audit_private_helpers(path: str, tree: ast.Module) -> list[Violation]:
    """
    Private callables called fewer than twice in one production module.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    tree : ast.Module
        Parsed module. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    list[Violation]
        LAB-01 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    TypeError
        If tree is not an ast.Module.

    Notes
    -----
    Pre-conditions : caller applies this only to production code.
    Post-conditions: dunder methods and documented split steps (Parent key plus [SPEC-REF]:) are not counted.
    Complexity     : O(nodes).
    References     : LAB-CODE-001, Section 1.2.
    """
    if not isinstance(tree, ast.Module):
        raise TypeError(
            "[verify_lab_standard.audit_private_helpers]: tree is not an ast.Module. "
            "This occurred because a sub-node was dispatched instead of the parsed file. "
            "To resolve this, pass the result of ast.parse."
        )
    private_defs: dict[str, int] = {}
    call_counts: dict[str, int] = {}
    for node in ast.walk(tree):
        private = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and re.match(r"^_[^_]", node.name)
        if private and not is_split_step(tree, node):
            private_defs[node.name] = node.lineno
        if isinstance(node, ast.Call):
            call_counts[callee_name(node)] = call_counts.get(callee_name(node), 0) + 1
    found: list[Violation] = []
    for private_name, def_line in private_defs.items():
        if call_counts.get(private_name, 0) < 2:
            found.append(Violation("LAB-01", path, def_line, f"private '{private_name}' called fewer than 2 times"))
    return found


def audit_names(path: str, tree: ast.Module, production: bool) -> list[Violation]:
    """
    Class names in every layer and stored identifiers in production modules.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    tree : ast.Module
        Parsed module. [Unit: ND] [Domain: Scalar] [Range: N/A]
    production : bool
        True under a production directory. [Unit: ND] [Domain: Flag] [Range: N/A]

    Returns
    -------
    list[Violation]
        LAB-09 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    TypeError
        If tree is not an ast.Module.

    Notes
    -----
    Pre-conditions : tree came from ast.parse.
    Post-conditions: class-name rules apply to every layer; identifier rules to production only.
    Complexity     : O(nodes).
    References     : LAB-CODE-001, Section 9.4.
    """
    if not isinstance(tree, ast.Module):
        raise TypeError(
            "[verify_lab_standard.audit_names]: tree is not an ast.Module. "
            "This occurred because a sub-node was dispatched instead of the parsed file. "
            "To resolve this, pass the result of ast.parse."
        )
    found: list[Violation] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and re.search(BANNED_CLASS_RE, node.name):
            found.append(Violation("LAB-09", path, node.lineno, f"banned class name '{node.name}'"))
        stored = production and isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)
        if stored and (node.id in BANNED_IDENTIFIERS or re.search(BANNED_IDENTIFIER_RE, node.id)):
            found.append(Violation("LAB-09", path, node.lineno, f"banned identifier '{node.id}'"))
    return found


def audit_main_blocks(path: str, tree: ast.Module) -> list[Violation]:
    """
    Entry-point blocks inside one production (library) module.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    tree : ast.Module
        Parsed module. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    list[Violation]
        LAB-12 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    TypeError
        If tree is not an ast.Module.

    Notes
    -----
    Pre-conditions : caller applies this only to production code.
    Post-conditions: one violation per main block.
    Complexity     : O(nodes).
    References     : LAB-CODE-001, Section 12.1 R12-07.
    """
    if not isinstance(tree, ast.Module):
        raise TypeError(
            "[verify_lab_standard.audit_main_blocks]: tree is not an ast.Module. "
            "This occurred because a sub-node was dispatched instead of the parsed file. "
            "To resolve this, pass the result of ast.parse."
        )
    found: list[Violation] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and "__main__" in ast.dump(node.test):
            found.append(Violation("LAB-12", path, node.lineno, "__main__ block in library module"))
    return found


def audit_constant_citations(path: str, tree: ast.Module, lines: Sequence[str]) -> list[Violation]:
    """
    Top-level assignments without a [UNIT:] [REF:] line above them.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    tree : ast.Module
        Parsed module. [Unit: ND] [Domain: Scalar] [Range: N/A]
    lines : Sequence[str]
        Decoded lines. [Unit: lines] [Domain: Scalar] [Range: 1, 1000000]

    Returns
    -------
    list[Violation]
        LAB-02 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If lines is empty.

    Notes
    -----
    Pre-conditions : tree came from ast.parse of lines.
    Post-conditions: only module-level Assign and AnnAssign statements are inspected.
    Complexity     : O(top-level statements).
    References     : LAB-CODE-001, Section 2.2.
    """
    if len(lines) == 0:
        raise ValueError(
            "[verify_lab_standard.audit_constant_citations]: lines is empty. "
            "This occurred because the module text was not passed through. "
            "To resolve this, pass the decoded source lines."
        )
    found: list[Violation] = []
    for stmt in tree.body:
        previous = lines[stmt.lineno - 2] if stmt.lineno >= 2 else ""
        cited = "[UNIT:" in previous and "[REF:" in previous
        if isinstance(stmt, (ast.Assign, ast.AnnAssign)) and not cited:
            found.append(Violation("LAB-02", path, stmt.lineno, "top-level constant without [UNIT:] [REF:] line"))
    return found


def audit_python_module(path: str, text: str, lines: Sequence[str], layer: int) -> list[Violation]:
    """
    All Python structural checks for one module.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    text : str
        Full decoded source. [Unit: ND] [Domain: Scalar] [Range: N/A]
    lines : Sequence[str]
        Decoded lines. [Unit: lines] [Domain: Scalar] [Range: 1, 1000000]
    layer : int
        Layer index of the file's top directory. [Unit: ND] [Domain: Scalar] [Range: 0, 4]

    Returns
    -------
    list[Violation]
        Every AST-level violation in the module. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    SyntaxError
        If text does not parse as Python.

    Notes
    -----
    Pre-conditions : text parses.
    Post-conditions: every callable has been passed through all function-level audits.
    Complexity     : O(nodes * audits).
    References     : LAB-CODE-001, Section 13.
    """
    tree = ast.parse(text, filename=path)
    tree.lab_source = text
    production = layer <= PRODUCTION_LAYER_MAX_ND
    found = audit_module_header(path, tree)
    found.extend(audit_imports(path, tree, layer))
    found.extend(audit_names(path, tree, production))
    found.extend(audit_constant_citations(path, tree, lines))
    if production:
        found.extend(audit_private_helpers(path, tree))
        found.extend(audit_main_blocks(path, tree))
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        found.extend(audit_docstring(path, node, ast.get_docstring(node)))
        found.extend(audit_function_shape(path, node, lines))
        found.extend(audit_calls(path, node, lines, production))
        found.extend(audit_unbounded_and_float_compare(path, node))
        found.extend(audit_exceptions(path, node, production))
        if production:
            found.extend(audit_literals(path, node))
            found.extend(audit_loop_bodies(path, node, lines))
            found.extend(audit_banned_statements(path, node))
    return found


def apply_waivers(found: Sequence[Violation], lines: Sequence[str]) -> list[Violation]:
    """
    Drop violations whose preceding line carries a waiver tag for the same rule.

    Parameters
    ----------
    found : Sequence[Violation]
        Violations for one file. [Unit: ND] [Domain: Scalar] [Range: N/A]
    lines : Sequence[str]
        Decoded lines of that file. [Unit: lines] [Domain: Scalar] [Range: 1, 1000000]

    Returns
    -------
    list[Violation]
        Violations that are not waived. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If lines is empty.

    Notes
    -----
    Pre-conditions : waiver tags follow Section 15.
    Post-conditions: a waiver removes only the named rule on the next line.
    Complexity     : O(violations).
    References     : LAB-CODE-001, Section 15.
    """
    if len(lines) == 0:
        raise ValueError(
            "[verify_lab_standard.apply_waivers]: lines is empty. "
            "This occurred because the module text was not passed through. "
            "To resolve this, pass the decoded source lines."
        )
    kept: list[Violation] = []
    for item in found:
        previous = lines[item.line - 2] if item.line >= 2 else ""
        match = re.search(WAIVER_RE, previous)
        if match is None or match.group(1) != item.rule:
            kept.append(item)
    return kept


def audit_file(root: Path, file_path: Path, exemptions: Sequence[tuple[str, str]]) -> list[Violation]:
    """
    Every applicable check for one source file.

    Parameters
    ----------
    root : Path
        Repository root. [Unit: ND] [Domain: Scalar] [Range: N/A]
    file_path : Path
        Absolute path of the file. [Unit: ND] [Domain: Scalar] [Range: N/A]
    exemptions : Sequence[tuple[str, str]]
        Token exemptions from load_token_exemptions. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    list[Violation]
        Violations after waivers. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If file_path is not under root.

    Notes
    -----
    Pre-conditions : file_path has a supported suffix.
    Post-conditions: a file outside the Section 8.1 layout yields exactly one LAB-08 violation.
    Complexity     : O(file size).
    References     : LAB-CODE-001, Section 13.
    """
    if root not in file_path.parents:
        raise ValueError(
            f"[verify_lab_standard.audit_file]: '{file_path}' is not under '{root}'. "
            "This occurred because the walker produced a path outside the repository. "
            "To resolve this, pass paths produced by os.walk(root)."
        )
    relative = file_path.relative_to(root)
    rel = relative.as_posix()
    top = layer_name(relative.parts[0]) if len(relative.parts) > 1 else ""
    found: list[Violation] = []
    if file_path.stem in BANNED_FILE_STEMS or re.search(BANNED_FILE_SUFFIX_RE, file_path.stem):
        found.append(Violation("LAB-08", rel, 1, f"banned file name '{file_path.name}'"))
    if top not in LAYER_OF_DIR:
        found.append(Violation("LAB-08", rel, 1, "source file outside the Section 8.2 folders"))
        return found
    if top in NO_CODE_DIRS:
        found.append(Violation("LAB-08", rel, 1, f"source file under {top}/, which holds no code"))
        return found
    layer = LAYER_OF_DIR[top]
    raw = file_path.read_bytes()
    text = raw.decode("utf-8-sig", errors="replace")
    lines = text.splitlines() or [""]
    production = layer <= PRODUCTION_LAYER_MAX_ND
    found.extend(audit_bytes_and_lines(rel, raw, lines))
    found.extend(audit_tokens(rel, lines, production, exemptions))
    found.extend(audit_comment_wording(rel, lines, file_path.suffix))
    if file_path.suffix == ".py":
        found.extend(audit_python_source(rel, text, lines, layer))
    if file_path.suffix == ".m":
        found.extend(audit_matlab_module(rel, lines, production))
    return apply_waivers(found, lines)


def layer_name(folder_name: str) -> str:
    """
    Layer key for a folder name, with a MATLAB package prefix removed.

    Parameters
    ----------
    folder_name : str
        Immediate folder name such as 'core' or '+core'. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    str
        The name without a leading '+'. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If folder_name is empty.

    Notes
    -----
    Pre-conditions : none beyond types.
    Post-conditions: result is a key of LAYER_OF_DIR when the folder is a layer folder.
    Complexity     : O(1).
    References     : LAB-CODE-001, Section 8.3, MATLAB packages.
    """
    if not folder_name:
        raise ValueError(
            "[verify_lab_standard.layer_name]: folder_name is empty. "
            "This occurred because a path with no parts was dispatched. "
            "To resolve this, pass the first component of a repository-relative path."
        )
    return folder_name[1:] if folder_name.startswith("+") else folder_name


def audit_binary_twins(root: Path) -> list[Violation]:
    """
    Text twin present and current for every .mlapp and .slx in the repository.

    Parameters
    ----------
    root : Path
        Repository root. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    list[Violation]
        LAB-08 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If root is not a directory.

    Notes
    -----
    Pre-conditions : none beyond types.
    Post-conditions: a twin older than its binary is reported as stale.
    Complexity     : O(files).
    References     : LAB-CODE-001, Section 8.3, binary models.
    """
    if not root.is_dir():
        raise ValueError(
            f"[verify_lab_standard.audit_binary_twins]: '{root}' is not a directory. "
            "This occurred because the argument is a file or does not exist. "
            "To resolve this, pass the repository root directory."
        )
    found: list[Violation] = []
    binaries = [b for suffix in BINARY_TWIN_SUFFIX for b in sorted(root.rglob("*" + suffix))]
    for binary in binaries:
        rel = binary.relative_to(root).as_posix()
        twin = binary.with_name(binary.stem + BINARY_TWIN_SUFFIX[binary.suffix])
        if not twin.is_file():
            found.append(Violation("LAB-08", rel, 1, f"missing text twin '{twin.name}'"))
        elif twin.stat().st_mtime < binary.stat().st_mtime:
            found.append(Violation("LAB-08", rel, 1, f"text twin '{twin.name}' is older than the binary"))
    return found


def audit_root_layout(root: Path) -> list[Violation]:
    """
    Root-level folders and files against the Section 8.2 allowlist.

    Parameters
    ----------
    root : Path
        Repository root. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    list[Violation]
        LAB-08 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If root is not a directory.

    Notes
    -----
    Pre-conditions : none beyond types.
    Post-conditions: dotfiles and dot-folders at the root are accepted.
    Complexity     : O(root entries).
    References     : LAB-CODE-001, Section 8.2.
    """
    if not root.is_dir():
        raise ValueError(
            f"[verify_lab_standard.audit_root_layout]: '{root}' is not a directory. "
            "This occurred because the argument is a file or does not exist. "
            "To resolve this, pass the repository root directory."
        )
    found: list[Violation] = []
    for entry in sorted(root.iterdir()):
        if entry.name.startswith("."):
            continue
        if entry.is_dir() and layer_name(entry.name) not in LAYER_OF_DIR:
            found.append(Violation("LAB-08", entry.name, 1, "folder not permitted at the root"))
        permitted_file = entry.name in ROOT_ALLOWED_FILES or entry.suffix in ROOT_ALLOWED_SUFFIXES
        if entry.is_file() and not permitted_file:
            found.append(Violation("LAB-08", entry.name, 1, "file not permitted at the root"))
    return found


def audit_numbered_folders(root: Path) -> list[Violation]:
    """
    Numbered-prefix names and required files for every child of examples/ and experiments/.

    Parameters
    ----------
    root : Path
        Repository root. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    list[Violation]
        LAB-08 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If root is not a directory.

    Notes
    -----
    Pre-conditions : none beyond types.
    Post-conditions: a missing examples/ or experiments/ folder is not a violation.
    Complexity     : O(children).
    References     : LAB-CODE-001, Section 8.3.
    """
    if not root.is_dir():
        raise ValueError(
            f"[verify_lab_standard.audit_numbered_folders]: '{root}' is not a directory. "
            "This occurred because the argument is a file or does not exist. "
            "To resolve this, pass the repository root directory."
        )
    found: list[Violation] = []
    entries = [
        (parent, child, required)
        for parent, required in REQUIRED_FOLDER_FILES.items()
        if root.joinpath(parent).is_dir()
        for child in sorted(root.joinpath(parent).iterdir())
        if child.is_dir()
    ]
    for parent, child, required in entries:
        rel = f"{parent}/{child.name}"
        if not re.match(NUMBERED_FOLDER_RE, child.name):
            found.append(Violation("LAB-08", rel, 1, "folder name is not NN_snake_case_phrase"))
        for file_name in required:
            if not child.joinpath(file_name).is_file():
                found.append(Violation("LAB-08", rel, 1, f"missing required file '{file_name}'"))
    return found


def audit_readmes(root: Path, source_dirs: Sequence[Path]) -> list[Violation]:
    """
    README.md presence and length in every top-level folder and every folder that holds source files.

    Parameters
    ----------
    root : Path
        Repository root. [Unit: ND] [Domain: Scalar] [Range: N/A]
    source_dirs : Sequence[Path]
        Absolute paths of folders in which source files were found. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    list[Violation]
        LAB-08 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If root is not a directory.

    Notes
    -----
    Pre-conditions : source_dirs are under root.
    Post-conditions: each folder is reported at most once.
    Complexity     : O(folders).
    References     : LAB-CODE-001, Section 8.3.
    """
    if not root.is_dir():
        raise ValueError(
            f"[verify_lab_standard.audit_readmes]: '{root}' is not a directory. "
            "This occurred because the argument is a file or does not exist. "
            "To resolve this, pass the repository root directory."
        )
    top_dirs = [d for d in root.iterdir() if d.is_dir() and not d.name.startswith(".")]
    folders = sorted(set(top_dirs) | set(source_dirs) | {root})
    found: list[Violation] = []
    for folder in folders:
        rel = folder.relative_to(root).as_posix() or "."
        readme = folder / "README.md"
        if not readme.is_file():
            found.append(Violation("LAB-08", rel, 1, "folder has no README.md"))
            continue
        line_count = len(readme.read_text(encoding="utf-8", errors="replace").splitlines())
        if folder != root and line_count > MAX_README_LINES_ND:
            text = f"{line_count} lines exceeds {MAX_README_LINES_ND}"
            found.append(Violation("LAB-08", rel + "/README.md", 1, text))
    return found


def audit_results_manifest(root: Path) -> list[Violation]:
    """
    Every file under results/ is listed in results/manifest.json.

    Parameters
    ----------
    root : Path
        Repository root. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    list[Violation]
        LAB-08 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If root is not a directory.

    Notes
    -----
    Pre-conditions : manifest.json maps results-relative paths to SHA-256 strings.
    Post-conditions: hash values are verified by tests/test_results_manifest.py, not here.
    Complexity     : O(result files).
    References     : LAB-CODE-001, Section 8.3.
    """
    if not root.is_dir():
        raise ValueError(
            f"[verify_lab_standard.audit_results_manifest]: '{root}' is not a directory. "
            "This occurred because the argument is a file or does not exist. "
            "To resolve this, pass the repository root directory."
        )
    results = root / "results"
    if not results.is_dir():
        return []
    manifest = results / "manifest.json"
    if not manifest.is_file():
        return [Violation("LAB-08", "results", 1, "results/ has no manifest.json")]
    listed = set(json.loads(manifest.read_text(encoding="utf-8")).keys())
    found: list[Violation] = []
    for item in sorted(results.rglob("*")):
        rel = item.relative_to(results).as_posix()
        if item.is_file() and item.name not in RESULTS_INDEX_FILES and rel not in listed:
            found.append(Violation("LAB-08", "results/" + rel, 1, "result file not listed in manifest.json"))
    return found


# [UNIT: ND] [REF: LAB-CODE-001, Section 13, MATLAB keywords that open a block and count as a branch]
MATLAB_BRANCH_RE: Final[str] = r"^\s*(?:if|elseif|for|parfor|while|case|otherwise|catch)\b"

# [UNIT: ND] [REF: LAB-CODE-001, Section 13, MATLAB keywords that open a nested block]
MATLAB_OPENER_RE: Final[str] = r"^\s*(?:if|for|parfor|while|switch|try|arguments)\b"

# [UNIT: ND] [REF: LAB-CODE-001, Section 7.3, MATLAB calls and statements not permitted in production]
MATLAB_BANNED_RE: Final[str] = r"\b(?:eval|feval|evalin|assignin|evalc)\s*\(|^\s*(?:global|persistent)\b"

# [UNIT: ND] [REF: LAB-CODE-001, Section 6.1, MATLAB numerical bans]
MATLAB_NUMERIC_BAN_RE: Final[str] = r"(?<![\w.])(?:inv|atan)\s*\("

# [UNIT: ND] [REF: LAB-CODE-001, Section 6.1, float equality in MATLAB]
MATLAB_FLOAT_EQ_RE: Final[str] = r"[=~]=\s*-?\d+\.\d+|\d+\.\d+\s*[=~]="

# [UNIT: ND] [REF: LAB-CODE-001, Section 5.1, growing a matrix inside a kernel]
MATLAB_GROWTH_RE: Final[str] = r"\(\s*end\s*\+\s*1\s*\)\s*="

# [UNIT: ND] [REF: LAB-CODE-001, Section 2.3, numeric literal in MATLAB code]
MATLAB_NUMBER_RE: Final[str] = r"(?<![\w.])(\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)(?![\w.])"


def matlab_function_spans(lines: Sequence[str]) -> list[tuple[str, int, int]]:
    """
    Name, start line index, and end line index of every function in one MATLAB file.

    Parameters
    ----------
    lines : Sequence[str]
        Decoded lines. [Unit: lines] [Domain: Scalar] [Range: 1, 1000000]

    Returns
    -------
    list[tuple[str, int, int]]
        (name, start, end) with zero-based start inclusive and end exclusive. [Unit: lines] [Domain: Scalar]

    Raises
    ------
    ValueError
        If lines is empty.

    Notes
    -----
    Pre-conditions : a function runs to the next function keyword or end of file.
    Post-conditions: a script file yields an empty list.
    Complexity     : O(lines).
    References     : LAB-CODE-001, Section 13.
    """
    if len(lines) == 0:
        raise ValueError(
            "[verify_lab_standard.matlab_function_spans]: lines is empty. "
            "This occurred because an empty file reached the MATLAB auditor. "
            "To resolve this, delete the file or give it the Section 4.1 header."
        )
    signature_re = re.compile(r"^\s*function\s+(?:\[?[\w,\s]*\]?\s*=\s*)?(\w+)")
    starts = [(i, signature_re.match(text)) for i, text in enumerate(lines) if re.match(r"^\s*function\b", text)]
    spans: list[tuple[str, int, int]] = []
    for position, (start, match) in enumerate(starts):
        name = match.group(1) if match else "anonymous"
        end = starts[position + 1][0] if position + 1 < len(starts) else len(lines)
        spans.append((name, start, end))
    return spans


def matlab_code_lines(block: Sequence[str]) -> list[str]:
    """
    Code lines of a MATLAB block with strings and comments removed, blanks and comment-only lines dropped.

    Parameters
    ----------
    block : Sequence[str]
        Lines of one function. [Unit: lines] [Domain: Scalar] [Range: 1, 1000000]

    Returns
    -------
    list[str]
        Executable lines with string literals replaced by empty quotes. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    TypeError
        If block is a plain string rather than a sequence of lines.

    Notes
    -----
    Pre-conditions : none beyond types.
    Post-conditions: the %#codegen directive line counts as a comment and is dropped.
    Complexity     : O(characters).
    References     : LAB-CODE-001, Section 7.1.
    """
    if isinstance(block, str):
        raise TypeError(
            "[verify_lab_standard.matlab_code_lines]: block is a single string. "
            "This occurred because the caller passed text instead of lines. "
            "To resolve this, pass text.splitlines()."
        )
    code: list[str] = []
    for text in block:
        without_strings = re.sub(STRING_LITERAL_RE, '""', text)
        without_comment = without_strings.split("%", 1)[0].rstrip()
        if without_comment.strip():
            code.append(without_comment)
    return code


def matlab_shape_metrics(code: Sequence[str]) -> dict[str, int]:
    """
    Executable lines, complexity, nesting depth, and widest boolean condition of one MATLAB function.

    Parameters
    ----------
    code : Sequence[str]
        Output of matlab_code_lines. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    dict[str, int]
        Keys exec, complexity, depth, widest. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    TypeError
        If code is a plain string.

    Notes
    -----
    Pre-conditions : strings and comments were already removed.
    Post-conditions: an end keyword at line start closes one level.
    Complexity     : O(lines).
    References     : LAB-CODE-001, Section 7.1.
    """
    if isinstance(code, str):
        raise TypeError(
            "[verify_lab_standard.matlab_shape_metrics]: code is a single string. "
            "This occurred because the caller passed text instead of lines. "
            "To resolve this, pass the list from matlab_code_lines."
        )
    complexity = 1
    depth = 0
    deepest = 0
    widest = 0
    for text in code:
        operators = len(re.findall(r"&&|\|\|", text))
        complexity += operators + (1 if re.match(MATLAB_BRANCH_RE, text) else 0)
        widest = max(widest, operators + 1 if operators else 0)
        if re.match(MATLAB_OPENER_RE, text):
            depth += 1
            deepest = max(deepest, depth)
        if re.match(r"^\s*end\b", text):
            depth = max(0, depth - 1)
    return {"exec": len(code), "complexity": complexity, "depth": deepest, "widest": widest}


def audit_matlab_shape(path: str, name: str, start: int, code: Sequence[str]) -> list[Violation]:
    """
    Section 7.1 limits for one MATLAB function.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    name : str
        Function name. [Unit: ND] [Domain: Scalar] [Range: N/A]
    start : int
        Zero-based line index of the function keyword. [Unit: lines] [Domain: Scalar] [Range: 0, 1000000]
    code : Sequence[str]
        Output of matlab_code_lines. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    list[Violation]
        LAB-07 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If start is negative.

    Notes
    -----
    Pre-conditions : none beyond types.
    Post-conditions: one violation per exceeded limit.
    Complexity     : O(lines).
    References     : LAB-CODE-001, Section 7.1.
    """
    if start < 0:
        raise ValueError(
            f"[verify_lab_standard.audit_matlab_shape]: start={start} is negative. "
            "This occurred because an invalid span was dispatched. "
            "To resolve this, pass spans from matlab_function_spans."
        )
    m = matlab_shape_metrics(code)
    line = start + 1
    found: list[Violation] = []
    if m["exec"] > MAX_FUNCTION_EXEC_LINES_ND:
        found.append(Violation("LAB-07", path, line, f"{name}: {m['exec']} executable lines"))
    if m["complexity"] > MAX_CYCLOMATIC_COMPLEXITY_ND:
        found.append(Violation("LAB-07", path, line, f"{name}: complexity {m['complexity']}"))
    if m["depth"] > MAX_NESTING_DEPTH_ND:
        found.append(Violation("LAB-07", path, line, f"{name}: nesting depth {m['depth']}"))
    if m["widest"] > MAX_BOOLEAN_CONDITIONS_ND:
        found.append(Violation("LAB-07", path, line, f"{name}: {m['widest']} boolean terms in one condition"))
    return found


def audit_matlab_statements(
    path: str, name: str, start: int, block: Sequence[str], production: bool
) -> list[Violation]:
    """
    Banned calls, numerical bans, float equality, unbounded loops, and kernel growth in one MATLAB function.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    name : str
        Function name. [Unit: ND] [Domain: Scalar] [Range: N/A]
    start : int
        Zero-based line index of the function keyword. [Unit: lines] [Domain: Scalar] [Range: 0, 1000000]
    block : Sequence[str]
        Raw lines of the function. [Unit: lines] [Domain: Scalar] [Range: 1, 1000000]
    production : bool
        True under a production directory. [Unit: ND] [Domain: Flag] [Range: N/A]

    Returns
    -------
    list[Violation]
        LAB-05, LAB-06, LAB-07 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If block is empty.

    Notes
    -----
    Pre-conditions : none beyond types.
    Post-conditions: strings and comments do not produce hits.
    Complexity     : O(lines).
    References     : LAB-CODE-001, Sections 5.1, 6.1, 7.3.
    """
    if len(block) == 0:
        raise ValueError(
            "[verify_lab_standard.audit_matlab_statements]: block is empty. "
            "This occurred because a zero-length function span was dispatched. "
            "To resolve this, pass spans from matlab_function_spans."
        )
    kernel = production and name.startswith(KERNEL_PREFIXES)
    checks = (
        (MATLAB_BANNED_RE, "LAB-07", "eval, feval, evalin, assignin, global, or persistent", production),
        (MATLAB_NUMERIC_BAN_RE, "LAB-06", "inv or atan; use a solver or atan2", True),
        (MATLAB_FLOAT_EQ_RE, "LAB-06", "float compared with == or ~=", True),
        (r"^\s*while\s+(?:true|1)\b", "LAB-05", "unbounded while", True),
        (MATLAB_GROWTH_RE, "LAB-05", "matrix grows inside kernel", kernel),
    )
    found: list[Violation] = []
    for offset, raw in enumerate(block):
        text = re.sub(STRING_LITERAL_RE, '""', raw).split("%", 1)[0]
        for pattern, rule, message, enabled in checks:
            if enabled and re.search(pattern, text):
                found.append(Violation(rule, path, start + offset + 1, f"{name}: {message}"))
    return found


def matlab_error_messages(block: Sequence[str]) -> list[tuple[int, str]]:
    """
    Concatenated message text of every error call in one MATLAB function.

    Parameters
    ----------
    block : Sequence[str]
        Raw lines of the function. [Unit: lines] [Domain: Scalar] [Range: 1, 1000000]

    Returns
    -------
    list[tuple[int, str]]
        (zero-based offset of the error call, joined message string). [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If block is empty.

    Notes
    -----
    Pre-conditions : error calls end at the first line whose parentheses balance.
    Post-conditions: the identifier argument is dropped; all remaining string literals are joined.
    Complexity     : O(lines).
    References     : LAB-CODE-001, Section 10.
    """
    if len(block) == 0:
        raise ValueError(
            "[verify_lab_standard.matlab_error_messages]: block is empty. "
            "This occurred because a zero-length function span was dispatched. "
            "To resolve this, pass spans from matlab_function_spans."
        )
    messages: list[tuple[int, str]] = []
    offset = 0
    while offset < len(block):
        if not re.search(r"\berror\s*\(", block[offset]):
            offset += 1
            continue
        joined = ""
        depth = 0
        end = offset
        while end < len(block):
            joined += block[end].split("...", 1)[0] + " "
            code_only = re.sub(STRING_LITERAL_RE, '""', block[end])
            depth += code_only.count("(") - code_only.count(")")
            end += 1
            if depth <= 0:
                break
        strings = re.findall(r"'((?:[^']|'')*)'", joined)
        text = "".join(strings[1:] if len(strings) > 1 and ":" in strings[0] else strings)
        messages.append((offset, re.sub(r"%[-+ #0]*\d*(?:\.\d+)?[a-zA-Z]", "<val>", text)))
        offset = end
    return messages


def audit_matlab_errors(
    path: str, name: str, start: int, block: Sequence[str], production: bool
) -> list[Violation]:
    """
    Three-sentence messages and guard density for the error calls of one MATLAB function.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    name : str
        Function name. [Unit: ND] [Domain: Scalar] [Range: N/A]
    start : int
        Zero-based line index of the function keyword. [Unit: lines] [Domain: Scalar] [Range: 0, 1000000]
    block : Sequence[str]
        Raw lines of the function. [Unit: lines] [Domain: Scalar] [Range: 1, 1000000]
    production : bool
        True under a production directory. [Unit: ND] [Domain: Flag] [Range: N/A]

    Returns
    -------
    list[Violation]
        LAB-07 and LAB-10 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If block is empty (propagated from matlab_error_messages).

    Notes
    -----
    Pre-conditions : none beyond types.
    Post-conditions: guard density applies to production functions over the line threshold.
    Complexity     : O(lines).
    References     : LAB-CODE-001, Sections 7.2 and 10.
    """
    messages = matlab_error_messages(block)
    found: list[Violation] = []
    for offset, text in messages:
        if not re.match(FAULT_MESSAGE_RE, text, re.S):
            found.append(Violation("LAB-10", path, start + offset + 1, f"{name}: message is not three sentences"))
    exec_count = len(matlab_code_lines(block))
    if production and exec_count > GUARD_LINE_THRESHOLD_ND and len(messages) < MIN_GUARDS_ND:
        text = f"{name}: {len(messages)} guard(s), {MIN_GUARDS_ND} required"
        found.append(Violation("LAB-07", path, start + 1, text))
    return found


def audit_matlab_contract(path: str, name: str, start: int, block: Sequence[str]) -> list[Violation]:
    """
    codegen directive, arguments block, and header sections of one production MATLAB function.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    name : str
        Function name. [Unit: ND] [Domain: Scalar] [Range: N/A]
    start : int
        Zero-based line index of the function keyword. [Unit: lines] [Domain: Scalar] [Range: 0, 1000000]
    block : Sequence[str]
        Raw lines of the function. [Unit: lines] [Domain: Scalar] [Range: 1, 1000000]

    Returns
    -------
    list[Violation]
        LAB-04 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If block is empty.

    Notes
    -----
    Pre-conditions : caller applies this only to production code.
    Post-conditions: a function with no parameters needs no arguments block.
    Complexity     : O(lines).
    References     : LAB-CODE-001, Section 4.2.
    """
    if len(block) == 0:
        raise ValueError(
            "[verify_lab_standard.audit_matlab_contract]: block is empty. "
            "This occurred because a zero-length function span was dispatched. "
            "To resolve this, pass spans from matlab_function_spans."
        )
    text = "\n".join(block)
    line = start + 1
    has_params = re.search(r"\(\s*\w", block[0]) is not None
    codegen_ok = len(block) >= 2 and "%#codegen" in block[1]
    arguments_ok = re.search(r"^\s*arguments\b", text, re.M) is not None
    tags_ok = "[Unit:" in text and "[Domain:" in text
    missing = [sec for sec in NUMPYDOC_SECTIONS if not re.search(r"^\s*%\s*" + sec + r"\b", text, re.M)]
    found = [Violation("LAB-04", path, line, f"{name}: header lacks {sec}") for sec in missing]
    if not codegen_ok:
        found.append(Violation("LAB-04", path, line, f"{name}: %#codegen must follow the function line"))
    if has_params and not arguments_ok:
        found.append(Violation("LAB-04", path, line, f"{name}: no arguments block"))
    if has_params and not tags_ok:
        found.append(Violation("LAB-04", path, line, f"{name}: parameters lack [Unit:] and [Domain:]"))
    return found


def audit_matlab_literals(path: str, name: str, start: int, block: Sequence[str]) -> list[Violation]:
    """
    Inline numeric literals outside the permitted set in one production MATLAB function.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    name : str
        Function name. [Unit: ND] [Domain: Scalar] [Range: N/A]
    start : int
        Zero-based line index of the function keyword. [Unit: lines] [Domain: Scalar] [Range: 0, 1000000]
    block : Sequence[str]
        Raw lines of the function. [Unit: lines] [Domain: Scalar] [Range: 1, 1000000]

    Returns
    -------
    list[Violation]
        LAB-02 violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If block is empty.

    Notes
    -----
    Pre-conditions : caller applies this only to production code.
    Post-conditions: lines inside the arguments block and constant lines cited on the line above are skipped.
    Complexity     : O(characters).
    References     : LAB-CODE-001, Section 2.3.
    """
    if len(block) == 0:
        raise ValueError(
            "[verify_lab_standard.audit_matlab_literals]: block is empty. "
            "This occurred because a zero-length function span was dispatched. "
            "To resolve this, pass spans from matlab_function_spans."
        )
    found: list[Violation] = []
    in_arguments = False
    for offset, raw in enumerate(block):
        text = re.sub(STRING_LITERAL_RE, '""', raw).split("%", 1)[0]
        if re.match(r"^\s*arguments\b", text):
            in_arguments = True
        if re.match(r"^\s*end\b", text):
            in_arguments = False
        if in_arguments or line_cited(block, offset):
            continue
        literals = [lit for lit in re.findall(MATLAB_NUMBER_RE, text) if float(lit) not in PERMITTED_FLOAT_LITERALS]
        for literal in literals:
            found.append(Violation("LAB-02", path, start + offset + 1, f"{name}: inline literal {literal}"))
    return found


def line_cited(block: Sequence[str], offset: int) -> bool:
    """
    Whether the line above a given offset carries a [UNIT:] [REF:] citation.

    Parameters
    ----------
    block : Sequence[str]
        Raw lines. [Unit: lines] [Domain: Scalar] [Range: 1, 1000000]
    offset : int
        Zero-based index of the line under inspection. [Unit: lines] [Domain: Scalar] [Range: 0, 1000000]

    Returns
    -------
    bool
        True when offset > 0 and the previous line has both tags. [Unit: ND] [Domain: Flag]

    Raises
    ------
    ValueError
        If offset is negative.

    Notes
    -----
    Pre-conditions : offset < len(block).
    Post-conditions: the first line of a block is never cited.
    Complexity     : O(1).
    References     : LAB-CODE-001, Section 2.2.
    """
    if offset < 0:
        raise ValueError(
            f"[verify_lab_standard.line_cited]: offset={offset} is negative. "
            "This occurred because an invalid line index was dispatched. "
            "To resolve this, pass a zero-based index into block."
        )
    previous = block[offset - 1] if offset > 0 else ""
    return "[UNIT:" in previous and "[REF:" in previous


def audit_matlab_module(path: str, lines: Sequence[str], production: bool) -> list[Violation]:
    """
    Structural checks for one MATLAB file: one function per production file, then every function audit.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    lines : Sequence[str]
        Decoded lines. [Unit: lines] [Domain: Scalar] [Range: 1, 1000000]
    production : bool
        True under a production directory. [Unit: ND] [Domain: Flag] [Range: N/A]

    Returns
    -------
    list[Violation]
        All MATLAB structural violations. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If lines is empty (propagated).

    Notes
    -----
    Pre-conditions : the file is MATLAB, not Wolfram package text.
    Post-conditions: classdef files are audited function by function like any other.
    Complexity     : O(lines * audits).
    References     : LAB-CODE-001, Section 13.
    """
    spans = matlab_function_spans(lines)
    found: list[Violation] = []
    if production and len(spans) > 1:
        for name, start, _ in spans[1:]:
            found.append(Violation("LAB-01", path, start + 1, f"local function '{name}' in a production file"))
    for name, start, end in spans:
        block = lines[start:end]
        found.extend(audit_matlab_shape(path, name, start, matlab_code_lines(block)))
        found.extend(audit_matlab_statements(path, name, start, block, production))
        found.extend(audit_matlab_errors(path, name, start, block, production))
        if production:
            found.extend(audit_matlab_contract(path, name, start, block))
            found.extend(audit_matlab_literals(path, name, start, block))
    return found


def audit_python_source(path: str, text: str, lines: Sequence[str], layer: int) -> list[Violation]:
    """
    Python structural audit that turns a parse failure into a violation instead of stopping the run.

    Parameters
    ----------
    path : str
        Repository-relative path. [Unit: ND] [Domain: Scalar] [Range: N/A]
    text : str
        Decoded source without a byte-order mark. [Unit: ND] [Domain: Scalar] [Range: N/A]
    lines : Sequence[str]
        Decoded lines. [Unit: lines] [Domain: Scalar] [Range: 1, 1000000]
    layer : int
        Layer index. [Unit: ND] [Domain: Scalar] [Range: 0, 5]

    Returns
    -------
    list[Violation]
        Structural violations, or one LAB-09 violation when the file does not parse. [Unit: ND] [Domain: Scalar]

    Raises
    ------
    ValueError
        If path is empty.

    Notes
    -----
    Pre-conditions : none beyond types.
    Post-conditions: never raises SyntaxError to the caller.
    Complexity     : O(nodes).
    References     : LAB-CODE-001, Section 13.
    """
    if not path:
        raise ValueError(
            "[verify_lab_standard.audit_python_source]: path is empty. "
            "This occurred because the caller lost the file path. "
            "To resolve this, pass the repository-relative path."
        )
    try:
        return audit_python_module(path, text, lines, layer)
    except SyntaxError as error:
        return [Violation("LAB-09", path, error.lineno or 1, f"file does not parse: {error.msg}")]


def audit_repository(root: Path) -> int:
    """
    Walk the repository, audit every source file, print the report, and return the exit status.

    Parameters
    ----------
    root : Path
        Repository root. [Unit: ND] [Domain: Scalar] [Range: N/A]

    Returns
    -------
    int
        0 when no violation was found, 1 otherwise. [Unit: ND] [Domain: Flag]

    Raises
    ------
    ValueError
        If root is not a directory.

    Notes
    -----
    Pre-conditions : root follows Section 8.1.
    Post-conditions: one report line per violation, sorted by path, line, rule.
    Complexity     : O(total source size).
    References     : LAB-CODE-001, Section 13.
    """
    if not root.is_dir():
        raise ValueError(
            f"[verify_lab_standard.audit_repository]: '{root}' is not a directory. "
            "This occurred because the argument is a file or does not exist. "
            "To resolve this, pass the repository root directory."
        )
    root = root.resolve()
    exemptions = load_token_exemptions(root)
    found = audit_root_layout(root) + audit_numbered_folders(root) + audit_results_manifest(root)
    found.extend(audit_binary_twins(root))
    source_dirs: list[Path] = []
    audited = 0
    for dir_path, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "__pycache__")
        relative = Path(dir_path).relative_to(root)
        for banned in BANNED_DIR_NAMES.intersection(relative.parts):
            found.append(Violation("LAB-08", relative.as_posix(), 1, f"banned directory name '{banned}'"))
        for file_name in sorted(files):
            file_path = Path(dir_path) / file_name
            if file_path.suffix in SOURCE_SUFFIXES:
                found.extend(audit_file(root, file_path, exemptions))
                source_dirs.append(file_path.parent)
                audited += 1
    found.extend(audit_readmes(root, source_dirs))
    print(f"LAB-CODE-001 verifier: {audited} files, {len(found)} violations")
    for item in sorted(found, key=lambda v: (v.path, v.line, v.rule)):
        print(f"[{item.rule}] {item.path}:{item.line}: {item.text}")
    return 0 if not found else 1


if __name__ == "__main__":
    sys.exit(audit_repository(Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd()))
