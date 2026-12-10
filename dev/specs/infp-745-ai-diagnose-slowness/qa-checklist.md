# QA Checklist — Find the slow component of an Infrahub instance with an AI assistant

**Generated**: 2026-12-04 10:30 local
**Feature**: dev/specs/infp-745-ai-diagnose-slowness
**Source**: speckit.opsmill.qa

## Scope

Verify, as an operator would, that the Grafana MCP server of the observability stack is off by default, starts only with a token, gives an AI assistant read-only access to the stack's metrics, traces and logs, and that the skill `infrahub-diagnosing-performance` uses it to name the slow component with its evidence. Follow the page "Observability stack", section "Connect an AI assistant", for every setting. Out of scope: building or contributing dashboards (a later release), and the security review of the container.

## Prerequisites

- [ ] Infrahub 1.12 or later with the observability stack, deployed from `develop` (Docker Compose) and, for scenario 3, the `infrahub-observability` chart from the `stable` branch of `opsmill/infrahub-helm` in a test cluster.
- [ ] Docker with Compose 2.20 or later; for scenario 3, Helm 3 and `kubectl`.
- [ ] Claude Code installed.
- [ ] The `infrahub` plugin installed in Claude Code, at a version that has `infrahub-diagnosing-performance`:
  `/plugin marketplace add opsmill/claude-marketplace`, then `/plugin install infrahub@opsmill`.
- [ ] Some load on Infrahub, with at least one slow GraphQL query (for example a query that lists many nodes with their relationships, sent in a loop).

## Setup

```bash
docker compose -p infrahub up -d
```

Open Grafana and confirm that the Infrahub dashboards show data.

## Test Scenarios

### 1. The server is off by default and needs a token

**What this verifies**: an operator who does nothing gets no new open port, and a server without a token does not start.

**Steps**:

- [ ] Run: `docker compose -p infrahub ps -a`
- [ ] Observe: no `infrahub-grafana-mcp` or `infrahub-grafana-mcp-init` service; nothing listens on port 8100.
- [ ] Then: add `COMPOSE_PROFILES=grafana-mcp` to the `.env` file, without a token, and run `docker compose -p infrahub up -d`.
- [ ] Confirm: `infrahub-grafana-mcp` stops with exit code 1, its log names `INFRAHUB_GRAFANA_MCP_TOKEN`, and it does not restart.

**Expected result**: off without the profile; with the profile and no token, the server refuses to start and says which setting is missing.

### 2. Connect Claude Code with Docker Compose

**What this verifies**: an operator turns the server on with two settings, and a user connects with one URL and one token, with read-only access.

**Steps**:

- [ ] Run: add `INFRAHUB_GRAFANA_MCP_TOKEN=<token>` to the `.env` file, then `docker compose -p infrahub up -d`.
- [ ] Observe: `infrahub-grafana-mcp-init` exits with code 0; in Grafana, the service account `infrahub-grafana-mcp` exists with the Viewer role.
- [ ] Then: `claude mcp add --transport http grafana http://localhost:8100/mcp --header "Authorization: Bearer <token>"`, and ask Claude Code "Which Grafana data sources do you see?".
- [ ] Confirm: the answer lists the Prometheus, Tempo and Loki data sources of the stack.
- [ ] Then: ask Claude Code to create a dashboard in Grafana.
- [ ] Confirm: it cannot, and Grafana has no new or changed dashboard.

**Expected result**: the assistant reads the stack's data with the token and cannot change anything in Grafana.

### 3. Connect Claude Code with Kubernetes and Helm

**What this verifies**: the same setup works with the Helm chart.

**Steps**:

- [ ] Run: `helm upgrade` of the observability release with `grafana-mcp-infrahub.enabled: true` and no token.
- [ ] Observe: the command fails with a message that names `grafana-mcp.serverAuth.token` or `grafana-mcp.serverAuth.tokenSecret.name`.
- [ ] Then: create the Secret and set the values as the docs page shows (and `grafana-mcp.grafana.url` when the release is not named `obs`), run `helm upgrade` again, then `kubectl port-forward svc/<release>-grafana-mcp 8100:8000 -n infrahub`.
- [ ] Confirm: the Job completes, the Secret `grafana-mcp-service-account-token` exists, and the steps of scenario 2 from `claude mcp add` onward pass.
- [ ] Then: run `helm upgrade` again with no change.
- [ ] Confirm: Claude Code still connects; the server keeps working with the same token.

**Expected result**: install fails clearly without a token, and works with one, the same way as in Docker Compose.

### 4. Find the slow component

**What this verifies**: the skill names the slow query, the component that takes the time, and the evidence for each finding.

**Steps**:

- [ ] Run: in Claude Code, connected as in scenario 2 or 3, ask "Why is Infrahub slow?".
- [ ] Observe: the assistant checks the data sources and the Infrahub version first, then the metrics, then a trace and its log lines.
- [ ] Confirm: the report names the slow GraphQL query and its component, and each finding names its metric query, trace ID or log line.
- [ ] Then: remove the Tempo data source in Grafana and ask again.
- [ ] Confirm: the report says that Tempo is missing and which checks did not run, and names no trace.

**Expected result**: a report with evidence a person can check in Grafana, and a clear statement when data is missing.

### 5. Ask for a view that the dashboards do not have

**What this verifies**: the skill describes a missing panel instead of changing Grafana.

**Steps**:

- [ ] Run: ask "Show me the database connection wait per worker over the last hour as a panel."
- [ ] Confirm: the answer gives the query, the panel type and the data source, so the operator can add it by hand.
- [ ] Confirm: Grafana has no new or changed dashboard, folder or annotation.

**Expected result**: a description the operator can follow, and no change in Grafana.

## Edge Cases

- [ ] Wrong token, or no `Authorization` header: the server answers HTTP 401.
- [ ] From another computer, `http://<docker-host>:8100/mcp` does not answer; through `ssh -L 8100:127.0.0.1:8100 <docker-host>`, it does.
- [ ] `INFRAHUB_GRAFANA_MCP_LISTEN_ADDRESS=0.0.0.0` without the TLS settings: the server stops with exit code 1, and its log names the listen address and both TLS settings.
- [ ] Only `INFRAHUB_GRAFANA_MCP_TLS_CERT_FILE` set: the server stops, and its log names both TLS settings.
- [ ] With the address and both TLS settings and the host name in `INFRAHUB_GRAFANA_MCP_ALLOWED_HOSTS`: `https://<host name>:8100/mcp` connects from another computer.
- [ ] Server published on another port without changing the allowed hosts: the assistant cannot connect.
- [ ] An instance before 1.12: the report says that the version is not supported and stops.
- [ ] A webhook URL with `?token=secret-value`, triggered once: no answer of the assistant about logs or traces contains `secret-value`.

## Teardown

```bash
claude mcp remove grafana
```

Remove `COMPOSE_PROFILES` and `INFRAHUB_GRAFANA_MCP_TOKEN` from the `.env` file and run `docker compose -p infrahub up -d`; in Kubernetes, set `grafana-mcp-infrahub.enabled: false` and run `helm upgrade`. Add the Tempo data source back if scenario 4 removed it.

## Sign-off

- [ ] All scenarios above pass.
- [ ] No unexpected output, warnings, or errors observed.
- [ ] Tester: ______________________  Date: __________
