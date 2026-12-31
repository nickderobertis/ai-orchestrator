---
title: 'Design: repo-plan-example'
project: repo-plan-example
metadata:
  onetaskgraph.origin: orchestrator-record-staging:102de0e7ec9d17f43c286db96673ed970aa1e0b2d444f9ee5085351344f8eee5
  "onetaskgraph.template": {"template":"onepipeline:design-doc","digest":"sha256:9af173eb86997293f73fb3541cba2a235a1ed99432794d2d3357f607e63df055","body_digest":"sha256:96fb6bd6e81a299b77dfec25e28b1fa338472250f94fc590c66a41b9408bcbe5","answers_digest":"sha256:a53630abbee7e780bd3786b1b9af7a4c7da4f0a269f64d1d22d8773a9ad50b11"}
---
## What

A health endpoint on the service, the client method that calls it, an admin page that
shows what it returns, and the documentation for all three — each landing in the
repository it belongs to.

## Why

Operators can already be told whether the service is up, but only from a terminal. The
people who need that answer during an incident are reading raw JSON, or asking somebody
who can.

## Goals

- Operators can poll `GET /health` to learn an instance's build and version.
- A poller gets its answer fast enough to check often: `health-endpoint-p95-latency`.
- A consumer can read the service's health through one typed client method, without writing the request or its response type.
- Operators can read the health metadata on an admin dashboard, which refuses anyone not authorized to see it.
- An operator can poll `/health` and read its answer from the documentation alone.

## Architecture

Four pieces of work across three repositories. The endpoint lands first because everything
else reads it; the client method and the dashboard are then built at the same time, and the
documentation lands beside them. The dashboard carries a person's approval inside its own
work, so the approval happens on the branch the work is on.

### Service — `some-service`

The service gains the health endpoint, and its admin dashboard shows what that endpoint returns to viewers allowed to see it.

#### The health response

One response shape, published by the service and read by every other unit.

<details>
<summary><strong>High cost to undo</strong></summary>

the client library, the dashboard and the documentation all read it, and the client library's own users are people we cannot list.

</details>

```json
{"status": "ok", "version": "1.4.2"}
```

**Reversible decisions (1):**

<details>
<summary>Dashboard access</summary>

The admin page refuses a viewer without the `admin` role.

</details>

### Client library — `some-client`

The client library gains a method that calls the endpoint.

#### The `health()` method

A new public method returning the parsed health response.

<details>
<summary><strong>High cost to undo</strong></summary>

the library is released, and every caller of a released method would have to change.

</details>

```diff
 class Client:
+    def health(self) -> Health: ...
```

### Documentation — `some-docs`

The published documentation describes the endpoint that actually exists.

## Budgets

**Sizing.** Three monitoring probes polling every 10 seconds, a load balancer checking every 5 seconds, and a handful of on-call engineers opening the dashboard during an incident, against a service serving about 200 requests a second.

**At 10×.** Probes see slower health answers once 40 pollers compete with ordinary traffic, covered by health-endpoint-p95-latency.

**Added budgets:**

| Budget | Target |
| --- | --- |
| [Health endpoint p95 latency][1] | ≤50 ms |

[1]: examples/tasks/repo-plan-example/api.md

**Check runtime added:** not estimated for Health endpoint p95 latency.

## Acceptance criteria

### Judge-verified

- Polling the service says whether it is up.
- The client library exposes that answer as a method.
- The dashboard shows every field the response carries, and refuses a viewer who may not
  see it.
- The documentation describes the endpoint that actually exists.

### Merge-path-verified

## Planned tasks

<details>
<summary>All 4 planned tasks</summary>

| Task | Unit | What it delivers | Depends on | Where it lives |
| --- | --- | --- | --- | --- |
| feat(api): add /health endpoint | Service | the endpoint | none | examples/tasks/repo-plan-example/api.md |
| feat(client): add health() method | Client library | the client method | the endpoint | examples/tasks/repo-plan-example/client.md |
| feat(admin): add dashboard | Service | the page, and a person's approval of it | the endpoint | examples/tasks/repo-plan-example/dashboard.md |
| docs(api): document /health | Documentation | the published description | none | examples/tasks/repo-plan-example/docs.md |

</details>


<!-- onetaskgraph:template-answers
acceptance_criteria:
- Polling the service says whether it is up.
- The client library exposes that answer as a method.
- |-
  The dashboard shows every field the response carries, and refuses a viewer who may not
  see it.
- The documentation describes the endpoint that actually exists.
accepted_opaque: []
architecture: |-
  Four pieces of work across three repositories. The endpoint lands first because everything
  else reads it; the client method and the dashboard are then built at the same time, and the
  documentation lands beside them. The dashboard carries a person's approval inside its own
  work, so the approval happens on the branch the work is on.
budgets:
- basis: estimate
  check_runtime_seconds: 3
  command: python scripts/budgets/health_latency.py .budgets/health-requests.jsonl
  direction: max
  evidence: 'Estimate: the handler returns build metadata fixed at startup and reads no store, so its time is routing and serialization, a few milliseconds; 50 ms leaves headroom for a loaded test host.'
  file: budgets.yaml
  file_change: add
  id: health-endpoint-p95-latency
  inner_measure_reason: ''
  location: examples/tasks/repo-plan-example/api.md
  measure: The 95th-percentile time a poller waits for `GET /health`, from the request sent to the response read through the service's real HTTP stack, over the requests the endpoint's request tests record; its analysis reports the median and the slowest request as its breakdown.
  name: Health endpoint p95 latency
  node: api
  repository: github.com/nickderobertis/some-service
  schema_version: 2
  source: telemetry
  threshold: 50
  unit: ms
  workload: 200 sequential `GET /health` requests against one service instance, the requests three monitoring probes polling every 10 s and a load balancer checking every 5 s make over about five minutes.
dag_image: ''
delivers: {}
goals:
- Operators can poll `GET /health` to learn an instance's build and version.
- 'A poller gets its answer fast enough to check often: `health-endpoint-p95-latency`.'
- A consumer can read the service's health through one typed client method, without writing the request or its response type.
- Operators can read the health metadata on an admin dashboard, which refuses anyone not authorized to see it.
- An operator can poll `/health` and read its answer from the documentation alone.
graph: {}
plan_budgets:
  checklist:
  - budget: health-endpoint-p95-latency
    concern: latency
    in_scope: true
    not_applicable: ''
    summary: ''
  - budget: ''
    concern: quota and rate-limit headroom
    in_scope: false
    not_applicable: 'n/a because the endpoint calls no rate-limited service: it answers from metadata held in memory since startup.'
    summary: The endpoint calls no rate-limited service.
  - budget: ''
    concern: scaling with data
    in_scope: false
    not_applicable: n/a because the response is the same build metadata whatever the service stores, under 1 KB, so nothing it returns grows with data.
    summary: The response is fixed build metadata, under 1 KB, whatever the service stores.
  - budget: ''
    concern: spend
    in_scope: false
    not_applicable: n/a because the endpoint calls no paid service and adds about one request a second to instances already provisioned for 200.
    summary: No paid service is called, and about one request a second is negligible load.
  - budget: ''
    concern: resource use
    in_scope: false
    not_applicable: n/a because the metadata is read once at startup and each answer allocates under 1 KB, far below what the instance's ordinary traffic uses.
    summary: The metadata is read once at startup and each answer is under 1 KB.
  overview: Add a `GET /health` endpoint to the service, a typed `health()` method to its client, an admin dashboard that shows the health metadata, and the endpoint's documentation, across the service, client and docs repositories.
  realistic_data: []
  repo_wide_effects: []
  schema_version: 2
  sizing: Three monitoring probes polling every 10 seconds, a load balancer checking every 5 seconds, and a handful of on-call engineers opening the dashboard during an incident, against a service serving about 200 requests a second.
  spike_findings: []
  ten_x: At 10x, about 11 health requests a second, the first thing an operator notices is a health answer that arrives late enough to look like an unhealthy instance, which `health-endpoint-p95-latency` covers. The response stays under 1 KB and reads nothing that grows, so no other cost moves.
  ten_x_summary: Probes see slower health answers once 40 pollers compete with ordinary traffic, covered by health-endpoint-p95-latency.
  workload: 'Three monitoring probes poll `GET /health` every 10 seconds and the load balancer checks it every 5 seconds per instance, across 4 instances: about 1.1 health requests a second, beside about 200 requests a second of ordinary traffic. Up to 5 on-call engineers open the dashboard during an incident, each view one health request. Each response carries the same build metadata, under 1 KB.'
planned_tasks:
- delivers: the endpoint
  depends_on: none
  location: examples/tasks/repo-plan-example/api.md
  task: 'feat(api): add /health endpoint'
  unit: Service
- delivers: the client method
  depends_on: the endpoint
  location: examples/tasks/repo-plan-example/client.md
  task: 'feat(client): add health() method'
  unit: Client library
- delivers: the page, and a person's approval of it
  depends_on: the endpoint
  location: examples/tasks/repo-plan-example/dashboard.md
  task: 'feat(admin): add dashboard'
  unit: Service
- delivers: the published description
  depends_on: none
  location: examples/tasks/repo-plan-example/docs.md
  task: 'docs(api): document /health'
  unit: Documentation
units:
- name: Service
  repository: some-service
  part: ''
  summary: The service gains the health endpoint, and its admin dashboard shows what that endpoint returns to viewers allowed to see it.
  reversible:
  - group: ''
    gist: ''
    items:
    - text: The admin page refuses a viewer without the `admin` role.
      title: Dashboard access
  decisions:
  - name: The health response
    justification: the client library, the dashboard and the documentation all read it, and the client library's own users are people we cannot list.
    gist: One response shape, published by the service and read by every other unit.
    show:
    - type: code
      language: json
      text: '{"status": "ok", "version": "1.4.2"}'
    details: []
- name: Client library
  repository: some-client
  part: ''
  summary: The client library gains a method that calls the endpoint.
  reversible: []
  decisions:
  - name: The `health()` method
    justification: the library is released, and every caller of a released method would have to change.
    gist: A new public method returning the parsed health response.
    show:
    - type: code
      language: diff
      text: |2-
         class Client:
        +    def health(self) -> Health: ...
    details: []
- name: Documentation
  repository: some-docs
  part: ''
  summary: The published documentation describes the endpoint that actually exists.
  reversible: []
  decisions: []
visual_changes: []
what: |-
  A health endpoint on the service, the client method that calls it, an admin page that
  shows what it returns, and the documentation for all three — each landing in the
  repository it belongs to.
why: |-
  Operators can already be told whether the service is up, but only from a terminal. The
  people who need that answer during an incident are reading raw JSON, or asking somebody
  who can.
-->
