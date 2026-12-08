# Branches, release and deploy

This project began as a fork of six-ddc/ccbot (formerly ccmux). Upstream stopped updating in July 2026, and on 2026-12-07 this repository went its own way. Nothing is taken from upstream or sent to it any more.

## Repositories and branches

- `~/ccbot/main` on branch `main` is the source of truth, and what the releases are cut from.
- `upstream-archive` is upstream's last commit (`9d7ab97`), kept as it was for reference. Never commit to it.
- `origin` is `ChuBL/ccbot`, reached with the single-repo deploy key `~/.ssh/ccbot_fork_ed25519` (`core.sshCommand`).
- Commits here use `30461992+ChuBL@users.noreply.github.com`, so the owner's email address stays private.

## Rules

- Push to `main` without asking. Work on a feature branch first when a change needs review; merge it into `main` and delete it afterwards.
- There is no upstream remote, and no PRs go to six-ddc/ccbot.

## Release and deploy

What runs here is a release of this fork, installed from its tag. Versions are `YEAR.MONTH.N` (`2026.12.0` is the first of December 2026), so they never collide with upstream's `0.x`.

1. On `main`, with lint, pyright and the tests passing: set the version in `pyproject.toml` and `src/ccbot/__init__.py`, put the new tag in the install lines of `README.md`, `README_CN.md` and `README_RU.md`.
2. Commit as `release: vYEAR.MONTH.N`, push `main`, then tag that commit and push the tag:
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
