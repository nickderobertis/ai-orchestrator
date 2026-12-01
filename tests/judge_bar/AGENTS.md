<!-- llmlint: ignore-file[instruction_layer_localized] Ownership of this subtree is routed: `.github/CODEOWNERS` is `* @nickderobertis`, which matches every path here as it does every sibling tier project under `tests/`, none of which carries an entry of its own; a per-directory line would restate that match rather than route anything. -->
# `tests/judge_bar`

The paid journeys over what a judge on this host holds a node to: the real
`graphs/node-scope.yaml` worker judge over fixture dispatches, and the real plan checklist
over fixture tasks, each deciding a criterion by the group its task files it under.

- **One target, `judge-bar:test-paid`, outside `just check`, `just gate` and `just test`.**
  Every case spends a paid judge turn, so only `just judge-bar` runs it, and the pre-push
  hook runs that only when `scripts/pre-push-judge-bar-needed.sh` finds a pushed diff
  touching what these judges read; that script's list and this project's key move together.
- **Keyed on the judge-facing files alone**, `judgeBarWorkspace`: the judge's bar and
  routing, the templates a task renders through, the engine pin, and the checklist.
