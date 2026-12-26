# Rules for AI agents

riverjabber bridges Freenet River chat rooms to XMPP, using Slidge and
`riverctl`. "Freenet" always means Freenet 2.0 (once called Locutus), not
Hyphanet.

## Start of a session

1. Read this file, then [HANDOFF.md](HANDOFF.md), then
   [docs/DESIGN.md](docs/DESIGN.md).
2. HANDOFF.md names the commit it was written on. Run
   `git log --oneline <that commit>..HEAD`. Anything but the handoff commit
   and merges means the handoff may be out of date.
3. Run the tests, as [lab/README.org](lab/README.org) shows. On a Raspberry Pi, read
   its section there first.
4. Tell the user where things stand and what you suggest doing next. Then wait.

## During a session

- Work on one task. Suggest a new session when it is done, and well before
  500,000 tokens.
- Check that what exists still works, then write the test, then the code.
- When a step in HANDOFF.md is finished, have a fresh agent review it. Give it the
  code and the goal, not your opinion.
- **When the user decides something, write it into DESIGN.md before you reply.**
- Tests say what works. If a document disagrees with a passing test, fix the
  document.
- Say how you know a fact: tested, read in the source, or assumed. If you are
  less than 95% sure, say so. Cite sources.
- Before you change code that could lose, hide or double messages, even a
  quote, write a test that fails and ask the user who should fix it.
- Keep it spartan. If a small feature needs real complexity, stop and ask.
- The user is not a programmer. Explain in plain language, without
  talking down.
- Never put the user's personal details in the repository or send them to an
  outside service.

## End of a session

Rewrite HANDOFF.md from scratch, and commit it last.

## Documents

| File | Holds | Never holds |
|---|---|---|
| `AGENTS.md` | Rules | Project state |
| `HANDOFF.md` | Unfinished task, next step, open questions | What works, history |
| `docs/DESIGN.md` | Goals, and decisions with a short reason | Plans, progress |
| Commit messages | The long reasoning behind one change | |

`tests/test_docs.py` limits their length. Cut one that is too long; do not
raise the limit without asking. Create no other planning or status files.

## Git

- If `git remote -v` shows a folder on this computer (`/...`), `fetch` first in
  each session, branch from `origin/master`, and push your branch whenever you
  commit. Nothing can pop up on screen, and the user reads branches in the bare
  repository. Otherwise never contact the remote: it opens a dialog on the
  user's screen, and the user updates the clone.
- Never commit to `master`, merge into it or push it. The user does that, with a
  merge commit. Local branches are yours.
- Branch: `<agent>/<topic>`, for example `claude/slidge-port`.
- One logical change per commit, with the tests passing.
- Conventional Commits: `type(scope): summary`. In the body, wrapped at about 76
  columns, say what changed, why, and what you checked.
- End with `Assisted-by: <agent name>`. Do not add `Co-Authored-By`.
- Use your own identity on each commit, never the user's, and never change git
  config:

  ```
  git -c user.name="<agent name>" -c user.email="<agent email>" \
      -c commit.gpgsign=false commit
  ```

## Code

- Python packages use underscores; other files may use hyphens.
- Comments are short, say only what the code cannot, and never refer to
  documents or decision numbers.
- Shell scripts are POSIX and write variables as `${name}`.
- Automated tests need no network, River node or XMPP server.
