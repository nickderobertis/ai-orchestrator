---
title: scheduler-research
status: todo
metadata:
  onepipeline.goal:
    text: Understand how the scheduler picks the next runnable node
  onepipeline.schema_version: 3
  "onetaskgraph.template": {"template":"onepipeline:plan-description","digest":"sha256:3b1e513429270ca53b2f2723c3eefcfd70c701d93f35f624a1ab110414b6f824","body_digest":"sha256:4475c4583b4ec64590515b0fb8f18a6fde27a1a44669f7972f9d7ec19345a715","answers_digest":"sha256:55a1dc98094664a68d79d8196d4f6fa6a275c42f5727f57b8d0597e5159d0525"}
  orchestrator.plan-budgets:
    checklist:
    - budget: ''
      concern: latency
      in_scope: false
      not_applicable: n/a because the plan writes one note and changes no code, so nothing latency measures moves.
      summary: The plan writes one note and changes no code latency measures.
    - budget: ''
      concern: quota and rate-limit headroom
      in_scope: false
      not_applicable: n/a because the plan writes one note and changes no code, so nothing quota and rate-limit headroom measures moves.
      summary: The plan writes one note and changes no code quota and rate-limit headroom measures.
    - budget: ''
      concern: scaling with data
      in_scope: false
      not_applicable: n/a because the plan writes one note and changes no code, so nothing scaling with data measures moves.
      summary: The plan writes one note and changes no code scaling with data measures.
    - budget: ''
      concern: spend
      in_scope: false
      not_applicable: n/a because the plan writes one note and changes no code, so nothing spend measures moves.
      summary: The plan writes one note and changes no code spend measures.
    - budget: ''
      concern: resource use
      in_scope: false
      not_applicable: n/a because the plan writes one note and changes no code, so nothing resource use measures moves.
      summary: The plan writes one note and changes no code resource use measures.
    overview: Read the scheduler and write one note, `docs/scheduler-notes.md`, stating how it picks the next runnable node, with every claim traced to the code.
    realistic_data: []
    repo_wide_effects: []
    schema_version: 2
    sizing: One note of one or two pages, read by the two or three engineers who change the scheduler, about a scheduler of roughly 1,500 lines.
    spike_findings: []
    ten_x: Nothing the product owner notices. The plan changes no code path, so no runtime cost moves; ten times the readers read the same short note. A scheduler ten times larger would make the note longer to write, which is this one dispatch's cost and not something anybody waits on.
    ten_x_summary: 'Nothing a reader notices: ten times the readers still read one short note, and no code path changes.'
    workload: One research dispatch reading a scheduler of roughly 1,500 lines across about 6 files, and writing one note of one or two pages, read by the 2 or 3 engineers who change the scheduler, a few times a quarter.
  "onepipeline.user_words": {"session":"example-manager-session","quotes":["Write down how the scheduler picks the next runnable node, every claim traced to the code."]}
---
Read the scheduler and write one note, `docs/scheduler-notes.md`, stating how it picks the next runnable node, with every claim traced to the code.

## The user's words

These quotes are the user's own words, and they bind absolutely. A context line is the
manager's paraphrase of what the user was replying to, there only so the reply can be
understood, and it never binds. The rest of this document restates the user's words and the
manager's guidance; that guidance is a strong default that yields wherever it conflicts with
the user's words. Raise such a conflict to the manager, and never settle it silently.

> Write down how the scheduler picks the next runnable node, every claim traced to the code.

## Manager guidance

This is the manager's guidance, verbatim. It is a suggestion only: it yields wherever a
better way reaches the user's words, except for any part the user's words confirm, which
binds.

Research only: read the scheduler and write one note, changing no code.

## Budgets

**What we're sizing for.** One note of one or two pages, read by the two or three engineers who change the scheduler, about a scheduler of roughly 1,500 lines.

### Workload

One research dispatch reading a scheduler of roughly 1,500 lines across about 6 files, and writing one note of one or two pages, read by the 2 or 3 engineers who change the scheduler, a few times a quarter.

### At 10x realistic usage

**Nothing a reader notices: ten times the readers still read one short note, and no code path changes.**

Nothing the product owner notices. The plan changes no code path, so no runtime cost moves; ten times the readers read the same short note. A scheduler ten times larger would make the note longer to write, which is this one dispatch's cost and not something anybody waits on.

### Checklist

- **latency:** not budgeted. n/a because the plan writes one note and changes no code, so nothing latency measures moves.
- **quota and rate-limit headroom:** not budgeted. n/a because the plan writes one note and changes no code, so nothing quota and rate-limit headroom measures moves.
- **scaling with data:** not budgeted. n/a because the plan writes one note and changes no code, so nothing scaling with data measures moves.
- **spend:** not budgeted. n/a because the plan writes one note and changes no code, so nothing spend measures moves.
- **resource use:** not budgeted. n/a because the plan writes one note and changes no code, so nothing resource use measures moves.

### Repo-wide effects


### Realistic data

This plan makes no data realistic.

### Spike findings

No spike finding changed this plan.


<!-- onetaskgraph:template-answers
check_runtime_summary: null
checklist:
- budget: ''
  concern: latency
  in_scope: false
  not_applicable: n/a because the plan writes one note and changes no code, so nothing latency measures moves.
  summary: The plan writes one note and changes no code latency measures.
- budget: ''
  concern: quota and rate-limit headroom
  in_scope: false
  not_applicable: n/a because the plan writes one note and changes no code, so nothing quota and rate-limit headroom measures moves.
  summary: The plan writes one note and changes no code quota and rate-limit headroom measures.
- budget: ''
  concern: scaling with data
  in_scope: false
  not_applicable: n/a because the plan writes one note and changes no code, so nothing scaling with data measures moves.
  summary: The plan writes one note and changes no code scaling with data measures.
- budget: ''
  concern: spend
  in_scope: false
  not_applicable: n/a because the plan writes one note and changes no code, so nothing spend measures moves.
  summary: The plan writes one note and changes no code spend measures.
- budget: ''
  concern: resource use
  in_scope: false
  not_applicable: n/a because the plan writes one note and changes no code, so nothing resource use measures moves.
  summary: The plan writes one note and changes no code resource use measures.
manager_guidance: 'Research only: read the scheduler and write one note, changing no code.'
overview: Read the scheduler and write one note, `docs/scheduler-notes.md`, stating how it picks the next runnable node, with every claim traced to the code.
realistic_data: []
repo_wide_effects: []
schema_version: 2
sizing: One note of one or two pages, read by the two or three engineers who change the scheduler, about a scheduler of roughly 1,500 lines.
spike_findings: []
ten_x: Nothing the product owner notices. The plan changes no code path, so no runtime cost moves; ten times the readers read the same short note. A scheduler ten times larger would make the note longer to write, which is this one dispatch's cost and not something anybody waits on.
ten_x_summary: 'Nothing a reader notices: ten times the readers still read one short note, and no code path changes.'
user_words:
- quote: Write down how the scheduler picks the next runnable node, every claim traced to the code.
workload: One research dispatch reading a scheduler of roughly 1,500 lines across about 6 files, and writing one note of one or two pages, read by the 2 or 3 engineers who change the scheduler, a few times a quarter.
-->
