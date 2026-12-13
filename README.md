# TradeGuard AI

GraphRAG sanctions screening: before a bank pays a foreign supplier, check whether a sanctioned party hides behind it through ownership layers (US OFAC 50% rule), and show the proof.

- What and why: [docs/TradeGuard_AI_Project_Report.md](docs/TradeGuard_AI_Project_Report.md)
- How we build it: [plan.md](plan.md)
- Rules for contributors and Claude sessions: [CLAUDE.md](CLAUDE.md)

## Quick start

Needs [uv](https://docs.astral.sh/uv/) and Neo4j (local runtime via `bin/neo4j-local.sh`, or Docker).

```bash
cp backend/.env.example backend/.env      # then set NEO4J_PASSWORD (and OPENAI_API_KEY for LLM steps)
bin/neo4j-local.sh start                  # or: docker compose --env-file backend/.env up -d
cd backend && uv sync && uv run python -m scripts.check_setup
cd backend && uv run python -m scripts.build_graph --reset        # load graph + 50% flags (~10 min)
cd backend && uv run python -m scripts.build_memory memory && uv run python -m scripts.build_memory approve --all
cd backend && uv run uvicorn app.main:app --reload                # API docs: http://localhost:8000/docs
cd frontend && npm install && npm run dev                          # web app: http://localhost:5173
cd backend && uv run pytest
```

Full hand-over guide: `docs/reports/09_final_knowledge_transfer.md`.

Neo4j Browser: http://localhost:7474 (user `neo4j`, password from `backend/.env`).

Data: trimmed OpenSanctions Default dataset (11 Dec 2026) in `data/`, free for non-commercial use.
