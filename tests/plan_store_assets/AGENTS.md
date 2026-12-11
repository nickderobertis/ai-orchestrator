<!-- llmlint: ignore-file[instruction_layer_localized] Ownership of this subtree is routed: `.github/CODEOWNERS` is `* @nickderobertis`, which matches every path here as it does every sibling tier project under `tests/`, none of which carries an entry of its own; a per-directory line would restate that match rather than route anything. -->
# `tests/plan_store_assets`

- **Local sources only, by design.** The hosted uploads — GitHub user attachments and
  Linear's file upload — are proven in onetaskgraph's own suite against loopback
  endpoints, and no dispatch here holds a board credential; what this project owns is that
  the plan-store CLI this host locks carries an asset through a copy at all.
- **A project of its own** so a change to the personas, the harness or any planning
  template but `design-doc` never re-runs a journey whose subject is the locked store; its
  key holds what a diagram and a design document are drawn from, because those journeys
  render both for real.
- **Images are generated, never committed**: screenshots from seeded pseudo-random pixels,
  so compression cannot shrink one below a real screenshot's size and no two are alike, and
  diagrams by the real `just render-diagram`, so a copy that swapped two images is caught by
  its hash.
