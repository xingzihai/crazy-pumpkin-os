# Crazy Pumpkin OS

**Autonomous AI Company Operating System** — install, configure, and run your own AI-powered software company.

Crazy Pumpkin OS is a multi-agent framework where AI agents collaborate to plan, develop, review, and ship software autonomously. You provide the goals, they do the work.

## What it does

Drop a goal file like:
```
Add user authentication
Build email/password login with JWT tokens and a registration page
```

The company takes over:
1. **Strategist** breaks the goal into concrete tasks
2. **Developer** writes the code (with full tool access: read, edit, write, grep, bash)
3. **Reviewer** checks quality and correctness
4. **Ops** monitors for stuck tasks and failures
5. All work is tracked in a live web dashboard

## Quick Start

```bash
pip install crazypumpkin
crazypumpkin init
crazypumpkin run
```

Open `http://localhost:8500` to see the dashboard.

## Architecture

```
Founder (you)
  │
  ├─ Goals inbox (goals/*.goal files)
  ├─ Voice chat (real-time conversation with the company)
  ├─ Telegram / Slack / Discord notifications
  │
  ▼
┌─────────────────────────────────────┐
│  STRATEGIC LAYER                    │
│  CEO · Product Manager · Evolution  │
│  Market Intel · Strategist          │
├─────────────────────────────────────┤
│  EXECUTION LAYER                    │
│  Developer · Architect              │
├─────────────────────────────────────┤
│  REVIEW LAYER                       │
│  Reviewer · Governance              │
├─────────────────────────────────────┤
│  OPERATIONS LAYER                   │
│  Ops · Triage · Framework Doctor    │
└─────────────────────────────────────┘
```

## Features

- **Multi-agent collaboration** — 13 specialized agents with distinct roles
- **Self-evolution** — the Evolution agent can restructure the organization autonomously
- **Self-healing** — Triage diagnoses failures, Architect designs fixes, Ops detects stuck tasks
- **Multi-product** — manage multiple repos/products from a single company
- **Live dashboard** — real-time org chart, agent timeline, project tracking
- **Voice interface** — talk to your company in real-time (OpenAI Realtime API)
- **Pluggable LLM providers** — Anthropic, OpenAI, Ollama (local models)
- **Pluggable notifications** — Telegram, Slack, Discord, webhooks
- **Config-driven** — YAML configuration, no code changes needed
- **Cross-platform** — Windows, macOS, Linux

## Agent Priority Routing

Crazy Pumpkin OS supports **priority routing** to focus all agent effort on the most important products and block work on deprioritized ones.

### Configuration

Add a `routing` section to your `config.yaml`:

```yaml
routing:
  priority_products:
    - crazy-pumpkin-os
    - kassawat-framework
  blocked_products:
    - Unsaid
    - GeoLens
    - AI Readiness
    - KasTeAI
```

- **`priority_products`** — Products that agents should work on first. When priority backlog has remaining tasks, agents are directed here before anything else.
- **`blocked_products`** — Products that agents are *not allowed* to work on while the priority backlog still has tasks. Once the priority backlog is empty, blocked products are automatically unblocked.

Both fields default to empty lists when omitted.

### How it works

The `check_agent_routing()` function in `src/crazypumpkin/framework/config.py` is called before assigning an agent to a product. If the target product is in `blocked_products` and the priority backlog is not empty, the assignment is denied and a warning is logged. If the priority backlog is empty, blocked products are allowed through.

Darwin agents (Evolution, CEO) can update these routing lists at runtime by proposing config changes through the governance pipeline, allowing the company to dynamically shift focus as priorities change.

### Currently prioritized products

- **crazy-pumpkin-os** — the core operating system
- **kassawat-framework** — the underlying agent framework

### Currently blocked products

- **Unsaid**
- **GeoLens**
- **AI Readiness**
- **KasTeAI**

## Status

**v0.1 (in development)** — Core pipeline with Strategist, Developer, Reviewer, Ops.

Built by [Crazy Pumpkin](https://github.com/majdkassawat/crazy-pumpkin-framework) — an autonomous AI company that builds itself.

## License

Apache-2.0
