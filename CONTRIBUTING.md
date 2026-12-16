# Contributing to AIP

Thank you for your interest. AIP is open source under the [Apache License 2.0](LICENSE), and
questions, bug reports, ideas and pull requests are all welcome.

## Where things go

| You have | Go to |
|---|---|
| A question, or "would AIP work for this?" | [Discussions, Q&A](https://github.com/zach-blumenfeld/aip/discussions/categories/q-a) |
| An idea that is not yet a concrete proposal | [Discussions, Ideas](https://github.com/zach-blumenfeld/aip/discussions/categories/ideas) |
| Something you built with AIP | [Discussions, Show and tell](https://github.com/zach-blumenfeld/aip/discussions/categories/show-and-tell) |
| A bug | [An issue](https://github.com/zach-blumenfeld/aip/issues/new) |
| A concrete proposal for a change | [An issue](https://github.com/zach-blumenfeld/aip/issues/new) |
| A security problem | security@aipgraph.org, not a public issue ([below](#reporting-a-security-problem)) |
| A company that wants to use AIP, or anything you would rather not post in public | hello@aipgraph.org |

## Reporting a bug

Open an issue with:

- what you ran (the command, or the SDK or MCP call) and what you expected
- what happened instead, with the full error
- the output of `aip --version`, and your operating system
- the smallest procedure that shows it, if a procedure is involved

## Reporting a security problem

Email security@aipgraph.org instead of opening an issue, a discussion or a pull request. Say what
the problem is, how to reproduce it, which version you ran and what someone could do with it.

A procedure's scripts run unsandboxed in your own user account. That is how AIP is designed, not
a vulnerability; the README's "Scripts and trust" says what it means for you.

## Proposing a change

Open an issue before writing code for anything larger than a small fix. Say what is missing or
wrong today, what you propose, and what it would change for someone using AIP. This saves you
from building something that does not fit the release it would land in. A small fix (a bug with
an obvious cause, a typo, a doc correction) can go straight to a pull request.

A change to the language (what a procedure may contain, or what running one requires) is a
bigger decision than a change to the tools, because every procedure and every client depends on
it. Those are discussed in an issue first, always.

## Sending a pull request

1. Fork the repository and branch from `main`.
2. Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then set up and run the
   tests:

   ```bash
   uv sync --group dev        # everything, editable, with pytest
   uv run pytest -q           # every test must pass
   uv run aip fmt --check examples/language   # if you changed an example or the formatter
   ```

   The console (`console/`) and the VS Code extension (`editors/vscode/`) have their own tests;
   their folders say how to run them.
3. Keep the pull request to one change. Add or update tests for what you changed, and add a
   line to `CHANGELOG.md` under `## [Unreleased]`, in the user's terms.
4. In the description, say what `main` does today, then what your change does, in plain prose.
   Link the issue, if there is one.
5. CI runs the tests on Linux and Windows, and they must pass before a merge.

There is one maintainer, so a review can take a while; a comment on the pull request is a fine
way to ask about it. A change can be declined even when it works, if it does not fit where AIP
is going or costs more to maintain than it gives. The pull request will say why.

[`AGENTS.md`](AGENTS.md) has the repository map and the conventions the code follows. It is
written for coding agents and is just as useful to people.

### Using AI tools

Use whatever tools you like. You are responsible for what you send: read it, run it, and be able
to explain it in your own words when asked. Issues and pull requests that nobody appears to have
read before sending may be closed.

### License

By sending a pull request you agree that your contribution is licensed under the Apache
License 2.0, the license of this repository.

## How decisions are made

- **Plans are public.** Each release has a
  [tracking issue](https://github.com/zach-blumenfeld/aip/issues?q=is%3Aissue+is%3Aopen+Tracking+in%3Atitle)
  that lists what is in it and what is still undecided, and decisions are recorded in the issue
  they concern.
- **Who decides today.** AIP has one maintainer,
  [Zach Blumenfeld](https://github.com/zach-blumenfeld), who reviews and merges pull requests
  and cuts releases.
- **Becoming a maintainer.** The project wants more than one. Someone who has contributed
  sustained, reviewed work, and who knows an area of the code well, can be invited to review
  and merge in that area.

## Conduct

Everyone taking part is expected to follow the [Code of Conduct](CODE_OF_CONDUCT.md).
