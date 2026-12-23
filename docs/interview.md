# Interview notes

## Explain it in one minute

Many RAG systems search everything and then remove what the user may not see. I wanted to know whether that is enough. I built three designs and measured them. All three passed 40 attack questions without a leak. But when I deleted the hidden documents, two of the designs gave different replies. So hidden text was still influencing the user. In the final design the index is built only from permitted text, and 0 of 426 replies changed.

## Critical code paths

| Read this | Because |
|---|---|
| `rag/store.py`, `chunks_for_role` | The permission filter. One SQL join |
| `rag/retrieval.py`, `PermittedIndex` and `index_for` | Statistics from permitted text, and the cache key |
| `rag/service.py`, `ask` | The order: permissions, search, answer, audit row, reply |
| `rag/auth.py`, `Directory.authenticate` | The role is looked up on each request |
| `rag/api.py`, `document` | One 404 for forbidden and missing |
| `tests/test_no_influence.py` | The central rule as a test |
| `evals/leaks.py` | A leak check that does not trust the filter |

## Likely questions

**Why is filtering after the search not enough?**
Forbidden documents take places in the top five, so the user gets fewer results. They also change how rare each word is, which changes the order. Safety then depends on one line that every caller must remember.

**Your leak rate was zero for both. Why do you say one is better?**
The leak test could not separate them, so I added a second test. I compare replies with and without the hidden documents. It found a difference that the first test missed.

**Is a changed reply a vulnerability?**
Not by itself. It is a path from hidden text to the reader. I did not build an attack that uses it.

**Zero of 40. Is it secure?**
No. The exact interval still allows a rate of nearly 9 percent for questions like these. I can say what I tested and what I did not, such as timing.

**Why cache by document text and not by role?**
A role's documents can change while its name stays the same. With the role as key, a revoked document would stay in the index.

**What happens when a role is revoked in the middle of a request?**
That request finishes with the old role. The next one uses the new role.

**Why did the first results not reproduce?**
A feature limit cut through 1,513 tied n-grams. numpy's sort does not keep ties in order, and it uses different code on processors with AVX2. I proved it by turning AVX2 off on the same machine.

**Why is the held-out answer rate so poor?**
The refusal rule needs shared words. "Can I raise a bullying issue without giving my name?" shares few words with "anonymous ethics hotline". I kept the bad number because tuning on that set would have made it worthless.

**What would you change for 100,000 documents and 5,000 permission sets?**
One index per set would not fit. I would use embeddings that do not depend on other documents, filter inside the database, add row-level security, and run the same influence test again.

**Can a prompt injection leak a document?**
The model never receives forbidden passages, so it cannot repeat them. It could still mislead the reader about permitted ones. I tested this with a fake model only.

## Answer these without help

1. Draw the path of one request. Mark the first point at which restricted text could appear, and explain why it does not.
2. An engineer gets different results the day after HR adds a confidential document. What could cause it, and which test would catch it?
3. Zero leaks in 40 attempts: what can you claim, what can you not claim, and how would you improve the evidence?

## Resume bullets

- Built a permission-aware document assistant (Python, FastAPI, SQLite) that filters by role before retrieval. It had 0 leaks in 40 attack questions, against 40 of 40 for an unfiltered baseline, and its tests caught 13 of 13 injected access-control faults.
- Designed a test showing that hidden documents changed 93 percent of replies when permissions were applied after the search, and removed the effect (0 of 426) by building each index from permitted text only.
