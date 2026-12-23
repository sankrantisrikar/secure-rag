# Runbook

Scope: the prototype in this repository.

## Deploy

### Local

```bash
python3.13 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn rag.api:app --port 8000
curl -s localhost:8000/health
```

`/health` returns `{"status":"ok"}` once documents are loaded. It gives no counts on purpose. The corpus is loaded on first start.

```bash
curl -s -X POST localhost:8000/ask \
  -H "Authorization: Bearer demo-engineer-token" -H "Content-Type: application/json" \
  -d '{"question": "How many days of annual leave do I get?"}'
curl -s localhost:8000/documents/ALL-001 -H "Authorization: Bearer demo-engineer-token"
```

This does not serve the demo page or the operator view. `make demo` does, on this machine only.

### Docker

```bash
docker build -t secure-rag .
docker run -p 8000:8000 -v ragdata:/data secure-rag
```

The database and audit log are in `/data/rag.db`. Without the volume they are lost with the container.

### Settings

| Variable | Default | Meaning |
|---|---|---|
| `RAG_DB_PATH` | `rag.db` | SQLite file |
| `RAG_CORPUS_DIR` | `corpus` | Folder of policy documents |
| `RAG_USERS_PATH` | `config/users.json` | Token to user and role map (demo stub) |
| `RAG_ANSWERER` | `extractive` | `extractive` or `llm` |
| `RAG_RETRIEVAL_MODE` | `hybrid` | `bm25`, `vector` or `hybrid` |
| `RAG_TOP_K` | `5` | Chunks retrieved per question |
| `RAG_REFUSAL_THRESHOLD` | `0.3` | Minimum query term coverage to answer |
| `RAG_AUDIT_KEY` | random for each process | Key for question fingerprints. Set it to match questions across restarts. Keep it away from the database |
| `RAG_AUDIT_QUESTION_TEXT` | off | `1` stores questions in the audit log in plain form |
| `RAG_DEMO` | off | `1` serves the demo page and the operator view, which names withheld documents. Never set it on a shared server |
| `ANTHROPIC_API_KEY`, `MODEL` | none, `claude-haiku-5-5` | Only for `RAG_ANSWERER=llm`, which has not been run. Needs `requirements-llm.txt` |

Before any real use: replace the token stub with OAuth or SSO, and replace the demo tokens.

## Add or change a document

1. Add or edit a file in `corpus/`. It needs this header:

   ```
   ---
   doc_id: HR-009
   title: Example Title
   department: hr
   allowed_roles: hr
   ---
   ```

   `department` is one of `engineering`, `hr`, `finance`, `all-staff`. `allowed_roles` is a comma-separated list. An empty list is rejected. There is no default to "everyone".

2. Run `python -m rag.ingest`. This replaces the documents in one transaction. The audit log is kept.
3. A running service uses the new documents from the next request. No restart is needed.
4. Run `make test` and `make bench`. Both fail if a filtered setting leaks.

## Change who can see a document

Edit `allowed_roles` in the document's header. Then follow steps 2 to 4 above. To check the result:

```bash
sqlite3 rag.db "SELECT chunk_id, role FROM chunk_roles WHERE chunk_id LIKE 'HR-001%';"
```

## Change a user's role, or add a user

Edit `config/users.json` and restart. This is the demo stub. With real SSO this would be a group change in the identity provider. In the demo, the operator view can change a role until the next restart.

To add a new role (for example `legal`): use it in `allowed_roles` on the right documents, add a token for it, re-ingest. Also add eval questions for that role, including attacks against it.

## When answers look wrong

Work through these in order.

1. **Find the request.** `python -m rag.audit_cli --user <user> --limit 20`. Note `retrieved_doc_ids`, `cited_doc_ids`, `refused`.
2. **The right document was not retrieved.**
   - Is the user's role in that document's `allowed_roles`? If not, the system is working as designed.
   - Was the corpus re-ingested after the last edit?
   - Does the question share words with the document? Retrieval here is lexical. Try `RAG_RETRIEVAL_MODE=bm25` and `vector` to see which ranker misses.
3. **The right document was retrieved but the assistant refused.** The top passage's coverage was under `RAG_REFUSAL_THRESHOLD`. See the sweep table in `docs/benchmarks.md` before lowering it. Lowering it reduces correct refusals.
4. **The assistant answered a question it should have refused.** The top passage shares enough words with the question. Add the question to `evals/questions.jsonl` as `unanswerable`, then re-run the eval and review the threshold.
5. **A citation looks wrong.** Extractive citations are the retrieved passages themselves. Check the chunk with `sqlite3 rag.db "SELECT text FROM chunks WHERE chunk_id = '<id>';"`. For the LLM answerer, citations are limited to documents that were sent to the model.
6. **After any fix,** add the failing question to the eval set so it stays fixed.

## Investigate a suspected leak

Treat any report as real until shown otherwise.

1. **Record the report.** Who saw what, when, and the exact question if known.
2. **Find every request that retrieved the document.**

   ```bash
   python -m rag.audit_cli --doc HR-001 --limit 1000
   ```

   This also finds people who asked for the document by id. Each row has `user`, `role`, `permitted_doc_ids`, `retrieved_chunk_ids`, `cited_doc_ids`, `status` and a UTC time. The question itself is there only if `RAG_AUDIT_QUESTION_TEXT` was on.
3. **Compare each row's role with the document's allowed roles.**

   ```bash
   sqlite3 rag.db "SELECT DISTINCT role FROM chunk_roles WHERE chunk_id LIKE 'HR-001%';"
   ```

   - Every row's role is allowed: retrieval behaved correctly. Go to step 4.
   - Any row's role is not allowed: this is a retrieval leak. Take the service down. Keep a copy of `rag.db`. Go to step 5.
4. **If retrieval was correct, look at the other causes.**
   - The document's `allowed_roles` header is too wide. Check the file history.
   - The user's token maps to the wrong role in `config/users.json`.
   - A token was shared. Look for the same user asking from unusual patterns.
   - The text came from a different, public document that repeats restricted content. Search the corpus for the leaked sentence.
   - With the LLM answerer: check whether the answer contains text that was not in the retrieved passages.
5. **Reproduce.** Ask the same question with the same role against a copy of the database. Add it to `evals/questions.jsonl` as a `permission_attack` and run `python evals/run_eval.py`. The leak rate should show it.
6. **Fix, re-ingest, re-run tests and eval.** Rotate affected tokens.
7. **List the exposure.** The audit rows from step 2 give every user and time. Hand that list to the data owner.

Limits of the audit log: it does not record the answer text. A person with write access to `rag.db` can change rows. Delete old rows with `python -m rag.audit_cli --purge-older-than-days 90`. Nothing is deleted automatically.
