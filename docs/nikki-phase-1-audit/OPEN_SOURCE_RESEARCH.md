# Open-Source Research

- **Date of research:** 2026-12-16.
- **Method:** web search, then each project's official repository or documentation page read the same day. Facts marked *(third-party)* come from secondary write-ups and were not confirmed on the official page.
- **Caveats:** GitHub pages showed commit counts but no visible release dates, so "maintenance" below means "commit count shown on 2026-12-16", not a release cadence.
- **Rule applied:** no project is copied into Nikki. The question for each is which engineering pattern is worth reusing, and whether Nikki already has an equivalent.

## Summary

| Project | What it is | License | Adopt the runtime? | Pattern worth reusing | Nikki equivalent today |
|---|---|---|---|---|---|
| OpenClaw | Self-hosted personal assistant gateway (Node) | MIT | **No** | Human-readable memory file; markdown skills; pairing approval for new senders | Facts in SQLite with no readable view; Python skills in `agent/skills/` |
| Hermes Agent | Nous Research's self-improving agent (Python) | MIT | **No** | **FTS5 session search**; small user-profile file; cron with delivery; command approval | SQLite 3.53.1 with FTS5 available but unused; agent policy + approvals |
| Letta | Stateful agents with self-managed memory | Apache-2.0 | **No** | **Core memory block**, a small always-in-context profile the agent edits; archival memory behind tools | Last 20 facts injected; no curated block |
| MindRoom | Multi-agent runtime on Matrix | Apache-2.0 (SaaS part BSL 1.1) | **No** | One-tap approvals; durable turn state on disk | Approvals exist; turn state in memory |
| Mem0 | Memory layer for agents | Apache-2.0 | **No** | **Reconcile step** (ADD/UPDATE/DELETE/NOOP) and keeping history of superseded memories | Append-only facts |
| Memo (jagoff/memo) | Local-first memory for coding agents | MIT | **No** | Markdown as source of truth with a **rebuildable SQLite index**; "as-of" queries | SQLite is the source of truth |
| LangGraph | Graph-based agent framework | MIT | **No** | **Checkpoint per step** keyed by a thread id; `interrupt()` and resume for approvals | `agent_tasks` + `plan_json` + events; no step-level resume |
| Temporal | Durable execution platform | MIT | **No** | Idempotent activities, retries with backoff, durable timers, reconcile on start | 60 s tick + JSON reminders |
| Playwright | Browser automation | Apache-2.0 | **Keep** (1.65.2 installed) | Tracing for failure diagnosis | Used by the agent browser |
| MCP | Protocol for tools and context | Open specification | **Keep** (SDK 2.3.0 installed) | Elicitation; Tasks extension for long-running work | MCP client + 6 servers |

## 1. OpenClaw

- **Source:** <https://github.com/openclaw/openclaw> (read 2026-12-16); <https://agentic-ai.readthedocs.io/en/latest/AgentPlatforms/openclaw/> *(third-party)*.
- **Architecture:** a single-operator Gateway that connects models, tools, messaging channels and companion apps. A pnpm workspace. The README requires Node 24.16.0+ or 26.1.0+.
- **Memory:** the README says "State, memory, and credentials live on your hardware." A third-party guide describes a three-tier file layout under `~/.openclaw/workspace`, with long-term facts in `MEMORY.md` and memory search exposed as a tool *(third-party)*.
- **Execution and tools:** skills are `SKILL.md` files, with a public registry (ClawHub) of 3,000+ community skills *(third-party)*.
- **Scheduling:** cron is a built-in tool *(third-party)*.
- **Permissions:** "Tools run on the host for the main session unless you configure sandboxing." Unknown senders on direct-message channels must be paired and approved.
- **Recovery:** not stated.
- **Resources:** a Node runtime plus a gateway service.
- **Maintenance:** very active (143,838 commits on main); developed by the OpenClaw Foundation.
- **Limitations for Nikki:** wrong shape (multi-channel gateway, Node); a large third-party skill surface is a supply-chain risk; host-level tool execution by default.
- **Reusable pattern:** a **human-readable memory view** the user can read and edit, and **pairing before trusting a new input channel**.

## 2. Hermes Agent

- **Sources:** <https://github.com/NousResearch/hermes-agent>; <https://hermes-agent.nousresearch.com/docs>; <https://betterstack.com/community/guides/ai/hermes-agent.md> *(third-party)*.
- **Architecture:** a Python agent (the installer brings Python 3.14, Node.js, ripgrep and FFmpeg). Six terminal back ends, including Docker.
- **Memory:** "Agent-curated memory with periodic nudges" and "FTS5 session search with LLM summarization". Markdown `MEMORY.md` and `USER.md` files *(third-party)*.
- **Scheduling:** "Built-in cron scheduler with delivery to any platform."
- **Permissions:** command approval, DM pairing, container isolation (from the security documentation link).
- **Recovery:** not stated.
- **Resources:** claims to run on "a $5 VPS".
- **Maintenance:** very active (89,986 commits). License MIT.
- **Reusable pattern:** **SQLite FTS5 over past sessions**, which answers "continue where we stopped" lexically without embeddings and suits a CPU-only machine. A short user-profile document.

## 3. Letta (formerly MemGPT)

- **Sources:** <https://github.com/letta-ai/letta>; <https://docs.letta.com/guides/agents/architectures/memgpt>; <https://zby.github.io/commonplace/agent-memory-systems/reviews/letta/> *(third-party)*.
- **Architecture:** the README now says active source is in `letta-ai/letta-code` (`npm install -g @letta-ai/letta-code`), and the archive branch holds "the retired Letta V1 API server". Self-hosting is via `letta server`.
- **Memory:** two tiers. **Core memory** consists of labelled blocks (human, persona, custom) in the context window, which the agent edits with tools. **Archival memory** sits outside the context, reached through insert and search tools.
- **Resources:** production deployments use PostgreSQL, Redis and external vector search *(third-party)*. The self-managing approach "requires capable models" *(third-party)*.
- **Maintenance:** active, but **the project has pivoted** (V1 server retired), which is a stability risk for anyone embedding it. License Apache-2.0.
- **Reusable pattern:** a **small, curated core block** (user profile, current work, top preferences), always in context and edited deliberately, instead of "the last 20 facts". This is what makes Scenario C robust on a small model.

## 4. MindRoom

- **Sources:** <https://github.com/mindroom-ai/mindroom>; <https://pypi.org/project/mindroom/>.
- **Architecture:** a multi-agent runtime on Matrix. Each agent is a Matrix account. Python 3.13–3.14 with `uv`; the dashboard needs Node.js 24 and Bun; **a Matrix homeserver is required**.
- **Memory:** "Mem0 + ChromaDB, stored on your disk". Conversation history lives in Matrix threads.
- **Scheduling:** "one-time and local-time cron scheduled tasks", background watchers, HTTP triggers.
- **Permissions:** "One-tap approval for the actions you choose." Container workers have "no access to the primary process's secrets."
- **Recovery:** "session history and turn state are durable on disk."
- **Maintenance:** active (7,989 commits). Apache-2.0; `saas-platform/` is under BSL 1.1.
- **Limitations for Nikki:** the Matrix dependency and multi-agent design add infrastructure with no benefit to a single-user desktop companion.
- **Reusable pattern:** **workers that run tools do not get the main process's secrets.** This is exactly the S1 fix in [SECURITY_AUDIT.md](SECURITY_AUDIT.md). Turn state persisted on disk.

## 5. Mem0

- **Sources:** <https://github.com/mem0ai/mem0>; <https://pypi.org/pypi/mem0ai>; <https://dev.to/mukesh_13/mem0-auto-resolves-memory-conflicts-for-you-until-it-silently-deletes-one-you-still-need-4f4m> *(third-party)*; <https://zby.github.io/commonplace/sources/mem0-memory-layer> *(third-party)*.
- **Architecture:** a Python/TypeScript library and a self-hosted server (docker compose; auth on by default). The defaults are a hosted LLM (`gpt-5-mini`) and embedder (`text-embedding-3-small`).
- **Memory:** multi-level (user, session, agent).
  - The earlier pipeline reconciled each new fact against stored ones with an LLM deciding **ADD, UPDATE, DELETE or NOOP** *(third-party)*.
  - The README describes a "New Memory Algorithm (April 2026)". Third-party summaries say it is single-pass **ADD-only** extraction. The PyPI page notes that the published benchmark scores reflect the managed platform, not the open-source SDK.
- **Known limitation:** the LLM resolver can delete a memory the user still needs (DEV post); its history feature is the recovery path.
- **Maintenance:** active (2,688 commits). Apache-2.0.
- **Limitations for Nikki:** needs an LLM call (and an embedder) per write, which is expensive on CPU. Conflict resolution delegated to an LLM is exactly where the failures are reported.
- **Reusable pattern:** an **explicit reconcile step with recorded history.** For Nikki it should be **rule-based** for the cases that matter: single-valued predicates (name, city, employer), change words ("now", "instead", "switched to", "no longer"), and same-category preferences. Ask the user when unsure, and keep superseded rows instead of deleting them.

## 6. Memo

- **Ambiguity:** "Memo" does not name one well-known project. The closest match is **jagoff/memo** (<https://github.com/jagoff/memo>). Other candidates exist (e.g. MemOS, <https://github.com/memtensor/memos>). **Please confirm if a different project was meant.**
- **Architecture:** Python ≥ 3.13; Apple MLX + `sqlite-vec`; installed as a uv tool, with pipx or Homebrew.
- **Memory:** "Markdown is the source of truth." SQLite is "a derived index that rebuilds from the files". Encrypted secret storage. Point-in-time ("as-of") queries.
- **Scheduling:** a "7-phase nightly pipeline" (`memo dream run`) and several daemons (launchd/systemd).
- **Permissions:** "Normal startup is fully offline"; remote update checks are opt-in.
- **Resources:** full support only on macOS Apple Silicon; Linux has a CPU back end; **first install pulls ~8 GB of models**; Windows not listed.
- **Maintenance:** active (v4.16.0, 1,740 commits). MIT.
- **Reusable pattern:** **an index that can always be rebuilt from a readable source.** For Nikki, the inverse makes sense: keep SQLite as the source of truth, and make **FTS indexes rebuildable** from it, plus a readable export for the memory inspector.

## 7. LangGraph

- **Sources:** <https://github.com/langchain-ai/langgraph>; <https://docs.langchain.com/oss/python/langgraph/persistence>; <https://docs.langchain.com/oss/python/langgraph/durable-execution>; <https://docs.langchain.com/oss/python/langgraph/checkpointers>.
- **Architecture:** agents as graphs of steps, with state saved by a **checkpointer** after each step, keyed by `thread_id`.
- **Persistence:** `SqliteSaver` (package `langgraph-checkpoint-sqlite`) is described as local file storage for development; `PostgresSaver` is recommended for production.
- **Human-in-the-loop:** `interrupt()` pauses; `Command` resumes with updated state; resuming needs the checkpointer and the thread id.
- **Durability modes:** three, from "exit" (persist only when execution ends or is interrupted) up to synchronous.
- **Maintenance:** active (7,424 commits). MIT.
- **Limitations for Nikki:** adopting it means rewriting `TaskRunner` (2,621 lines) and pulling in the LangChain ecosystem, for a capability Nikki can get with a step-checkpoint column.
- **Reusable pattern:** **write a checkpoint after every agent step** (completed step index, last observation summary, pending approval id), so `resume_task` continues from the last verified step instead of re-planning from scratch. Treat an approval wait as an interrupt with durable state.

## 8. Temporal

- **Sources:** <https://github.com/temporalio/temporal>; <https://docs.temporal.io/self-hosted-guide.md>; <https://pypi.org/project/temporalio>; <https://temporal.io/blog/python-sdk-the-release>.
- **Architecture:** a durable execution platform (Go server; SDKs including Python, MIT). It "automatically handles intermittent failures, and retries failed operations."
- **Resources:** local development uses `temporal server start-dev` (a single binary). Production self-hosting needs a persistence store and visibility configuration (see the self-hosted guide).
- **Maintenance:** active (10,516 commits). MIT.
- **Limitations for Nikki:** an always-on server, a workflow and activity programming model, and deployment complexity, all for one user's reminders and tasks. See the decision in [REMINDER_FEASIBILITY.md §2](REMINDER_FEASIBILITY.md#2-is-a-simple-persistent-db-backed-scheduler-enough).
- **Reusable patterns:** **idempotent activities**, **at-least-once delivery with dedupe**, **durable timers** (a `due_at` row), and **reconcile on worker start**.

## 9. Playwright

- **Sources:** <https://github.com/microsoft/playwright-python>; <https://playwright.dev/python/docs/release-notes>; <https://newreleases.io/project/pypi/playwright/release/1.66.0>.
- **Status:** Apache-2.0. The README pins Chromium 160, WebKit 27.2 and Firefox 162. Releases in 2026 added `connect_over_cdp` options (`no_defaults` in 1.60, `artifacts_dir` in 1.61, extension URLs in 1.66).
- **In Nikki:** 1.65.2 is installed and drives the agent browser (`agent/browser_session.py`) and the user's browser via CDP (`agent/user_browser.py`).
- **Recommendation:** keep it. To diagnose the 4 "couldn't read any of the pages" failures ([ACTION_EXECUTION_AUDIT.md §2](ACTION_EXECUTION_AUDIT.md#2-agent-architecture-computer-use)), record a Playwright trace when a task fails (opt-in, local only).

## 10. Model Context Protocol (MCP)

- **Sources:** <https://modelcontextprotocol.io/specification/latest>; <https://modelcontextprotocol.io/specification/2025-11-25/changelog>; <https://modelcontextprotocol.io/specification/2026-07-28/changelog>; <https://workos.com/blog/mcp-2025-11-25-spec-update>; <https://aws.amazon.com/blogs/opensource/shaping-the-future-of-mcp-aws-commitment-and-vision>.
- **Status:**
  - The latest specification schema is dated **2026-07-28**.
  - Revision 2025-11-25 added experimental **Tasks** (call now, fetch later), URL-mode **elicitation** and authorization discovery improvements. The latest revision moved Tasks into an **opt-in extension** with durable handles.
  - Elicitation (the server asks the user for input) is a client feature.
  - AWS describes MCP as having moved under the Linux Foundation; the governance body was not confirmed on the spec page itself.
- **In Nikki:** MCP SDK 2.3.0; client (`core/mcp/client.py`), connection manager, tool registry, executor with security gate, 6 in-repo servers.
- **Recommendation:** keep MCP as the boundary for out-of-process tools. Do not re-architect around it. If Nikki is later exposed *as* an MCP server, the Tasks extension fits agent tasks. Elicitation fits approvals for MCP-hosted tools.

## What this research changes

1. **No framework adoption is justified.** Each candidate either requires infrastructure that does not fit an 8 GB single-user desktop (Temporal, Letta's server, MindRoom's Matrix), needs an LLM call per memory write (Mem0), or would replace working code (LangGraph).
2. **Five small patterns are worth implementing**, each with a clear user benefit:

   | Pattern | Origin | User benefit |
   |---|---|---|
   | Reconcile-and-supersede for facts | Mem0 | Scenario C updates correctly |
   | Curated core profile block | Letta, Hermes `USER.md` | Small models answer preference questions reliably |
   | FTS5 search over past turns and journal | Hermes | Scenario B and "what about X" without embeddings |
   | Durable outbox + reconcile on start | Temporal | Reminders are never lost |
   | Step checkpoints + secret-free tool workers | LangGraph, MindRoom | Interrupted tasks resume; S1 closed |
