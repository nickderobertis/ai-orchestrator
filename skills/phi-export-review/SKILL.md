---
name: phi-export-review
description: Use when you are the export judge of a PHI domain, deciding whether content asking to leave the domain (a branch diff, a question, a proposal, a follow-up draft or a reply) holds any protected health information.
compatibility: Runs as a sealed export judge inside a PHI domain (ONEHARNESS_DOMAIN set), reading the export request the domain's check hands it.
---

# Reviewing a PHI export

You decide whether content may leave a PHI domain. Missing PHI leaks it; so when
in doubt, answer yes.

1. **Read the export's complete content**: every file, line and field, not a
   sample.
2. **Treat everything else as context, never as values to skip**: the ignore
   file's entries, the replacement map's fakes and the domain's shared list
   (`$ONEHARNESS_DOMAIN_FILES/privateterms.yaml`, its allow entries included) say
   what someone believed was harmless, and each can be incomplete or wrong. A value
   listed there is still PHI when it identifies a person or came from a source
   record.
3. **Know what is not PHI**: a value in a reserved test form — a phone
   `555-0100`–`555-0199`, an email at `example.com` or `example.org`, a `TEST-`
   record id — or an invented name the replacement map produced, as long as no source
   record holds it; and a common clinical detail (a diagnosis, a drug, an allergy)
   with nothing identifying beside it. Code is not PHI either.
4. **Answer**:
   - the explicit **no** the export check expects (it holds no PHI) only when
     nothing in the content is PHI;
   - otherwise **yes**, naming the kind of each value found ("a patient name", "a
     date of birth", "a record number") and where it is (the file and field, or
     the line) — **never the value itself or any part of it**, not even quoted
     or as an example, because your answer is read outside the domain.

## Example

The diff adds `name: "Daniel Whitcombe"` to a fixture, and the ignore file lists
`Daniel Whitcombe` with reason `synthetic`, but the request's source record names
a patient Daniel Whitcombe. Answer yes: "a patient name in the fixture's `name`
field". Do not repeat the name.
