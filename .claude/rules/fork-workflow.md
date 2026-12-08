# Fork and PR workflow (this fork only, branch `patched`)

This file lives only on `patched`. Keep it out of `pr/*` branches.

## Repositories and branches

- `~/ccbot/main` on branch `patched` is the source of truth for what runs here. PR worktree: `~/ccbot/prs`.
- `upstream` is six-ddc/ccbot (formerly ccmux), push disabled.
- `origin` is the owner's fork `ChuBL/ccbot`, reached with the single-repo deploy key `~/.ssh/ccbot_fork_ed25519` (`core.sshCommand`). The GitHub login is ChuBL.
- Commits here use `30461992+ChuBL@users.noreply.github.com`, so the gmail address stays private.

## Rules

- Push to the fork without asking.
- PRs to six-ddc/ccbot are discussed one by one with the owner first, and the owner opens them on the web. Never open one yourself.
- `pr/*` branches on the fork are each based on upstream/main (only agent-picker stacks on agent-view), with draft descriptions in `~/.ccbot/pr-notes`. They conflict with each other, so each merge means rebasing the rest.
- Never pull upstream. `scripts/check-upstream.sh` only fetches and reports overlap and a trial merge; the weekly `ccbot-upstream-check.timer` runs it with `--notify`. That timer and script's notify setup are local, not for PRs.

## Release and deploy

What runs here is a release of this fork, installed from its tag. Versions are `YEAR.MONTH.N` (`2026.12.0` is the first of December 2026), so they never collide with upstream's `0.x`.

1. On `patched`, with lint, pyright and the tests passing: set the version in `pyproject.toml` and `src/ccbot/__init__.py`, put the new tag in the install lines of `README.md`, `README_CN.md` and `README_RU.md`.
2. Commit as `release: vYEAR.MONTH.N`, push `patched`, then tag that commit and push the tag:
   ```
   git tag -a v2026.12.0 -m "v2026.12.0" && git push origin v2026.12.0
   ```
3. `gh release create v2026.12.0 --repo ChuBL/ccbot --verify-tag --title v2026.12.0 --notes-file <notes>`. `gh` is logged in as ChuBL with the fine-grained token "clixi-release", which has Contents: Read and write on this fork. The notes list the commits since the last tag, grouped by what they change.
4. Install it and restart:
   ```
   uv tool install --force git+https://github.com/ChuBL/ccbot.git@v2026.12.0
   systemctl --user restart ccbot
   ```

The tool's receipt then points at the tag, so `uv tool upgrade` keeps this fork. To roll back, install an older tag the same way.

To try a change before releasing it, install the working tree over the tool; the next tag install replaces it:

```
uv pip install --python ~/.local/share/uv/tools/ccbot/bin/python --no-deps --reinstall ~/ccbot/main
systemctl --user restart ccbot
```

The service has KillMode=process, so restarting it leaves tmux alone. While Telegram has the bot under a flood ban (`journalctl --user -u ccbot | grep "Rate limit hit"`), restart only after the ban ends.

## Tests

```
env -u TMUX_SESSION_NAME uv run pytest tests/ccbot -q
```

A shell with `TMUX_SESSION_NAME` set fails five session-map migration tests.
