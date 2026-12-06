"""Terminal output parser — detects Claude Code UI elements in pane text.

Parses captured tmux pane content to detect:
  - Interactive UIs (AskUserQuestion, ExitPlanMode, Permission Prompt,
    RestoreCheckpoint) via regex-based UIPattern matching with top/bottom
    delimiters.
  - Status line (spinner characters + working text) by scanning from bottom up.

All Claude Code text patterns live here. To support a new UI type or
a changed Claude Code version, edit UI_PATTERNS / STATUS_SPINNERS.

Key functions: is_interactive_ui(), extract_interactive_content(),
parse_status_line(), strip_pane_chrome(), extract_bash_output().
"""

import re
from dataclasses import dataclass


@dataclass
class InteractiveUIContent:
    """Content extracted from an interactive UI."""

    content: str  # The extracted display content
    name: str = ""  # Pattern name that matched (e.g. "AskUserQuestion")


# Local patch: reading an AskUserQuestion screen well enough to type an answer into it
@dataclass
class QuestionScreen:
    """Where things are on an AskUserQuestion screen (line numbers within its content).

    ``free_line`` is the row that takes typed text ("Type something."): the last
    numbered row before the separator above "Chat about this".  ``cursor_line`` is the
    row the ❯ is on, wherever that is.  On the page that reviews the answers there is
    no such row and ``review`` is set.
    """

    review: bool = False
    multi: bool = False
    cursor_line: int | None = None
    free_line: int | None = None
    free_label: str = ""  # what the row shows: the placeholder, or text already typed
    answered: int = 0  # questions already answered (☒ on the tab line)

    @property
    def free_is_empty(self) -> bool:
        return self.free_label.rstrip(".").strip() == "Type something"


_Q_ROW = re.compile(r"^\s*(❯)?\s*(\d+)\.\s+(\[[ ✔xX]\]\s+)?(.*)$")
_Q_SEPARATOR = re.compile(r"^\s*[─━]{3,}\s*$")  # shortened by extraction


def parse_question_screen(content: str) -> QuestionScreen | None:
    """Read an AskUserQuestion screen; None when its layout is not the known one.

    Callers must not type into a screen this returns None for: with the cursor on an
    option, letters are ignored, a digit picks that option and Enter picks the
    highlighted one, so text sent blindly answers the question with something else.
    """
    lines = content.split("\n")
    screen = QuestionScreen(answered=lines[0].count("☒") if lines else 0)
    if any(
        "Review your answers" in ln or "Ready to submit your answers" in ln
        for ln in lines
    ):
        screen.review = True
        return screen
    rows: list[tuple[int, int, str, bool]] = []  # line, number, label, has checkbox
    separator: int | None = None
    chat: tuple[int, int] | None = None
    for i, line in enumerate(lines):
        if line.lstrip().startswith("❯"):
            screen.cursor_line = i
        if _Q_SEPARATOR.match(line):
            if rows and separator is None:
                separator = i
            continue
        m = _Q_ROW.match(line)
        if not m:
            continue
        if separator is None:
            # an answered row carries a trailing ✔
            label = m.group(4).strip().removesuffix("✔").strip()
            rows.append((i, int(m.group(2)), label, bool(m.group(3))))
        elif chat is None and "Chat about this" in m.group(4):
            chat = (i, int(m.group(2)))
    # The known layout: options numbered from 1, then the row for typed text, a
    # separator, and "Chat about this" carrying the next number
    if len(rows) < 2 or separator is None or chat is None:
        return None
    if [n for _, n, _, _ in rows] != list(range(1, len(rows) + 1)):
        return None
    if chat[1] != len(rows) + 1 or screen.cursor_line is None:
        return None
    screen.free_line, _, screen.free_label, screen.multi = rows[-1]
    return screen


@dataclass(frozen=True)
class UIPattern:
    """A text-marker pair that delimits an interactive UI region.

    Extraction scans lines top-down: the first line matching any `top` pattern
    marks the start, the first subsequent line matching any `bottom` pattern
    marks the end.  Both boundary lines are included in the extracted content.

    ``top`` and ``bottom`` are tuples of compiled regexes — any single match
    is sufficient.  This accommodates wording changes across Claude Code
    versions (e.g. a reworded confirmation prompt).
    """

    name: str  # Descriptive label (not used programmatically)
    top: tuple[re.Pattern[str], ...]
    bottom: tuple[re.Pattern[str], ...]
    min_gap: int = 2  # minimum lines between top and bottom (inclusive)
    # Local patch: full-screen views need blanks and the logo dropped, and a line saying what to do
    compact: bool = False
    hint: str = ""
    # Local patch: the region must end the screen (a dialog's last frame stays visible
    # after Claude Code quits, with the shell prompt below it)
    at_end: bool = False


# ── UI pattern definitions (order matters — first match wins) ────────────

UI_PATTERNS: list[UIPattern] = [
    UIPattern(
        # Local patch: first start in a new folder. Comes before the menu patterns below;
        # the default choice is "No, exit", so a forwarded message would close Claude Code
        name="TrustDialog",
        top=(re.compile(r"^\s*Accessing workspace:\s*$"),),
        bottom=(re.compile(r"^\s*Enter to confirm"),),
        compact=True,
        hint="🔐 Claude Code needs your OK before it can work in this folder.",
        at_end=True,
    ),
    UIPattern(
        name="ExitPlanMode",
        top=(
            re.compile(r"^\s*Would you like to proceed\?"),
            # v2.1.29+: longer prefix that may wrap across lines
            re.compile(r"^\s*Claude has written up a plan"),
        ),
        bottom=(
            re.compile(r"^\s*ctrl-g to edit in "),
            re.compile(r"^\s*Esc to (cancel|exit)"),
        ),
    ),
    UIPattern(
        name="AskUserQuestion",
        top=(re.compile(r"^\s*←\s+[☐✔☒]"),),  # Multi-tab: no bottom needed
        bottom=(),
        min_gap=1,
    ),
    UIPattern(
        name="AskUserQuestion",
        top=(re.compile(r"^\s*[☐✔☒]"),),  # Single-tab: bottom required
        bottom=(re.compile(r"^\s*Enter to select"),),
        min_gap=1,
    ),
    UIPattern(
        name="PermissionPrompt",
        top=(
            re.compile(r"^\s*Do you want to proceed\?"),
            re.compile(r"^\s*Do you want to make this edit"),
            re.compile(r"^\s*Do you want to create \S"),
            re.compile(r"^\s*Do you want to delete \S"),
        ),
        bottom=(re.compile(r"^\s*Esc to cancel"),),
    ),
    UIPattern(
        # Permission menu with numbered choices (no "Esc to cancel" line)
        name="PermissionPrompt",
        top=(re.compile(r"^\s*❯\s*1\.\s*Yes"),),
        bottom=(),
        min_gap=2,
    ),
    UIPattern(
        # Bash command approval
        name="BashApproval",
        top=(
            re.compile(r"^\s*Bash command\s*$"),
            re.compile(r"^\s*This command requires approval"),
        ),
        bottom=(re.compile(r"^\s*Esc to cancel"),),
    ),
    UIPattern(
        name="RestoreCheckpoint",
        top=(re.compile(r"^\s*Restore the code"),),
        bottom=(re.compile(r"^\s*Enter to continue"),),
    ),
    UIPattern(
        name="Settings",
        top=(
            re.compile(r"^\s*Settings:.*tab to cycle"),
            re.compile(r"^\s*Select model"),
        ),
        bottom=(
            re.compile(r"Esc to cancel"),
            re.compile(r"Esc to exit"),
            re.compile(r"Enter to confirm"),
            re.compile(r"^\s*Type to filter"),
        ),
    ),
    UIPattern(
        # Local patch: /exit in a session hosted by the background daemon lands here instead of
        # quitting; plain text sent now would start a new session
        name="AgentView",
        top=(
            re.compile(r"New sessions:"),
            re.compile(r"\d+ awaiting input\s*·\s*\d+ working"),
        ),
        bottom=(
            re.compile(r"ctrl\+x to delete"),
            re.compile(r"\? for shortcuts"),
        ),
        compact=True,
        hint=(
            "⚠️ Claude Code has not quit: this is its session list. "
            "Tap ▶ to open a session, or send /exit again to get to the shell. "
            "Plain text here starts a new session."
        ),
    ),
]


# ── Post-processing ──────────────────────────────────────────────────────

_RE_LONG_DASH = re.compile(r"^─{5,}$")


def _shorten_separators(text: str) -> str:
    """Replace lines of 5+ ─ characters with exactly ─────."""
    return "\n".join(
        "─────" if _RE_LONG_DASH.match(line) else line for line in text.split("\n")
    )


_RE_LOGO_PREFIX = re.compile(r"^[\s▐▛▜▝▘▗▖▌█▀▄]+")
_COMPACT_MAX_CHARS = 3800  # Telegram rejects messages over 4096


def _compact(text: str, hint: str) -> str:
    """Drop blank lines and the logo, keeping the head and footer when too long."""
    lines = [_RE_LOGO_PREFIX.sub("", line).rstrip() for line in text.split("\n")]
    lines = [line for line in lines if line]
    footer = lines[-3:]
    room = _COMPACT_MAX_CHARS - len(hint) - sum(len(line) + 1 for line in footer)
    head: list[str] = []
    for line in lines[:-3]:
        room -= len(line) + 1
        if room < 2:
            head.append("…")
            break
        head.append(line)
    return "\n".join(([hint] if hint else []) + head + footer)


# ── Core extraction ──────────────────────────────────────────────────────


def _try_extract(lines: list[str], pattern: UIPattern) -> InteractiveUIContent | None:
    """Try to extract content matching a single UI pattern.

    When ``pattern.bottom`` is empty, the region extends from the top marker
    to the last non-empty line (used for multi-tab AskUserQuestion where the
    bottom delimiter varies by tab).
    """
    top_idx: int | None = None
    bottom_idx: int | None = None

    # Frames left by earlier runs can sit above the live one: only the last counts
    first = 0
    if pattern.at_end:
        matches = [
            i
            for i, line in enumerate(lines)
            if any(p.search(line) for p in pattern.top)
        ]
        first = matches[-1] if matches else 0

    for i, line in enumerate(lines[first:], first):
        if top_idx is None:
            if any(p.search(line) for p in pattern.top):
                top_idx = i
        elif pattern.bottom and any(p.search(line) for p in pattern.bottom):
            bottom_idx = i
            break

    if top_idx is None:
        return None

    # No bottom patterns → use last non-empty line as boundary
    if not pattern.bottom:
        for i in range(len(lines) - 1, top_idx, -1):
            if lines[i].strip():
                bottom_idx = i
                break

    if bottom_idx is None or bottom_idx - top_idx < pattern.min_gap:
        return None
    if pattern.at_end and any(line.strip() for line in lines[bottom_idx + 1 :]):
        return None

    content = "\n".join(lines[top_idx : bottom_idx + 1]).rstrip()
    if pattern.compact:
        content = _compact(content, pattern.hint)
    return InteractiveUIContent(content=_shorten_separators(content), name=pattern.name)


# ── Public API ───────────────────────────────────────────────────────────


def extract_interactive_content(pane_text: str) -> InteractiveUIContent | None:
    """Extract content from an interactive UI in terminal output.

    Tries each UI pattern in declaration order; first match wins.
    Returns None if no recognizable interactive UI is found.
    """
    if not pane_text:
        return None

    lines = pane_text.strip().split("\n")
    for pattern in UI_PATTERNS:
        result = _try_extract(lines, pattern)
        if result:
            return result
    return None


def is_interactive_ui(pane_text: str) -> bool:
    """Check if terminal currently shows an interactive UI."""
    return extract_interactive_content(pane_text) is not None


# ── Status line parsing ─────────────────────────────────────────────────

# Spinner characters Claude Code uses in its status line
STATUS_SPINNERS = frozenset(["·", "✻", "✽", "✶", "✳", "✢"])


_HINT_LINE_STARTS = "⏵⏸?"

# A named session's title sits in the input box's top border:
# "──────── 7.1.0 release ─"
_RE_LABELED_SEPARATOR = re.compile(r"─{10,} .+ ─+")


def is_chrome_separator(line: str) -> bool:
    """Whether a pane line is an edge of Claude Code's input box.

    The edge is a full row of ``─``, or, for a named session (Claude Code
    2.1.337+), a row of ``─`` with the session name set into its right end.
    """
    stripped = line.strip()
    if len(stripped) < 20:
        return False
    return all(c == "─" for c in stripped) or bool(
        _RE_LABELED_SEPARATOR.fullmatch(stripped)
    )


def parse_status_line(pane_text: str) -> str | None:
    """Extract the Claude Code status line from terminal output.

    The status line (spinner + working text) appears immediately above
    the chrome separator (a full line of ``─`` characters).  We locate
    the separator first, then check the line just above it — this avoids
    false positives from ``·`` bullets in Claude's regular output.

    Returns the text after the spinner, or None if no status line found.
    """
    if not pane_text:
        return None

    lines = pane_text.split("\n")

    # Find the chrome separator: topmost ──── line in the last 10 lines
    chrome_idx: int | None = None
    search_start = max(0, len(lines) - 10)
    for i in range(search_start, len(lines)):
        if is_chrome_separator(lines[i]):
            chrome_idx = i
            break

    if chrome_idx is None:
        return None  # No chrome visible — can't determine status

    # Check lines just above the separator (skip blanks, up to 4 lines)
    for i in range(chrome_idx - 1, max(chrome_idx - 5, -1), -1):
        line = lines[i].strip()
        if not line:
            continue
        if line[0] in STATUS_SPINNERS:
            return line[1:].strip()
        # First non-empty line above separator isn't a spinner → no status
        return None
    return None


def parse_custom_statusline(pane_text: str) -> str | None:
    """Extract the user's own statusLine from below the input box.

    Below the box's lower separator Claude Code draws the statusLine, if one is
    configured, and then one hint line ("⏵⏵ auto mode on ...", "? for shortcuts").
    With no statusLine the hint is alone there, so one line means nothing to show.

    Returns the statusLine (one line per row), or None if there is none.
    """
    lines = pane_text.rstrip().split("\n")[-10:]
    separators = [i for i, line in enumerate(lines) if is_chrome_separator(line)]
    if len(separators) < 2:  # Both edges of the input box must be on screen
        return None
    below = [line.strip() for line in lines[separators[-1] + 1 :] if line.strip()]
    if not below or below[-1][0] not in _HINT_LINE_STARTS:
        return None  # Not the live input box, e.g. a shell prompt under an old frame
    custom = [line for line in below[:-1] if line[0] not in _HINT_LINE_STARTS]
    return "\n".join(custom) or None


# ── Pane chrome stripping & bash output extraction ─────────────────────


def strip_pane_chrome(lines: list[str]) -> list[str]:
    """Strip Claude Code's bottom chrome (prompt area + status bar).

    The bottom of the pane looks like::

        ────────────────────────  (separator)
        ❯                        (prompt)
        ────────────────────────  (separator)
          [Opus 4.6] Context: 34%
          ⏵⏵ bypass permissions…

    This function finds the topmost ``────`` separator in the last 10 lines
    and strips everything from there down.
    """
    search_start = max(0, len(lines) - 10)
    for i in range(search_start, len(lines)):
        if is_chrome_separator(lines[i]):
            return lines[:i]
    return lines


def extract_bash_output(pane_text: str, command: str) -> str | None:
    """Extract ``!`` command output from a captured tmux pane.

    Searches from the bottom for the ``! <command>`` echo line, then
    returns that line and everything below it (including the ``⎿`` output).
    Returns *None* if the command echo wasn't found.
    """
    lines = strip_pane_chrome(pane_text.splitlines())

    # Find the last "! <command>" echo line (search from bottom).
    # Match on the first 10 chars of the command in case the line is truncated.
    cmd_idx: int | None = None
    match_prefix = command[:10]
    for i in range(len(lines) - 1, -1, -1):
        stripped = lines[i].strip()
        if stripped.startswith(f"! {match_prefix}") or stripped.startswith(
            f"!{match_prefix}"
        ):
            cmd_idx = i
            break

    if cmd_idx is None:
        return None

    # Include the command echo line and everything after it
    raw_output = lines[cmd_idx:]

    # Strip trailing empty lines
    while raw_output and not raw_output[-1].strip():
        raw_output.pop()

    if not raw_output:
        return None

    return "\n".join(raw_output).strip()


# ── Usage modal parsing ──────────────────────────────────────────────────────────


@dataclass
class UsageInfo:
    """Parsed output from Claude Code's /usage modal."""

    raw_text: str  # Full captured pane text
    parsed_lines: list[str]  # Cleaned content lines from the modal


def parse_usage_output(pane_text: str) -> UsageInfo | None:
    """Extract usage information from Claude Code's /usage settings tab.

    The /usage modal shows a Settings overlay with a "Usage" tab containing
    progress bars and reset times.  This parser looks for the Settings header
    line, then collects all content until "Esc to cancel".

    Returns UsageInfo with cleaned lines, or None if not detected.
    """
    if not pane_text:
        return None

    lines = pane_text.strip().split("\n")

    # Find the Settings header that indicates we're in the usage modal
    start_idx: int | None = None
    end_idx: int | None = None

    for i, line in enumerate(lines):
        stripped = line.strip()
        if start_idx is None:
            # The usage tab header line
            if "Settings:" in stripped and "Usage" in stripped:
                start_idx = i + 1  # skip the header itself
        else:
            if stripped.startswith("Esc to"):
                end_idx = i
                break

    if start_idx is None:
        return None
    if end_idx is None:
        end_idx = len(lines)

    # Collect content lines, stripping progress bar characters and whitespace
    cleaned: list[str] = []
    for line in lines[start_idx:end_idx]:
        # Strip the line but preserve meaningful content
        stripped = line.strip()
        if not stripped:
            continue
        # Remove progress bar block characters but keep the rest
        # Progress bars are like: █████▋   38% used
        # Strip leading block chars, keep the percentage
        stripped = re.sub(r"^[\u2580-\u259f\s]+", "", stripped).strip()
        if stripped:
            cleaned.append(stripped)

    if cleaned:
        return UsageInfo(raw_text=pane_text, parsed_lines=cleaned)

    return None
