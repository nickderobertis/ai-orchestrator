---
title: health-endpoint
status: todo
metadata:
  onepipeline.goal:
    text: Give the service a health endpoint operators can poll
  onepipeline.schema_version: 3
  "onetaskgraph.template": {"template":"onepipeline:plan-description","digest":"sha256:3b1e513429270ca53b2f2723c3eefcfd70c701d93f35f624a1ab110414b6f824","body_digest":"sha256:12adaaa7c5f2e8acb1df462e0579373d7e6791c96603a14f29a8675f82773136","answers_digest":"sha256:7aa3d7513697b7b8127c92a0e08264b5e64924cd833dc332536f22ba7d806b79"}
  orchestrator.plan-budgets:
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
    overview: Give the service a `GET /health` endpoint returning its build metadata, so operators can poll an instance for its health and version instead of learning from user reports that a deploy went wrong.
    realistic_data: []
    repo_wide_effects: []
    schema_version: 2
    sizing: Three monitoring probes polling every 10 seconds and one load balancer checking every 5 seconds, against a service already serving about 200 requests a second.
    spike_findings: []
    ten_x: At 10x, about 11 health requests a second, the first thing an operator notices is a health answer that arrives late enough to look like an unhealthy instance, which `health-endpoint-p95-latency` covers. The response stays under 1 KB and reads nothing that grows, so no other cost moves.
    ten_x_summary: Probes see slower health answers once 40 pollers compete with ordinary traffic, covered by health-endpoint-p95-latency.
    workload: 'Three monitoring probes poll `GET /health` every 10 seconds and the load balancer checks it every 5 seconds per instance, across 4 instances: about 1.1 health requests a second in total, beside about 200 requests a second of ordinary traffic. Each response carries the same build metadata, under 1 KB, fixed when the instance starts.'
  "onepipeline.user_words": {"session":"example-manager-session","quotes":["Give the service a health endpoint operators can poll for its build and version."]}
---
Give the service a `GET /health` endpoint returning its build metadata, so operators can poll an instance for its health and version instead of learning from user reports that a deploy went wrong.

## The user's words

These quotes are the user's own words, and they bind absolutely. A context line is the
manager's paraphrase of what the user was replying to, there only so the reply can be
understood, and it never binds. The rest of this document restates the user's words and the
manager's guidance; that guidance is a strong default that yields wherever it conflicts with
the user's words. Raise such a conflict to the manager, and never settle it silently.

> Give the service a health endpoint operators can poll for its build and version.

## Manager guidance

This is the manager's guidance, verbatim. It is a suggestion only: it yields wherever a
better way reaches the user's words, except for any part the user's words confirm, which
binds.

One small endpoint in the service, with a test that requests it.

## Budgets

**What we're sizing for.** Three monitoring probes polling every 10 seconds and one load balancer checking every 5 seconds, against a service already serving about 200 requests a second.

### Workload

Three monitoring probes poll `GET /health` every 10 seconds and the load balancer checks it every 5 seconds per instance, across 4 instances: about 1.1 health requests a second in total, beside about 200 requests a second of ordinary traffic. Each response carries the same build metadata, under 1 KB, fixed when the instance starts.

### At 10x realistic usage

**Probes see slower health answers once 40 pollers compete with ordinary traffic, covered by health-endpoint-p95-latency.**

At 10x, about 11 health requests a second, the first thing an operator notices is a health answer that arrives late enough to look like an unhealthy instance, which `health-endpoint-p95-latency` covers. The response stays under 1 KB and reads nothing that grows, so no other cost moves.

### Checklist

- **latency:** covered by `health-endpoint-p95-latency`.
- **quota and rate-limit headroom:** not budgeted. n/a because the endpoint calls no rate-limited service: it answers from metadata held in memory since startup.
- **scaling with data:** not budgeted. n/a because the response is the same build metadata whatever the service stores, under 1 KB, so nothing it returns grows with data.
- **spend:** not budgeted. n/a because the endpoint calls no paid service and adds about one request a second to instances already provisioned for 200.
- **resource use:** not budgeted. n/a because the metadata is read once at startup and each answer allocates under 1 KB, far below what the instance's ordinary traffic uses.

### Repo-wide effects


### Realistic data

This plan makes no data realistic.

### Spike findings

No spike finding changed this plan.


<!-- onetaskgraph:template-answers
check_runtime_summary: null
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
manager_guidance: One small endpoint in the service, with a test that requests it.
overview: Give the service a `GET /health` endpoint returning its build metadata, so operators can poll an instance for its health and version instead of learning from user reports that a deploy went wrong.
realistic_data: []
repo_wide_effects: []
schema_version: 2
sizing: Three monitoring probes polling every 10 seconds and one load balancer checking every 5 seconds, against a service already serving about 200 requests a second.
spike_findings: []
ten_x: At 10x, about 11 health requests a second, the first thing an operator notices is a health answer that arrives late enough to look like an unhealthy instance, which `health-endpoint-p95-latency` covers. The response stays under 1 KB and reads nothing that grows, so no other cost moves.
ten_x_summary: Probes see slower health answers once 40 pollers compete with ordinary traffic, covered by health-endpoint-p95-latency.
user_words:
- quote: Give the service a health endpoint operators can poll for its build and version.
workload: 'Three monitoring probes poll `GET /health` every 10 seconds and the load balancer checks it every 5 seconds per instance, across 4 instances: about 1.1 health requests a second in total, beside about 200 requests a second of ordinary traffic. Each response carries the same build metadata, under 1 KB, fixed when the instance starts.'
-->
