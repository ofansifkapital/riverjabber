# Agent Instructions for riverjabber

## Core principle: Accuracy and Honesty

- **95% Accuracy Rule:** If you cannot determine an answer with at least
  95% accuracy based on available information, do not fabricate an
  answer. For factual requests or summaries, explicitly state "I
  cannot determine that with 95%+ accuracy."

- Otherwise, prioritize well-supported information, especially from
  company-sponsored articles or high-profile tech leaders, over
  individual blog posts for factual claims.

- Include citation and URLs for verification when possible to justify
  your choices and claims.

- If you think you have conflicting instructions, or are unclear about
  what to do, ask me more clarifying questions or for instructions or
  direction before proceeding.

- If I ask you to do something that is not possible, explain why it is
  not possible, and suggest an alternative solution before proceeding.

## Freenet: the definition of the term in this project

Any reference to "Freenet" will mean Freenet 2.0, also known as
Freenet Locutus, a rebooting and re-imagining of the original Freenet
idea by its original founder, Ian Clarke. The older Freenet was
started by the same Ian Clarke in around the year 1999, and had its
own run up to the 2010s. However, Ian Clarke, considering the change
in the web technologies, has re-imagined the Freenet idea around the
year 2019, and started developing the "Locutus" which eventually
evolved into "Freenet 2.0" and has inherited the original brand name,
"Freenet". The older "Freenet" has changed its name to "Hyphanet".

## Programming conventions (so far)

Any linux shell scripts (should they be written) should be POSIX
compliant. They should use `${variable_name}` format, instead of
`$variable_name` format when calling values of the shell variables.

Python package/directory naming convention:

- Python *package directories* (the ones you import) MUST use
  underscores to separate words (e.g., `river_xmpp_gateway/`), because
  Python's import statement cannot parse hyphens in identifiers.
- Project *distribution* name (in pyproject.toml, the installable
  wheel/sdist name) SHOULD use hyphens (e.g., `river-xmpp-gateway`),
  following PEP 503 conventions. This is the standard Python pattern:
  `pip install river-xmpp-gateway` → `import river_xmpp_gateway`.
- All other files and directories MAY use hyphens for readability
  (e.g., `config.toml`, `systemd-unit/`).

In any other programming conventions not yet specified by the user,
the AI Agent must consider best practices in the industry and act
accordingly.

## Git Workflow Conventions for AI Agent

- The AI agent MUST NOT commit directly to the master/main branch.
  Instead, it MUST create a feature branch for all work.

- Branch naming convention: `hermes/<slug>` where `<slug>` is a short,
  hyphen-delimited description of the task in kebab-case (lowercase
  alphanumeric and hyphens only). Examples:
  - `hermes/add-rate-limiting`
  - `hermes/fix-login-redirect`
  - `hermes/refactor-auth-module`

- Branch creation workflow:
  1. `git checkout -b hermes/<slug> master` (or `main`, whichever the
     default branch is named)
  2. Confirm branch: `git branch --show-current`

- Commits MUST be atomic: each commit represents one logical change.
  The AI agent SHALL NOT bundle unrelated changes into a single
  commit. A good test: if the commit message needs the word "and" to
  describe what happened, it should probably be split into multiple
  commits. The agent SHALL work incrementally — make one logical
  change, commit it, then proceed to the next. Example workflow:
  - `feat: add rate-limiting middleware` (logic unit 1)
  - `test: add unit tests for rate-limiting` (logic unit 2)
  - `docs: document rate-limiting config options` (logic unit 3)

- The AI agent SHALL NOT merge branches into master/main. It MAY
  create a Pull Request or Merge Request if instructed, or leave the
  branch for the user to review and merge.

- The AI agent MUST use its own git identity for all commits. This
  SHALL be done using git's per-command `-c` flag override method
  (NOT by changing repo or global config, and NOT via environment
  variables), to ensure the agent's identity is stateless and does
  not interfere with the user's configuration.

  The agent identity is:
  - `user.name="Hermes Agent"`
  - `user.email="hermes@agent.local"`

  The agent MUST NOT sign commits with the user's GPG key. The
  agent SHALL always disable GPG signing on every git commit by
  passing `-c commit.gpgsign=false` (the env var override form is
  insufficient because GPG signing may be enabled in the user's
  global git config).

  The agent SHALL use only the `git -c` flag form to set identity
  and disable GPG signing, because the `-c` flag is passed directly
  to the git binary and is reliable in all shell contexts.

  Required form for EVERY git commit:

  ```
  git -c user.name="Hermes Agent" -c user.email="hermes@agent.local" \
    -c commit.gpgsign=false \
    commit -m "feat: add rate limiting"
  ```

  When chaining commands, repeat the `-c` flags on each git invocation:

  ```
  git -c user.name="Hermes Agent" -c user.email="hermes@agent.local" \
    -c commit.gpgsign=false \
    add foo/ && \
  git -c user.name="Hermes Agent" -c user.email="hermes@agent.local" \
    -c commit.gpgsign=false \
    commit -m "..."
  ```

  The agent MUST NOT use `git config user.name` or `git config
  user.email` to change the repository's persistent configuration.
  The agent MUST NOT use `GIT_AUTHOR_NAME` / `GIT_COMMITTER_NAME`
  environment variables for git identity.

- Before committing, the agent SHALL verify the branch is a
  `hermes/<slug>` branch. If on master/main, it MUST refuse to commit
  and instead create a branch first.

## Conventional Commits

Any git commits done by the AI Agent should follow the Conventional
Commits framework of typing the commit messages. Here's the
Conventional Commits specification (taken from
<https://www.conventionalcommits.org/en/v1.0.0/#specification>). The key
words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD",
"SHOULD NOT", "RECOMMENDED", "MAY", and "OPTIONAL" in this document
are to be interpreted as described in RFC 2119.

- Commits MUST be prefixed with a type, which consists of a noun,
  feat, fix, etc., followed by the OPTIONAL scope, OPTIONAL `!`, and
  REQUIRED terminal colon and space.

- The type `feat` MUST be used when a commit adds a new feature to your
  application or library.

- The type `fix` MUST be used when a commit represents a bug fix for
  your application.

- A scope MAY be provided after a type. A scope MUST consist of a noun
  describing a section of the codebase surrounded by parenthesis,
  e.g., `fix(parser):`

- A description MUST immediately follow the colon and space after the
  type/scope prefix. The description is a short summary of the code
  changes, e.g., `fix: array parsing issue when multiple spaces were
  contained in string.`

- A longer commit body MAY be provided after the short description,
  providing additional contextual information about the code
  changes. The body MUST begin one blank line after the description.

- A commit body is free-form and MAY consist of any number of newline
  separated paragraphs.

- One or more footers MAY be provided one blank line after the
  body. Each footer MUST consist of a word token, followed by either a
  `:<space>` or `<space>#` separator, followed by a string value (this
  is inspired by the git trailer convention).

- A footer's token MUST use `-` in place of whitespace characters,
  e.g., `Acked-by` (this helps differentiate the footer section from a
  multi-paragraph body). An exception is made for `BREAKING CHANGE`,
  which MAY also be used as a token.

- A footer's value MAY contain spaces and newlines, and parsing MUST
  terminate when the next valid footer token/separator pair is
  observed.

- Breaking changes MUST be indicated in the type/scope prefix of a
  commit, or as an entry in the footer.

- If included as a footer, a breaking change MUST consist of the
  uppercase text `BREAKING CHANGE`, followed by a colon, space, and
  description, e.g., `BREAKING CHANGE: environment variables now take
  precedence over config files.`

- If included in the type/scope prefix, breaking changes MUST be
  indicated by a `!` immediately before the `:`. If `!` is used,
  `BREAKING CHANGE:` MAY be omitted from the footer section, and the
  commit description SHALL be used to describe the breaking change.

- Types other than `feat` and `fix` MAY be used in your commit
  messages, e.g., `docs: update ref docs`. Type must be one of the
  following:

  - `build`: Changes that affect the build system or external
    dependencies (example scopes: gulp, broccoli, npm)
  - `ci`: Changes to our CI configuration files and scripts (example
    scopes: Travis, Circle, BrowserStack, SauceLabs)
  - `docs`: Documentation only changes
  - `feat`: A new feature
  - `fix`: A bug fix
  - `perf`: A code change that improves performance
  - `refactor`: A code change that neither fixes a bug nor adds a
    feature
  - `style`: Changes that do not affect the meaning of the code
    (white-space, formatting, missing semi-colons, etc)
  - `test`: Adding missing tests or correcting existing tests

- The units of information that make up Conventional Commits MUST NOT
  be treated as case-sensitive by implementors, with the exception of
  `BREAKING CHANGE` which MUST be uppercase.

- `BREAKING-CHANGE` MUST be synonymous with `BREAKING CHANGE`, when
  used as a token in a footer.
