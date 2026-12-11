<!-- llmlint: ignore-file[instruction_layer_localized] Ownership of this subtree is routed: `.github/CODEOWNERS` is `* @nickderobertis`, which matches every path here as it does every sibling tier project under `tests/`, none of which carries an entry of its own; a per-directory line would restate that match rather than route anything. -->
# `tests/pre_push_provisioning`

The journey that runs the tracked `.githooks/pre-push` in a copy nothing provisioned, as a
publication's worktree is. It follows `tests/session_setup/AGENTS.md`'s rules for a
provisioning journey: one toolchain per module, built by the hook under test, offline,
touching nothing of this host's.

- **The copy is committed and pushed to an origin of its own**, so the hook resolves a
  base and finds no launch path changed, as a publication of a branch level with its
  base would.
- **The gate ends at its first step**, the copy's own real `llmlint validate` refusing a
  config the journey made unreadable, before the paid judged turn; an `llmlint` first on
  PATH stands in for another repository's host-wide install and is never run.
- **The key names the hook's scripts file by file**, and this project is separate from
  `session-setup` so an edit to the hook does not rebuild those toolchains.
- **The floor refusals re-run the hook in the copy its first run provisioned**, moving
  `config/llmlint.version` ahead of the `.venv` copy or setting that copy aside and putting
  each back, since only a provisioned `.venv` holds a real llmlint for setup to verify.
