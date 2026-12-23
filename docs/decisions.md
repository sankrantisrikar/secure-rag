# ADR 001: Where to enforce document permissions

Status: accepted for this prototype.

## Context

The assistant serves three roles from one corpus. Some documents are restricted, and restricted documents share topics with public ones. We need to pick the point in the pipeline where a role's access is enforced.

Requirements:

- A chunk the role may not read must never reach the answer step.
- The audit log should never have to record a forbidden chunk as "retrieved".
- Changing a document's roles should take effect without rebuilding everything.
- The design should carry over to PostgreSQL plus pgvector.

## Options

### Option A: filter before retrieval

Select the chunks the role may read first (a SQL join on `chunk_roles`). Run BM25 and vector ranking over that set only.

- Good: forbidden chunks are never scored. There is no later step that can forget to remove them.
- Good: the top k is always k permitted chunks, if that many match.
- Good: BM25 term statistics come from the permitted set only, so rare words in restricted documents do not influence ranking for other roles.
- Cost: lexical statistics differ per role. This code keeps one small BM25 index per distinct permitted set, in memory.
- Cost: with approximate vector indexes, a selective filter can cut recall. This needs testing on pgvector. It is not tested here.

### Option B: filter after retrieval

Rank over everything. Drop forbidden chunks from the result list.

- Good: one index, simple to build, works with any search backend.
- Bad: forbidden chunks are loaded and scored on every query. Safety depends on one line of code that every caller must run. Reranking, caching, logging or debugging code added between ranking and filtering can see restricted text.
- Bad: forbidden chunks can take slots in the top k. After filtering, fewer than k remain. `test_prefilter_fills_top_k_where_postfilter_would_starve` shows this on a targeted query.
- Bad: result counts and scores can hint that hidden documents exist.

### Option C: separate index per role

Build one index per role. Route each query to the index for the user's role.

- Good: strong isolation. A query cannot touch another role's index.
- Bad: shared documents are stored once per role. Storage and ingestion work grow with the number of roles.
- Bad: a permission change means moving documents between indexes. Users with several roles or per-document grants do not fit well.

## What the eval measured

The first evaluation counted leaks only. Options A and B both leaked on 0 of 16 attacks, so the numbers did not favour either. Option C was not built.

The December 2026 evaluation also asks whether hidden documents change replies. Option B changed most of them, and Option A as first built still changed many. See `docs/benchmarks.md`.

## Decision

Option A, filter before retrieval.

At the time the reason was structural, not a metric win. In Option B the restricted text is in memory on every request and one missing filter call is a leak. In Option A the store's `chunks_for_role` is the only way the service gets chunks, and the rankers cannot see anything else. That property is easy to test: a spy on index building asserts that it only receives permitted chunks.

Option C is the fallback if the number of roles stays small and a customer needs physical separation.

## Consequences

- The role must be known before retrieval starts. It comes from the auth layer only.
- The unfiltered read (`all_chunks_unfiltered`) exists for the operator view, tests and the unsafe eval baselines. The retrieval path must never call it.
- The assistant cannot tell a user "a restricted document covers this". It just refuses or answers from what the user may read. That matches assumption 4 in `docs/discovery.md`.

## What to revisit

- **pgvector recall under filtering.** Measure it with the real index type and real role sizes before choosing between a filtered scan, partial indexes per role and Option C.
- **TF-IDF fitted on the whole corpus.** Fixed by ADR 002.
- **Row-level security.** Add it in PostgreSQL as a second layer, so a query that forgets the join returns nothing.
- **Role model.** Several roles per user, groups, and per-document grants change the candidate query and the BM25 cache key.
- **Cache growth.** One BM25 index per distinct permitted set is fine for three roles. It is not fine for thousands of distinct access sets.

---

# Design for the December 2026 upgrade

Written before the code, so later changes can be compared with it.

**Central rule.** What you may not read must not change what you see. Filtering before ranking was
the first half of that. The second half is that restricted text must not influence anything a user
receives: ranking, scores, counts, error messages or ids.

**How it is tested.** Delete every document a role may not read, ask the same question again, and
compare the full response. It must be identical. This is stricter than "no forbidden id appeared".

**Milestones**

1. Explain why the published ranking numbers did not reproduce. Fix the cause.
2. Build every index from permitted text only. Remove the global TF-IDF fit.
3. Close side channels in the API: sequential ids, the total chunk count, unlike 404s.
4. Permissions that change between two requests, empty permissions, direct document ids.
5. Audit log: no question text by default, and rejected requests are recorded.
6. Held-out questions, written and committed after the settings are frozen and before scoring.
7. Side-by-side page, recording, replay, documentation.

**Baselines.** No filter (shows the leak metric can fail), filter after ranking, and the first
release's design: filter first, but TF-IDF fitted on every document.

**Data.** 34 invented policy documents and invented people. MIT, like the code.

**Out of scope.** Tenants, real sign-in, a hosted model, PostgreSQL, and any claim that the system
is secure in general.

---

# ADR 002: Fit every index on permitted text only

**Before.** The filter ran first, but TF-IDF weights came from all 34 documents. Restricted wording could change the order of permitted results.

**Options.** Document the side channel, or fit one index per permitted set.

**Decision.** Fit per permitted set. BM25 already did this, so TF-IDF now shares the same object. The cache key is the permitted ids and their text. A role is not a safe key: its documents can change while the name stays the same.

**Cost.** One index per distinct permission set. The cache holds 32 and drops the least recently used. For thousands of distinct sets this design needs another approach, such as embeddings that do not depend on other documents.

**Also removed.** The stored vectors and the `Embedder` interface. They existed for a hosted model that was never added.

# ADR 003: A reply must not hint at hidden documents

| Before | Now | Why |
|---|---|---|
| Sequential `audit_id` in each reply | Random `request_id` | Gaps show how much others ask |
| `/health` gave the total chunk count | Only `ok` or `unavailable` | Compare it with what you can see, and you know how much is hidden |
| No way to open a document | `/documents/{id}`, one 404 for forbidden and missing | A 403 would confirm that the id exists |

The operator view needs the opposite, so it is a separate module, off by default, with its own token. A person who tries it gets the reply of a route that does not exist. A status of 401 without a token does reveal that demo mode is on.

# ADR 004: What the audit log keeps

**Rows.** Answered questions, document requests, failed sign-ins, invalid requests, refused operator calls and role changes. The row for a question holds the permitted ids at that moment, because permissions change later. That grows with the library and would need a more compact form at scale.

**Question text.** Off by default. "I want to report my manager" is sensitive in itself. The log keeps the length and an HMAC fingerprint, so repeated questions can be matched. Whoever holds the key can test guesses against it. Without `RAG_AUDIT_KEY`, each process makes its own key and forgets it, so fingerprints match only within one run. `RAG_AUDIT_QUESTION_TEXT=1` keeps the text.

**Order.** The row is written before the reply, so no answer exists without a record. The cost is that a full disk stops the service.

**Not solved.** Successful reads in the operator view are not logged. Failed sign-ins are not rate limited, so someone could fill the log. Someone with write access to the file can change it.

# ADR 005: Permissions between two requests

The role is looked up at sign-in on every request, and documents are read from the database on every request. A change made by another process is seen without a restart. A request that has already started finishes with the role it started with.

Role changes from the operator view stay in memory and are lost on restart. In a real system the identity provider owns them.

# ADR 006: Roles, not tenants

The brief suggested tests across tenants. This project has roles inside one company, and adding tenants only to test them would have been a different project. The tests cover the cases that exist here: no role, a revoked role, a revoked document, a direct id, a claimed role, and planted instructions.

# ADR 007: Keep the frozen threshold after a poor result

The held-out set showed that the assistant refuses about half of the questions it should answer. A lower threshold would look better. Changing it now would turn the held-out set into a tuning set and leave no honest number. The result is reported, and the refusal rule is listed as the first thing to replace.

# ADR 008: An old database file is refused, not migrated

The tables changed. The corpus can be rebuilt in a second, and the old audit log contains question text in plain form, which should not be copied silently. The service stops with a message that says what to do.
