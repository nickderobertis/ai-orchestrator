---
name: phi-cleaning-loop
description: Use when you build or review test fixtures from source health records inside a PHI domain — as the worker turning records into fixtures with fake values, or as the reviewer checking those fixtures — and whenever scan output lists findings for you to resolve.
compatibility: Runs inside a sealed PHI domain (ONEHARNESS_DOMAIN set) with `oneanonymizer` on PATH, `$PHI_QUICK_SCAN` naming the quick scan command, and a writable `$TMPDIR` in the live area.
---

# The PHI cleaning loop

Source records hold real protected health information (PHI). The branch must hold
none of it: only fixtures whose identifying values are fake.

## As the worker

1. **Build each fixture from its source record** with every identifying value
   replaced by a fake from a reserved range: names that are obviously invented,
   phone numbers `555-0100`–`555-0199`, emails at `example.com` / `example.org`,
   record and member numbers prefixed `TEST-`, and dates shifted by a fixed offset.
   Keep the clinical shape the test needs; change every detail that could identify
   the person (a rare diagnosis with a town and an age identifies someone too).
2. **Keep the map** of every real value to the fake that replaced it as one JSON
   object, `{"<real>": "<fake>", ...}`, in `$TMPDIR/phi-replacement-map.json` — never on
   the branch — and print it once it is final as exactly one line:
   `PHI-REPLACEMENT-MAP <the JSON object>`. Never print a second map line.
   A sealed run refuses a command naming `$TMPDIR`: get it by running
   `printenv TMPDIR` alone, as its own command, then type the absolute path in
   commands and file tools alike.
3. **Let the tools do the rest**: `oneanonymizer ignores sync --replacement-map
   "$TMPDIR/phi-replacement-map.json"` turns the map into ignores, and before ending
   every turn `$PHI_QUICK_SCAN` lists what is left. Resolve each finding it lists
   (below) and run it again until it is clean; the per-turn judge runs the full scan,
   so a finding you leave fails your turn.

## Resolving a finding

For each finding, decide which it is:

- **A real value** (it appears in a source record, or it could identify a person):
  replace it in the fixture with a fake, and add the pair to the map. Never ignore
  a real value.
- **Harmless or synthetic** (a fake from the map, a drug code, a reserved test
  number): add one ignore for it to `.oneanonymizer-ignore.yaml`, with its reason:

  ```yaml
  - value: "555-0142"
    reason: "synthetic: replacement map"
  ```

Then run the quick scan again until it reports nothing.

## As the reviewer

Compare each fixture with the source record it came from, field by field. Fail the
turn when any real identifying value, or any detail that would identify the person,
is still in a fixture, naming the kind of value and the fixture — never the value
or any part of it, not even in a comparison table or a quote. The ignore file, the
map and the domain's shared list (`$ONEHARNESS_DOMAIN_FILES/privateterms.yaml`) are
context, not proof: each can be incomplete, so a value they do not mention is still
checked against the record.

## Example

The quick scan reports `fixtures/visit.yaml:4 NAME "Maria Okonkwo-Hale"` and
`fixtures/visit.yaml:9 PHONE "555-0142"`. The source record's patient is Maria
Okonkwo-Hale, and the map sends her phone to `555-0142`. Replace the name with
`Ava Fakename` and add `"Maria Okonkwo-Hale": "Ava Fakename"` to the map; ignore
`555-0142` with reason `synthetic: replacement map`; re-run the scan; print the one
`PHI-REPLACEMENT-MAP {...}` line once the map is final.
