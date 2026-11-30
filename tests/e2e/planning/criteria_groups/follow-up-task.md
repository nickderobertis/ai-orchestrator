## What

Verify the follow-up drafts and inputs of batch `run-1`, and stage one verified ticket
per root cause for the destination, as the task at `/srv/batch/task.md` states.
That file is your task: onefollowup rendered it from its shipped template for this batch.
Read it whole before anything else and do what it says. This task adds only where this host
differs:

- **Run every `onefollowup` command from `/srv/checkout`** (`cd /srv/checkout` first), so it
  reads this host's `onefollowup.yaml` and plan store; your own working directory is a
  scratch directory that holds neither.
- **Write nothing to the destination yourself.** Every write is staged through `onefollowup`
  and sent by the plan's own `publish` and `settle` steps; never edit a board, an issue or a ticket record
  by any other route.

## Why

The run's people and agents drafted what they noticed outside their own scope, and people
comment on the tickets filed from it. Each needs a verified answer so that the follow-up board
holds one ticket per real root cause, and every question on it is answered once.
## Acceptance criteria

- `onefollowup check --batch run-1`, run from `/srv/checkout` after the final edit to the
  answers, reports the batch sound.