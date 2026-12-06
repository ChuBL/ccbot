"""Tests for terminal_parser — regex-based detection of Claude Code UI elements."""

import pytest

from ccbot.terminal_parser import (
    extract_bash_output,
    extract_interactive_content,
    is_chrome_separator,
    is_interactive_ui,
    parse_custom_statusline,
    parse_status_line,
    strip_pane_chrome,
)

# ── parse_status_line ────────────────────────────────────────────────────


class TestParseStatusLine:
    @pytest.mark.parametrize(
        ("spinner", "rest", "expected"),
        [
            ("·", "Working on task", "Working on task"),
            ("✻", "  Reading file  ", "Reading file"),
            ("✽", "Thinking deeply", "Thinking deeply"),
            ("✶", "Analyzing code", "Analyzing code"),
            ("✳", "Processing input", "Processing input"),
            ("✢", "Building project", "Building project"),
        ],
    )
    def test_spinner_chars(self, spinner: str, rest: str, expected: str, chrome: str):
        pane = f"some output\n{spinner}{rest}\n{chrome}"
        assert parse_status_line(pane) == expected

    @pytest.mark.parametrize(
        "pane",
        [
            pytest.param("just normal text\nno spinners here\n", id="no_spinner"),
            pytest.param("", id="empty"),
        ],
    )
    def test_returns_none(self, pane: str):
        assert parse_status_line(pane) is None

    def test_no_chrome_returns_none(self):
        """Without chrome separator, status can't be determined."""
        pane = "output\n✻ Doing work\nno chrome here\n"
        assert parse_status_line(pane) is None

    def test_blank_line_between_status_and_chrome(self, chrome: str):
        """Status line with blank lines before separator."""
        pane = f"output\n✻ Doing work\n\n{chrome}"
        assert parse_status_line(pane) == "Doing work"

    def test_idle_no_status(self, chrome: str):
        """Idle pane (no status line above chrome) returns None."""
        pane = f"some output\n● Tool result\n{chrome}"
        assert parse_status_line(pane) is None

    def test_false_positive_bullet(self, chrome: str):
        """· in regular output must NOT be detected as status."""
        pane = f"· bullet point one\n· bullet point two\nsome result\n{chrome}"
        assert parse_status_line(pane) is None

    def test_uses_fixture(self, sample_pane_status_line: str):
        assert parse_status_line(sample_pane_status_line) == "Reading file src/main.py"


# ── extract_interactive_content ──────────────────────────────────────────


class TestExtractInteractiveContent:
    def test_exit_plan_mode(self, sample_pane_exit_plan: str):
        result = extract_interactive_content(sample_pane_exit_plan)
        assert result is not None
        assert result.name == "ExitPlanMode"
        assert "Would you like to proceed?" in result.content
        assert "ctrl-g to edit in" in result.content

    def test_exit_plan_mode_variant(self):
        pane = (
            "  Claude has written up a plan\n  ─────\n  Details here\n  Esc to cancel\n"
        )
        result = extract_interactive_content(pane)
        assert result is not None
        assert result.name == "ExitPlanMode"
        assert "Claude has written up a plan" in result.content

    def test_ask_user_multi_tab(self, sample_pane_ask_user_multi_tab: str):
        result = extract_interactive_content(sample_pane_ask_user_multi_tab)
        assert result is not None
        assert result.name == "AskUserQuestion"
        assert "←" in result.content

    def test_ask_user_single_tab(self, sample_pane_ask_user_single_tab: str):
        result = extract_interactive_content(sample_pane_ask_user_single_tab)
        assert result is not None
        assert result.name == "AskUserQuestion"
        assert "Enter to select" in result.content

    def test_permission_prompt(self, sample_pane_permission: str):
        result = extract_interactive_content(sample_pane_permission)
        assert result is not None
        assert result.name == "PermissionPrompt"
        assert "Do you want to proceed?" in result.content

    def test_restore_checkpoint(self):
        pane = (
            "  Restore the code to a previous state?\n"
            "  ─────\n"
            "  Some details\n"
            "  Enter to continue\n"
        )
        result = extract_interactive_content(pane)
        assert result is not None
        assert result.name == "RestoreCheckpoint"
        assert "Restore the code" in result.content

    def test_settings(self):
        pane = "  Settings: press tab to cycle\n  ─────\n  Option 1\n  Esc to cancel\n"
        result = extract_interactive_content(pane)
        assert result is not None
        assert result.name == "Settings"
        assert "Settings:" in result.content

    def test_settings_model_picker(self, sample_pane_settings: str):
        result = extract_interactive_content(sample_pane_settings)
        assert result is not None
        assert result.name == "Settings"
        assert "Select model" in result.content
        assert "Sonnet" in result.content
        assert "Enter to confirm" in result.content

    def test_settings_esc_to_cancel_bottom(self):
        pane = (
            "  Settings: press tab to cycle\n"
            "  ─────\n"
            "  Model\n"
            "  ─────\n"
            "  ● claude-sonnet-4-20250514\n"
            "  ○ claude-opus-4-20250514\n"
            "  Esc to cancel\n"
        )
        result = extract_interactive_content(pane)
        assert result is not None
        assert result.name == "Settings"
        assert "Esc to cancel" in result.content

    def test_settings_esc_to_exit_bottom(self):
        pane = (
            "  Settings: press tab to cycle\n"
            "  ─────\n"
            "  Model\n"
            "  ─────\n"
            "  ● Default (Opus 4.6)\n"
            "  ○ claude-sonnet-4-20250514\n"
            "\n"
            "  Enter to confirm · Esc to exit\n"
        )
        result = extract_interactive_content(pane)
        assert result is not None
        assert result.name == "Settings"
        assert "Enter to confirm" in result.content

    @pytest.mark.parametrize(
        "pane",
        [
            pytest.param("$ echo hello\nhello\n$\n", id="no_ui"),
            pytest.param("", id="empty"),
        ],
    )
    def test_returns_none(self, pane: str):
        assert extract_interactive_content(pane) is None

    def test_min_gap_too_small_returns_none(self):
        pane = "  Do you want to proceed?\n  Esc to cancel\n"
        assert extract_interactive_content(pane) is None


# ── is_interactive_ui ────────────────────────────────────────────────────


class TestIsInteractiveUI:
    def test_true_when_ui_present(self, sample_pane_exit_plan: str):
        assert is_interactive_ui(sample_pane_exit_plan) is True

    def test_false_when_no_ui(self, sample_pane_no_ui: str):
        assert is_interactive_ui(sample_pane_no_ui) is False

    def test_settings_is_interactive(self, sample_pane_settings: str):
        assert is_interactive_ui(sample_pane_settings) is True

    def test_false_for_empty_string(self):
        assert is_interactive_ui("") is False


# ── strip_pane_chrome ───────────────────────────────────────────────────


class TestStripPaneChrome:
    def test_strips_from_separator(self):
        lines = [
            "some output",
            "more output",
            "─" * 30,
            "❯",
            "─" * 30,
            "  [Opus 4.6] Context: 34%",
        ]
        assert strip_pane_chrome(lines) == ["some output", "more output"]

    def test_no_separator_returns_all(self):
        lines = ["line 1", "line 2", "line 3"]
        assert strip_pane_chrome(lines) == lines

    def test_short_separator_not_triggered(self):
        lines = ["output", "─" * 10, "more output"]
        assert strip_pane_chrome(lines) == lines

    def test_only_searches_last_10_lines(self):
        # Separator at line 0 with 15 lines total — outside the last-10 window
        lines = ["─" * 30] + [f"line {i}" for i in range(14)]
        assert strip_pane_chrome(lines) == lines


# ── extract_bash_output ─────────────────────────────────────────────────


class TestExtractBashOutput:
    def test_extracts_command_output(self):
        pane = "some context\n! echo hello\n⎿ hello\n"
        result = extract_bash_output(pane, "echo hello")
        assert result is not None
        assert "! echo hello" in result
        assert "hello" in result

    def test_command_not_found_returns_none(self):
        pane = "some context\njust normal output\n"
        assert extract_bash_output(pane, "echo hello") is None

    def test_chrome_stripped(self):
        pane = (
            "some context\n"
            "! ls\n"
            "⎿ file.txt\n"
            + "─" * 30
            + "\n"
            + "❯\n"
            + "─" * 30
            + "\n"
            + "  [Opus 4.6] Context: 34%\n"
        )
        result = extract_bash_output(pane, "ls")
        assert result is not None
        assert "file.txt" in result
        assert "Opus" not in result

    def test_prefix_match_long_command(self):
        pane = "! long_comma…\n⎿ output\n"
        result = extract_bash_output(pane, "long_command_that_gets_truncated")
        assert result is not None
        assert "output" in result

    def test_trailing_blank_lines_stripped(self):
        pane = "! echo hi\n⎿ hi\n\n\n"
        result = extract_bash_output(pane, "echo hi")
        assert result is not None
        assert not result.endswith("\n")


class TestTrustDialog:
    DIALOG = (
        " Accessing workspace:\n\n /work/app\n\n Quick safety check: Is this a project\n\n"
        " ❯ No, exit\n   Yes, I trust this folder\n\n Enter to confirm · Esc to cancel\n"
    )

    def test_detected(self) -> None:
        result = extract_interactive_content(self.DIALOG)
        assert result is not None
        assert result.name == "TrustDialog"
        assert "❯ No, exit" in result.content

    def test_live_dialog_below_a_frame_left_by_an_earlier_run(self) -> None:
        pane = self.DIALOG + "user@host ➜ app claude\n" + self.DIALOG
        result = extract_interactive_content(pane)
        assert result is not None
        assert result.name == "TrustDialog"
        assert "user@host" not in result.content

    def test_two_old_frames_and_a_prompt_is_not_a_dialog(self) -> None:
        pane = (
            self.DIALOG + "user@host ➜ app claude\n" + self.DIALOG + "user@host ➜ app\n"
        )
        assert extract_interactive_content(pane) is None

    def test_last_frame_above_a_shell_prompt_is_not_a_dialog(self) -> None:
        assert extract_interactive_content(self.DIALOG + "user@host ➜ app\n") is None


# ── parse_custom_statusline ─────────────────────────────────────────────


class TestParseCustomStatusline:
    """Layouts captured from real Claude Code panes."""

    RULE = "─" * 40
    BAR = "Opus 5.5 ctx:██░░░░░░░░ 16% -4.2h:█░░░░░░░░░ 5%"

    def _pane(self, *below: str) -> str:
        return "\n".join(["· Orbiting… (17s)", self.RULE, "❯ ", self.RULE, *below])

    def test_statusline_above_the_hint(self) -> None:
        pane = self._pane(f"  {self.BAR}", "  ⏵⏵ auto mode on (shift+tab to cycle)")
        assert parse_custom_statusline(pane) == self.BAR

    def test_every_row_of_a_multi_line_statusline(self) -> None:
        pane = self._pane("  one", "  two", "  ⏸ manual mode on · ? for shortcuts")
        assert parse_custom_statusline(pane) == "one\ntwo"

    @pytest.mark.parametrize(
        "hint",
        [
            "⏵⏵ auto mode on (shift+tab to cycle) · ← for agents",
            "⏵⏵ auto mode on (shift+tab to cycle) · esc to interrupt · ← for agents",
            "⏸ manual mode on · ? for shortcuts · ← for agents",
            "⏵⏵ accept edits on (shift+tab to cycle) · ← for agents",
            "⏸ plan mode on (shift+tab to cycle) · ← for agents",
        ],
    )
    def test_hint_alone_means_no_statusline(self, hint: str) -> None:
        assert parse_custom_statusline(self._pane(f"  {hint}")) is None

    def test_trailing_blank_rows_are_ignored(self) -> None:
        pane = self._pane(f"  {self.BAR}", "  ⏵⏵ auto mode on") + "\n\n\n"
        assert parse_custom_statusline(pane) == self.BAR

    def test_shell_prompt_below_an_old_frame(self) -> None:
        pane = self._pane(f"  {self.BAR}", "  ⏵⏵ auto mode on", "Resume with x", "$ ")
        assert parse_custom_statusline(pane) is None

    def test_no_input_box_on_screen(self) -> None:
        assert parse_custom_statusline("plain output\n$ ") is None
        assert parse_custom_statusline(f"{self.RULE}\nx\ny") is None


class TestNamedSessionBorder:
    """Claude Code 2.1.337 sets a named session's title into the box's top border.

    Layout captured from a real pane (163 columns, trimmed).
    """

    NAMED = "─" * 30 + " 7.1.0 留出考核上线 ─"
    RULE = "─" * 50
    BAR = "Opus 5.5 ctx:███████░░░ 72% -4.7h:░░░░░░░░░░ 3%"
    HINT = "⏵⏵ auto mode on (shift+tab to cycle) · ⧉ 7.1.0 选卡建议"

    def _pane(self, above: str) -> str:
        return "\n".join(
            [above, "", self.NAMED, "❯ 看看她上线后在群里说了什么", self.RULE]
            + [f"  {self.BAR}", f"  {self.HINT}"]
        )

    @pytest.mark.parametrize(
        "line",
        ["─" * 30 + " 7.1.0 留出考核上线 ─", "─" * 20, "  " + "─" * 40 + " name ───  "],
    )
    def test_is_separator(self, line: str) -> None:
        assert is_chrome_separator(line)

    @pytest.mark.parametrize(
        "line",
        ["── note ──", "─" * 10, "─" * 30 + " trailing text", "text " + "─" * 30],
    )
    def test_is_not_separator(self, line: str) -> None:
        assert not is_chrome_separator(line)

    def test_custom_statusline(self) -> None:
        assert parse_custom_statusline(self._pane("done")) == self.BAR

    def test_status_line(self) -> None:
        pane = self._pane("✻ Baking… (3s · ↓ 1.2k tokens)")
        assert parse_status_line(pane) == "Baking… (3s · ↓ 1.2k tokens)"

    def test_strip_pane_chrome(self) -> None:
        lines = ["output", "more", *self._pane("last").split("\n")]
        assert strip_pane_chrome(lines) == ["output", "more", "last", ""]
