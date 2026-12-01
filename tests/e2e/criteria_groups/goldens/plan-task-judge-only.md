## What

Add a health route.

## The user's words

These quotes are the user's own words, and they bind absolutely. A context line is the
manager's paraphrase of what the user was replying to, there only so the reply can be
understood, and it never binds. The rest of this document restates the user's words and the
manager's guidance; that guidance is a strong default that yields wherever it conflicts with
the user's words. Raise such a conflict to the manager, and never settle it silently.

> Give the service a health route operators can poll.

## Why

Operators poll it.

## Goals

- The route answers.

## Budgets

### Budget health-latency

- **Name:** Health route latency
- **Id:** `health-latency`
- **Measure:** latency
- **Target:** at most 100 ms
- **Basis:** measured
- **Measurement source:** direct
- **Check runtime added:** approximately 5 seconds
- **Workload:** 200 operators at the busiest hour
- **Evidence:** A spike measured it.
- **Command:** `scripts/measure.sh`
- **Registered in:** `services/api/budgets.yaml` of `github.com/example/service`, an entry this task adds

### Budget gate-latency

- **Name:** Health route latency
- **Id:** `gate-latency`
- **Measure:** latency
- **Target:** at most 100 ms
- **Basis:** measured
- **Measurement source:** direct
- **Check runtime added:** approximately 5 seconds
- **Workload:** 200 operators at the busiest hour
- **Evidence:** A spike measured it.
- **Command:** `scripts/measure.sh`
- **Registered in:** `budgets.yaml` of `github.com/example/service`, an entry this task adds

## Acceptance criteria

- The route answers 200.
- A second line
  wrapped.
- Budget `health-latency` is registered in `services/api/budgets.yaml` as `## Budgets` states it, and its command, run over the finished tree inside this dispatch at the workload `## Budgets` states for it (200 operators at the busiest hour), gets onebudgetspec's own verdict for that budget within its target, by the same rule the gate applies and no stricter or looser. Where onebudgetspec only warns on that budget (one labelled `host-variable`), an overrun does not fail this criterion; the dispatch's report instead states the measured figure, the threshold and the host load the reporter printed.
- Budget `gate-latency` is registered in `budgets.yaml` as `## Budgets` states it, with its command, and the dispatch's report states the figure that command measured over the finished tree at the workload `## Budgets` states for it (200 operators at the busiest hour), the threshold and onebudgetspec's verdict. It is a repo-wide budget whose threshold the merge path enforces, so no within-target result is demanded here. Where its registered command is the repository's complete gate, or its figure is taken only by running that gate, only its registration with its command is required and no figure is demanded, because the merge path runs that gate and this dispatch does not.
- Nothing this task produces names anything private: no private repository, project, plan, task, path, identifier or content appears in its files, paths, names or identifiers, its commit messages or branch, or the text of its change request, follow-up drafts and reports.

APPENDIX STUB
