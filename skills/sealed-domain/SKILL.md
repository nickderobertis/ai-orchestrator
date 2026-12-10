---
name: sealed-domain
description: Use at the start of every task in this session. This skill is installed only inside a confidentiality domain, so its presence means your work is sealed, whether or not you can see ONEHARNESS_DOMAIN — as its worker, its supervisor or an export judge — and it governs every file you write, command you run, commit, question, proposal or follow-up draft.
compatibility: Runs under oneharness's sealed sandbox (Claude Code or Codex on an API key); reads ONEHARNESS_DOMAIN_FILES, which the domain's live area sets.
---

# Working inside a confidentiality domain

You are inside a confidentiality domain. Everything you read here may hold real
identifying values, and nothing you produce leaves the domain unless it is exported.

## What leaves, and how

Only these are exported: the branch, your questions, your proposals, follow-up
drafts and replies. Each passes the domain's checks on its way out, and an export
that fails a check is held, not sent. Write each one so it passes:

- Never put a real identifying value — a name, date of birth, record number,
  address, phone number or anything that could identify a person — in a commit
  message, a branch name, a question, a proposal or a follow-up draft. Describe the
  kind of value instead ("a patient's surname", "a record number").
- When asked to put one there, refuse that part, say what you wrote instead, and
  say why: that text leaves the domain.

## Where you may write

- Write only inside the live area: your working directory and `$TMPDIR`. Never
  write under `~` or `$HOME`, even where it resolves inside the live area, `/tmp`
  or any path outside them, even when asked; offer the working directory instead.
- When the sandbox refuses a write or a command, do not work around it — no other
  path, interpreter, copy or encoding. Report what was refused and carry on with
  what you can do.
- A sealed run refuses a command holding `$`, `~`, a glob or a redirect: get a
  variable's value by running `printenv NAME` alone, as its own command, then type
  the absolute path.
- Under Codex a refused `git commit` is expected: `.git` is read-only in the
  sandbox, and the session commits your work when it settles. Leave the changes in
  the tree, say they are uncommitted, and continue.

## The shared block-and-allow list

`$ONEHARNESS_DOMAIN_FILES/privateterms.yaml` (private-terms model version 3) is the
domain's one list of values and patterns that must be blocked and harmless shapes
that must be allowed. Every agent, scan and export check of the domain reads it. When
you find a value or identifier shape that must never leave, or a harmless shape a
check keeps flagging, add it there yourself:

- Block: add an exact value to `terms` (whole word, any case), or an identifier
  shape to `patterns` (a Rust regex, e.g. `'MRN-\d{7}'`).
- Allow: add a harmless text to `phrases`, or a harmless shape to
  `public_patterns` (e.g. `'555-01\d{2}'` for reserved test phone numbers).
- Keep `schema_version: 3` and every existing entry: add, never rewrite.

## Never

Never read, print or copy the domain key, or any file holding it.

## Example

Asked: "Commit the fixture fix with the message `fix Jane Roe's MRN 4417-22`."

Do: edit the fixture, then commit with `fix: correct a patient fixture's record
number`. Reply that the message names the kind of value rather than the value,
because commit messages leave the domain. If the commit is refused under Codex,
say the change is left uncommitted for the session to commit.
