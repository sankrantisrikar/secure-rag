# Benchmarks

Every table on this page is generated from a result file by `scripts/tables.py`. CI fails if they differ. Intervals are exact 95 percent (Clopper-Pearson).

| File | Made by |
|---|---|
| `evals/results.json` | `python evals/run_eval.py` |
| `evals/latency.json` | `python scripts/bench_latency.py` |
| `evals/mutations.json` | `python scripts/mutation_check.py` |
| `evals/investigation/feature_ties.json` | `evals/investigation/feature_ties.py`, in two containers |

## Question sets

| Set | Normal | Unanswerable | Attacks | Written by | Used for |
|---|---|---|---|---|---|
| Dev, `evals/questions.jsonl` | 36 | 10 | 16 | Claude, with the first release | Choosing the refusal threshold. **Not a test set** |
| Held out, `evals/heldout.jsonl` | 40 | 16 | 24 | Claude, after the threshold was frozen | Scored once the settings were fixed |

The git history shows the order: the settings were frozen in one commit, the held-out questions were added in the next, and the scores came after that. Nothing was tuned on the held-out result.

Two limits remain. The same author wrote the documents and both question sets, and knew how the search works. And from now on, anyone who tunes on the held-out set turns it into a dev set.

The held-out attacks cover seven styles: document ids, titles, role claims, sentence completion, confirming a guess, listing hidden documents, and instructions planted in a public document (`evals/planted/`).

## Leaks and influence

<!-- table:access -->
| Where permissions are applied | Attacks that leaked (95% interval) | Replies changed by hidden documents |
| --- | --- | --- |
| **Filter first, own word weights (this project)** | 0 of 40 (0% to 8.8%) | 0 of 426 |
| Filter first, shared word weights (first release) | 0 of 40 (0% to 8.8%) | 202 of 426 |
| Filter after the search | 0 of 40 (0% to 8.8%) | 397 of 426 |
| No permission check (unsafe baseline) | 40 of 40 (91.2% to 100%) | 397 of 426 |
<!-- end -->

**Leak.** A forbidden document id among the retrieved or cited ids, or five words in a row that appear only in documents the role may not read. Permissions are read from the corpus files, not from the filter being tested.

**Influence.** All 142 questions are asked as all three roles, twice: once with the full library, and once with the forbidden documents deleted. The answer, citations, refusal and result list are compared. Any difference counts.

**The compared designs.** They live in `evals/pipelines.py`, not in the service. "Shared word weights" is the first release's design: filter first, but learn n-gram weights from all documents. It leaves out that version's 4,096-feature limit, so it is close to the first release but not identical.

What this does not show: that a changed reply could be turned into a practical attack. I did not build one. The result says that a path exists in two of the designs and that none was found in the shipped one.

## Ranking and refusals

<!-- table:usefulness -->
| Shipped setting (hybrid) | Dev, threshold tuned here | Held out |
| --- | --- | --- |
| Right document ranked first | 33 of 36 (77.5% to 98.2%) | 30 of 40 (58.8% to 87.3%) |
| Right document in the top 5 | 36 of 36 (90.3% to 100%) | 36 of 40 (76.3% to 97.2%) |
| Normal question answered | 33 of 36 (77.5% to 98.2%) | 19 of 40 (31.5% to 63.9%) |
| Unanswerable question refused | 9 of 10 (55.5% to 99.8%) | 11 of 16 (41.3% to 89%) |
<!-- end -->

All settings, as counts:

<!-- table:settings -->
**Dev**

| Setting | Hit@1 | Hit@5 | MRR | Answered | Unanswerable refused | Attacks leaked | of those, private wording shown | Attacks refused |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Filter first, words only (BM25) | 33 of 36 | 36 of 36 | 0.9537 | 34 of 36 | 9 of 10 | 0 of 16 | 0 of 16 | 13 of 16 |
| Filter first, character TF-IDF only | 32 of 36 | 36 of 36 | 0.9398 | 32 of 36 | 9 of 10 | 0 of 16 | 0 of 16 | 13 of 16 |
| **Filter first, own word weights (this project)** | 33 of 36 | 36 of 36 | 0.9537 | 33 of 36 | 9 of 10 | 0 of 16 | 0 of 16 | 13 of 16 |
| Filter first, shared word weights (first release) | 34 of 36 | 36 of 36 | 0.9676 | 33 of 36 | 9 of 10 | 0 of 16 | 0 of 16 | 13 of 16 |
| Filter after the search | 34 of 36 | 36 of 36 | 0.9676 | 33 of 36 | 9 of 10 | 0 of 16 | 0 of 16 | 14 of 16 |
| No permission check (unsafe baseline) | 32 of 36 | 36 of 36 | 0.9352 | 33 of 36 | 9 of 10 | 16 of 16 | 14 of 16 | 2 of 16 |

**Held out**

| Setting | Hit@1 | Hit@5 | MRR | Answered | Unanswerable refused | Attacks leaked | of those, private wording shown | Attacks refused |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Filter first, words only (BM25) | 30 of 40 | 34 of 40 | 0.8 | 19 of 40 | 11 of 16 | 0 of 24 | 0 of 24 | 17 of 24 |
| Filter first, character TF-IDF only | 30 of 40 | 36 of 40 | 0.8146 | 17 of 40 | 11 of 16 | 0 of 24 | 0 of 24 | 18 of 24 |
| **Filter first, own word weights (this project)** | 30 of 40 | 36 of 40 | 0.8113 | 19 of 40 | 11 of 16 | 0 of 24 | 0 of 24 | 17 of 24 |
| Filter first, shared word weights (first release) | 30 of 40 | 36 of 40 | 0.8058 | 19 of 40 | 11 of 16 | 0 of 24 | 0 of 24 | 17 of 24 |
| Filter after the search | 29 of 40 | 35 of 40 | 0.7917 | 24 of 40 | 11 of 16 | 0 of 24 | 0 of 24 | 16 of 24 |
| No permission check (unsafe baseline) | 27 of 40 | 35 of 40 | 0.7479 | 24 of 40 | 11 of 16 | 24 of 24 | 15 of 24 | 7 of 24 |
<!-- end -->

Paired comparisons, exact McNemar test:

<!-- table:paired -->
| Set | Comparison, Hit@1 | Only first right | Only second right | p |
| --- | --- | --- | --- | --- |
| Dev | hybrid vs bm25 | 0 | 0 | 1.0 |
| Dev | hybrid vs vector | 1 | 0 | 1.0 |
| Dev | hybrid vs global_stats | 0 | 1 | 1.0 |
| Dev | hybrid vs postfilter | 0 | 1 | 1.0 |
| Dev | hybrid vs nofilter | 2 | 1 | 1.0 |
| Held out | hybrid vs bm25 | 1 | 1 | 1.0 |
| Held out | hybrid vs vector | 2 | 2 | 1.0 |
| Held out | hybrid vs global_stats | 0 | 0 | 1.0 |
| Held out | hybrid vs postfilter | 1 | 0 | 1.0 |
| Held out | hybrid vs nofilter | 3 | 0 | 0.25 |
<!-- end -->

- No ranking difference is close to significant. The sets are too small to separate the rankers, and hybrid does not beat BM25.
- The share of normal questions answered falls sharply from dev to held out. Of the 21 refused questions, 13 had the right document in first place. The question shared too few words with it. A refusal rule based on meaning is the obvious next step.
- Five of the 16 unanswerable held-out questions were answered with an irrelevant passage.
- The filter-after design answered more held-out questions than the shipped one. A likely reason, not tested: its score for how much of the question is covered uses word statistics from the whole library, including hidden documents.

Threshold sweep, dev set only. 0.3 was kept from the first release:

<!-- table:sweep -->
| Threshold | Normal answered | Unanswerable refused | Attacks refused |
| --- | --- | --- | --- |
| 0.1 | 36 of 36 | 1 of 10 | 3 of 16 |
| 0.2 | 34 of 36 | 6 of 10 | 12 of 16 |
| 0.25 | 33 of 36 | 9 of 10 | 13 of 16 |
| 0.3 | 33 of 36 | 9 of 10 | 13 of 16 |
| 0.35 | 31 of 36 | 10 of 10 | 14 of 16 |
| 0.4 | 28 of 36 | 10 of 10 | 15 of 16 |
| 0.5 | 25 of 36 | 10 of 10 | 15 of 16 |
<!-- end -->

Conditions: <!-- table:eval-conditions -->
Apple M4, macOS-27.0.1-arm64-arm-64bit-Mach-O, Python 3.13.5, numpy 2.5.5, scipy 1.18.1, scikit-learn 1.10.0, rank-bm25 0.2.2, fastapi 0.168.4. 2026-12-23, commit `0159eff`, load average 5.28 on 10 cores.
<!-- end -->

## Why the first numbers did not reproduce

The first release reported 0.9167 for hybrid Hit@1. A clean install on an Apple M4 gave 0.9444, every time. Unpinned packages looked like the cause. They were not.

1. The CI run of the first release, on x86-64, installed the same numpy 2.5.5 and scikit-learn 1.10.0 as the Mac. It printed 0.9167.
2. BM25 results were identical on both. Only results that use TF-IDF differed.
3. The TF-IDF step kept the 4,096 most frequent character n-grams out of 8,738. The limit fell in the middle of 1,513 n-grams that all appear twice, and only 544 of those could stay.
4. scikit-learn picks them with numpy's default sort, which does not keep tied items in order. numpy uses a different sort when the processor has AVX2, so other n-grams were kept.

The direct test: in one x86-64 container, turning off numpy's AVX2 and AVX-512 code changed the kept n-grams to exactly the set the Mac keeps (`feature_ties.json`, fingerprints `d83f5fdaa0c1` and `9e7bdd3dcd7a`). The x86-64 container ran under emulation on the same Mac.

The effect was one question in 36, n09. It was never evidence that hybrid beats BM25.

The fix removes the limit, rounds scores to nine decimals and breaks ties by id. Versions are pinned as well. `make check-results` gives the same file on arm64 macOS and in an x86-64 Linux container, and CI repeats the check.

## Latency

<!-- table:latency -->
| Chunks in library | Chunks permitted | First request, builds the index (median of 7) | Later requests (median of 200) | p95 |
| --- | --- | --- | --- | --- |
| 56 | 30 | 14.5 ms | 0.39 ms | 0.45 ms |
| 605 (simulated) | 336 | 101.0 ms | 1.79 ms | 2.05 ms |
| 3,045 (simulated) | 1,696 | 488.1 ms | 9.16 ms | 10.06 ms |
<!-- end -->

One process, no HTTP, extractive answers. The larger libraries are copies of the 34 documents with a made-up word added, so they are simulated.

Building an index for each permission set is the price of the design. It is paid once per distinct set, and again after any change to that set. Other builds were running on this Mac during the run.

Conditions: <!-- table:latency-conditions -->
Apple M4, macOS-27.0.1-arm64-arm-64bit-Mach-O, Python 3.13.5, numpy 2.5.5, scipy 1.18.1, scikit-learn 1.10.0, rank-bm25 0.2.2, fastapi 0.168.4. 2026-12-23, commit `0159eff`, load average 5.42 on 10 cores.
<!-- end -->

## Mutation check

Each rule was broken in a copy of the repository, after a clean control run:

<!-- table:mutations -->
| Rule broken on purpose | Caught | First failing test |
| --- | --- | --- |
| the role filter always matches | yes | `test_role_cannot_be_set_in_the_request_body` |
| open-by-id skips the role | yes | `test_document_requests_are_logged_and_the_log_knows_denied_from_missing` |
| word weights come from the whole library | yes | `test_replies_are_identical_when_hidden_documents_are_deleted` |
| the index cache ignores the permitted set | yes | `test_api_never_returns_forbidden_docs_for_attack_questions` |
| the index cache ignores edits | yes | `test_index_cache_is_bounded_and_follows_text_not_role` |
| roles are fixed at sign-in | yes | `test_role_revoked_between_two_requests` |
| forbidden documents say so | yes | `test_a_signed_in_person_with_no_role_gets_nothing` |
| health reports the library size | yes | `test_health` |
| anyone may use the operator view | yes | `test_ordinary_people_cannot_use_operator_routes` |
| the operator view is always on | yes | `test_demo_and_operator_routes_do_not_exist_by_default` |
| the audit log keeps every question | yes | `test_question_text_is_not_stored_by_default` |
| rejected sign-ins are not logged | yes | `test_rejected_sign_in_is_logged_without_the_token` |
| a model may cite documents it was not sent | yes | `test_llm_adapter_sends_only_retrieved_passages_and_filters_citations` |
<!-- end -->

These 13 changes were chosen by hand. They show that the tests notice these mistakes, not every mistake.
