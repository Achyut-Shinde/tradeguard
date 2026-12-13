<div align="center">

# 🛡️ TradeGuard AI

### Who's really behind your supplier?

**Agentic GraphRAG for sanctions screening.** Before a bank pays a foreign supplier, TradeGuard walks the supplier's ownership chain in a knowledge graph, applies the US OFAC 50% rule, and proves its answer with the chain itself.

<br/>

![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)
![LangChain](https://img.shields.io/badge/LangChain-1C3C3C?style=for-the-badge&logo=langchain&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-Agentic_workflows-1C3C3C?style=for-the-badge&logo=langgraph&logoColor=white)
![Neo4j](https://img.shields.io/badge/Neo4j-Knowledge_Graph-4581C3?style=for-the-badge&logo=neo4j&logoColor=white)
![Azure OpenAI](https://img.shields.io/badge/Azure_OpenAI-GPT--6_Luna-0078D4?style=for-the-badge&logo=openai&logoColor=white)

![GraphRAG](https://img.shields.io/badge/GraphRAG-Retrieval_on_a_graph-0F766E?style=flat-square)
![Agentic AI](https://img.shields.io/badge/Agentic_AI-Tool--calling_agents-0F766E?style=flat-square)
![Human in the loop](https://img.shields.io/badge/Human--in--the--loop-interrupt()-0F766E?style=flat-square)
![Structured output](https://img.shields.io/badge/LLM-Structured_output_%2B_validators-0F766E?style=flat-square)
![Embeddings](https://img.shields.io/badge/Embeddings-text--embedding--3--small-0F766E?style=flat-square)
![Data](https://img.shields.io/badge/Data-OpenSanctions-B45309?style=flat-square)
![Tests](https://img.shields.io/badge/tests-89_passing-15803D?style=flat-square)

<br/>

**Rules decide · the LLM explains · code checks the LLM · a human signs off**

</div>

---

## 📌 Contents

- [The problem](#-the-problem)
- [How it works](#-how-it-works)
- [The 50% rule in one picture](#-the-50-rule-in-one-picture)
- [The knowledge graph](#-the-knowledge-graph)
- [The screening agent](#-the-screening-agent-langgraph)
- [The chat assistant](#-the-chat-assistant)
- [Results](#-results)
- [Trust and safety by design](#-trust-and-safety-by-design)
- [Getting started](#-getting-started)
- [Project structure](#-project-structure)
- [Data and limitations](#-data-and-limitations)

---

## 🎯 The problem

Sanctioned people rarely appear on an invoice. They hide **behind** the supplier: through a holding company, a second holding company, a trust. Under the US **OFAC 50% rule**, a company is blocked when blocked owners hold **50% or more** of it in total, even if the company itself is on no list.

Checking that by hand means reading registries layer by layer, adding percentages, and writing it all up for an auditor. It takes hours per supplier. TradeGuard does it in a fraction of a second, explains it in plain language, and hands the final call to a compliance officer.

| Verdict | When | Risk score |
|:--|:--|:--:|
| 🟥 **BLOCKED** | The supplier is listed, or blocked owners hold ≥ 50% | 90 – 100 |
| 🟨 **REVIEW** | Linked, but the share is unknown, conflicting, or the name match is weak | 40 – 89 |
| 🟩 **CLEAR** | No sanctioned owner found within 3 ownership levels | 0 – 39 |

> **Unknown is never clean.** One in three ownership links in the data has no percentage. When the maths can't prove the share is under 50%, the answer is REVIEW, with the reason.

---

## 🧭 How it works

Two phases, the same shape as a classic GraphRAG system: **index once**, then **retrieve → reason → verify → review → export** for every deal.

```mermaid
flowchart TB
    subgraph IDX["① Indexing · offline, once"]
        direction LR
        CSV["OpenSanctions records<br/>223k entities · 114k live<br/>ownership links · 214k listings"]
        CLEAN["6 cleaning rules<br/>duplicates · over 100% · 0% ·<br/>ranges · role conflicts"]
        FLAGS["Load the graph +<br/>pre-compute 50% flags<br/>3 levels up"]
        MEMO["Past-case memos<br/>(synthetic)"]
        LESSON["LLM extracts lessons<br/>silver → officer → gold"]
        DESC["Entity descriptions"]
        T2G["LLM text → graph<br/>SUGGESTED_LINK, unreviewed"]
        CSV --> CLEAN --> FLAGS
        MEMO --> LESSON
        DESC --> T2G
    end

    KG[("Neo4j knowledge graph<br/>+ vector index")]

    subgraph RUN["② Per deal · online"]
        direction LR
        RET["GraphRAG retrieval<br/>name match · ownership<br/>walk · evidence · lessons"]
        RULES["Rules engine<br/>50% maths · verdict · score"]
        LLM["LLM drafts findings<br/>+ critic"]
        CHECK["Code validators<br/>every ID and % checked"]
        HUMAN{{"Officer review<br/>approve / override"}}
        OUT["PDF report<br/>+ audit log"]
        RET --> RULES --> LLM --> CHECK --> HUMAN --> OUT
    end

    IDX ==> KG
    KG <==>|"query the graph"| RUN

    classDef store fill:#0f766e,stroke:#0f766e,color:#ffffff
    classDef human fill:#b45309,stroke:#b45309,color:#ffffff
    class KG store
    class HUMAN human
```

---

## 🧮 The 50% rule in one picture

A worked example with a fictional supplier, **Kestrel Trading**:

```mermaid
flowchart BT
    A["Owner A<br/>on the OFAC SDN list"]
    X["Listed party"]
    B["Owner B<br/>60% owned by a listed party<br/>→ itself blocked"]
    K["Kestrel Trading (supplier)<br/>blocked share = 30% + 25% = 55%<br/>BLOCKED · score 96"]

    A -->|"owns 30%"| K
    X -->|"owns 60%"| B
    B -->|"owns 25%"| K

    classDef listed fill:#b91c1c,stroke:#7f1d1d,color:#ffffff
    classDef blocked fill:#fee2e2,stroke:#b91c1c,color:#7f1d1d
    classDef verdict fill:#111827,stroke:#b91c1c,color:#ffffff,stroke-width:2px
    class A,X listed
    class B blocked
    class K verdict
```

- **Blocked shares are added, not multiplied.** Owner B is blocked, so all of B's 25% counts: 30% + 25% = **55% → BLOCKED**. (Multiplying, 30% + 25% × 60% = 45%, would wrongly clear it.)
- If B's percentage were missing, the total *could* be over 50%, so the verdict becomes **REVIEW**.
- Only **live** ownership links count. Ended links are kept as history; model-suggested links never count.

---

## 🕸️ The knowledge graph

```mermaid
flowchart LR
    O["Entity<br/>Company · Person · Organization · Vessel · …"]
    S["Entity (supplier)"]
    L["Listing"]
    AU["Authority"]
    P["Program"]
    C["Country"]
    PC["PastCase"]
    RP["RiskPattern<br/>(lesson + embedding)"]

    O -->|"OWNS<br/>pct_low · pct_high · status · record_id · sources"| S
    O -.->|"SUGGESTED_LINK<br/>exact quote · reviewed = false"| S
    O -->|"RELATED_TO"| S
    S -->|"LISTED_IN"| L
    L -->|"ISSUED_BY"| AU
    L -->|"UNDER_PROGRAM"| P
    S -->|"IN_COUNTRY"| C
    PC -->|"SHOWS"| RP
```

| | |
|:--|:--|
| **Entities** | 223,195 (companies, people, organisations, vessels, aircraft, …) |
| **Ownership links** | 113,716 live · 89,028 ended (history only) |
| **Listings** | 214,066, each mapped to an authority and programme |
| **Pre-computed** | `us50_*` (OFAC SDN) and `any50_*` (any list) on every company |
| **Hidden exposure found** | **3,060** companies on no list are blocked through OFAC ownership chains |
| **Every fact keeps its source** | record ID, dataset, source URL, dates, data snapshot date |

The graph is also the main screen of the web app: an interactive 3D map of the ownership network (≈2,500 records and links), coloured by sanction status, where every node can be searched, focused, and asked about.

---

## 🤖 The screening agent (LangGraph)

One run per deal. State is checkpointed in SQLite, so a screening can pause for the officer and resume hours later.

```mermaid
flowchart TD
    START(["Deal: supplier, country, goods"]) --> M["match_supplier<br/>fulltext + fuzzy match, ties → worst case"]
    M --> R["apply_rules<br/>walk owners 3 levels · 50% maths · verdict · score"]
    R --> G["gather_context<br/>evidence · listings · gold lessons (vector search)"]
    G --> D["draft_findings<br/>LLM → structured output (pydantic)"]
    D --> C["critic<br/>LLM reviews the draft"]
    C --> V{"validate<br/>IDs and numbers match the facts?"}
    V -->|"no · retry ≤ 2"| D
    V -->|"yes, or out of retries"| F["finalize<br/>keep passing findings, withhold the rest"]
    F --> H[["officer_review<br/>interrupt() · human decision"]]
    H -->|"approve, or override + reason"| S["save_report<br/>JSON · PDF · decision log"]
    S --> END(["Report"])

    classDef llm fill:#ede9fe,stroke:#6d28d9,color:#3b0764
    classDef code fill:#ccfbf1,stroke:#0f766e,color:#134e4a
    classDef human fill:#fef3c7,stroke:#b45309,color:#78350f
    class D,C llm
    class M,R,G,V,F,S code
    class H human
```

**Purple** steps use the LLM. **Teal** steps are deterministic code. The **amber** step is a person. The PDF report runs 6–8 pages: verdict, risk gauge, KPI scorecard, ownership map, blocked-share chart, findings, recommended actions, and a full audit trail.

---

## 💬 The chat assistant

A tool-calling agent that answers in plain English and only ever quotes numbers produced by code.

```mermaid
flowchart TB
    U(["User message"]) --> GR["Guardrails<br/>clean · length · injection · topic scope"]
    GR --> AG["agent<br/>LLM with tools"]
    AG <==>|"tool calls"| TOOLS
    AG --> REM["remember<br/>running summary"]
    REM --> OUT(["Streamed answer<br/>output scrubbed"])

    subgraph TOOLS["Tools: every number comes from code"]
        direction TB
        T1["screen_supplier"]
        T2["search_entities · entity_details"]
        T3["ownership_chain"]
        T4["ask_graph<br/>Text2Cypher, read-only + LIMIT"]
        T5["past_case_lessons"]
        T6["recall_past_chats<br/>embedding search"]
        T7["create_screening_report<br/>runs the screening agent"]
        T8["submit_officer_decision<br/>admin accounts only"]
        T1 ~~~ T2 ~~~ T3 ~~~ T4
        T5 ~~~ T6 ~~~ T7 ~~~ T8
    end
```

**Memory in four layers:** the messages of the current chat (checkpoint) → a running summary once the chat gets long → the deal in focus pinned to the prompt → every saved chat embedded, so earlier conversations can be recalled by meaning.

---

## 📊 Results

Evaluated on **110 test deals**: real suppliers from the data, with synthetic deal details. Names are typed three ways: exact, legal form dropped, or with a typo.

| Metric | Result | |
|:--|:--:|:--|
| **Catch rate** (listed + chain-blocked → BLOCKED) | **100%** | 50 / 50, no blocked supplier slipped through |
| **Independent signal** (OpenSanctions "controlled by sanctioned" tag flagged) | **96%** | 24 / 25, a tag our rules never saw |
| **False alarm** (clean + unknown not CLEAR) | **11.4%** | down from 37% after the evaluation exposed two bugs |
| **Name-match accuracy** | **99%** | exact 100 · no legal form 100 · typo 97 |
| **Rules check time** | **0.023 s** | mean per supplier (p95 0.034 s) |
| **LLM findings passing the code checks** | **35 / 35** | 0 withheld, ~36 s per deal including the critic |

---

## 🔒 Trust and safety by design

| Principle | How it's enforced |
|:--|:--|
| **Rules decide, the LLM explains** | Every percentage, sum, verdict and score is computed in pure, unit-tested Python. The LLM only quotes numbers it's given. |
| **Code checks the LLM** | Validators reject any finding whose record IDs or numbers don't match the retrieved context. A failing finding is retried (≤ 2), then withheld and shown as withheld. |
| **Human in the loop** | LangGraph `interrupt()` pauses every report. Only an admin account can approve or override, and an override needs a reason. |
| **Grounded memory** | Lessons from past cases start as *silver* and are used only after an officer approves them (*gold*). Model-suggested graph links carry their exact source quote and never enter the 50% maths. |
| **Prompt-injection defence** | Source data goes in as untrusted user content, never into the system prompt. Injection patterns get a fixed refusal, off-topic questions are declined, and output is scrubbed. |
| **Safe graph Q&A** | Text2Cypher queries are checked to be read-only and bounded with `LIMIT` before they run. |
| **Access control** | Sign-in with salted scrypt password hashes, HttpOnly session cookies, two roles (admin / user), private chats per account, and rate limits per IP and per account. |

---

## 🚀 Getting started

**Requirements:** Python 3.12 with [uv](https://docs.astral.sh/uv/), Neo4j 5.26 + APOC (Docker or local), Node.js 22+ for the web app, and an Azure OpenAI (or OpenAI) deployment of a chat model and `text-embedding-3-small`.

```bash
# 1. Configure: copy the template, then fill in Neo4j + Azure OpenAI values
cp backend/.env.example backend/.env

# 2. Start Neo4j
docker compose --env-file backend/.env up -d

# 3. Install and check the setup (--llm makes one tiny model call)
cd backend && uv sync && uv run python -m scripts.check_setup --llm

# 4. Build the knowledge graph from the CSVs in data/ (~10 min)
uv run python -m scripts.build_graph --reset

# 5. Past-case lessons: extract, then approve
uv run python -m scripts.build_memory memory && uv run python -m scripts.build_memory approve --all

# 6. Create sign-in accounts (there is no sign-up page)
uv run python -m scripts.manage_users add you@example.com --role admin

# 7. Run the API and the web app
uv run uvicorn app.main:app --reload            # http://localhost:8000
cd ../frontend && npm install && npm run dev     # http://localhost:5173
```

**Evaluate and test**

```bash
cd backend && uv run python -m scripts.make_demo_deals && uv run python -m scripts.evaluate
cd backend && uv run pytest                      # rules, validators and guardrails run without Neo4j or the LLM
```

<details>
<summary><b>Key settings</b> (<code>backend/.env</code>)</summary>

| Setting | Purpose |
|:--|:--|
| `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_API_VERSION` | Azure OpenAI connection (used whenever endpoint + key are set) |
| `AZURE_OPENAI_CHAT_DEPLOYMENT` / `AZURE_OPENAI_EMBEDDING_DEPLOYMENT` | Deployment names for the chat model and the embeddings |
| `OPENAI_API_KEY` | Fallback provider when Azure isn't configured |
| `NEO4J_URI`, `NEO4J_PASSWORD` | Knowledge graph connection |
| `MAX_AGENT_RETRIES`, `OWNERSHIP_MAX_DEPTH` | Agent retries (2) and ownership levels walked (3) |
| `APP_ENV`, `FRONTEND_ORIGINS`, `COOKIE_SECURE`, `TRUST_PROXY` | Web hardening for production |

Without an AI key, every LLM step falls back to fixed wording and says so; the rules and the verdict are unchanged.
</details>

---

## 🗂️ Project structure

```text
tradeguard/
├── backend/
│   ├── app/
│   │   ├── indexing/     # cleaning rules, graph loader, 50% flags, lessons, text → graph
│   │   ├── rules/        # 50% rule, verdict, risk score: pure Python, unit-tested
│   │   ├── retrieval/    # entity matching, ownership walk, evidence, Text2Cypher Q&A
│   │   ├── workflows/    # LangGraph: screening agent, lessons flow, chat agent
│   │   ├── checks/       # validators: every ID and number the LLM writes
│   │   ├── guardrails/   # injection patterns, topic scope, output scrub
│   │   ├── chat/         # chat tools, saved chats with embeddings
│   │   ├── exports/      # PDF report, KPI scorecard, charts, decision log
│   │   ├── core/         # settings, model factory, Neo4j driver, auth, security
│   │   └── api/          # HTTP endpoints
│   ├── prompts/          # one .txt per LLM step
│   ├── config/           # sanctions-authority mapping, high-risk goods codes
│   ├── scripts/          # build_graph · build_memory · evaluate · manage_users · …
│   └── tests/            # 89 tests, with a fake LLM for offline runs
├── frontend/             # web app: chat + 3D knowledge-graph explorer
├── data/synthetic/       # synthetic past-case memos and test deals
└── docker-compose.yml    # Neo4j 5.26 + APOC
```

---

## 📚 Data and limitations

**Data.** Entities, ownership and sanctions listings come from the [OpenSanctions](https://www.opensanctions.org/) Default dataset (snapshot 11 Dec 2026, trimmed to entities with ownership or sanctions links), licensed for non-commercial use. The raw CSVs are not in this repository: place them in `data/` to build the graph. Deals, buyers and past cases are **synthetic**, and names in stories and examples are fictional.

**Known limitations**
- Only the **US OFAC 50% rule** produces BLOCKED; EU and UK listings are shown and raise REVIEW.
- Control without ownership (directors, family, side agreements) isn't in the data, so it can't be found.
- Names in Chinese, Japanese or Korean script with typos aren't matched reliably (fuzzy matching works per word).
- A screening with LLM-written findings takes ~30–60 s; batch screening stays rules-only.
- The data is a snapshot, not a live feed.

<div align="center">
<br/>

*Compliance support, not legal advice: the officer always makes the final decision.*

</div>
