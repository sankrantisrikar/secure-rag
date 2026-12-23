"""Why the published ranking numbers did not reproduce. Run on two CPU types and compare.

The first release kept the 4,096 most frequent character n-grams (max_features). Many n-grams
tie at the cut, and scikit-learn picks among them with numpy's default argsort, which is not
stable. numpy uses a different sort when the CPU has AVX2, so other n-grams survived.
Results are in docs/benchmarks.md. This script does not use the current retriever.
"""
import hashlib
import json
import platform
import sys
from pathlib import Path

import numpy as np
import sklearn
from sklearn.feature_extraction.text import CountVectorizer

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from rag.ingest import chunk_text, load_corpus  # noqa: E402

LIMIT = 4096
texts = [f"{d.title}. {t}" for d in load_corpus(ROOT / "corpus") for t in chunk_text(d.body)]
settings = {"analyzer": "char_wb", "ngram_range": (3, 5)}
everything = CountVectorizer(**settings).fit(texts)
totals = np.asarray(everything.transform(texts).sum(axis=0)).ravel()
cut = int(np.sort(totals)[::-1][LIMIT - 1])
kept = CountVectorizer(max_features=LIMIT, **settings).fit(texts).vocabulary_
print(json.dumps({
    "machine": platform.machine(), "numpy": np.__version__, "scikit_learn": sklearn.__version__,
    "ngrams_in_corpus": len(totals), "count_at_the_cut": cut,
    "ngrams_tied_at_the_cut": int((totals == cut).sum()),
    "tied_ngrams_kept": sum(1 for t in kept if totals[everything.vocabulary_[t]] == cut),
    "kept_vocabulary_sha256": hashlib.sha256("\n".join(sorted(kept)).encode()).hexdigest()[:12],
}))
