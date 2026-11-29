"""Evaluate interest suggestions on separately labelled Egyptian Arabic answers.

    venv-analysis\\Scripts\\python -m evaluation.interests.run_interests [--no-embedding] [--no-copy]

Models compared (all through the app's own app.services.interest_ai, so nothing is re-implemented here):
- keyword_baseline: exact lexicon hits only (no negation, no n-grams);
- local_model: the app's default (lexicon + Arabic normalisation + negation + character 3-grams);
- embedding_model (optional): a multilingual sentence-embedding model (Arabic-capable) against category
  descriptions. Skipped, and reported as unavailable, when sentence-transformers or its model files are missing.

Method: for each model, the confidence threshold is chosen on the VALIDATION split to maximise F0.5 (precision counts
twice as much as recall, to reduce incorrect suggestions), then precision, recall and coverage are reported on the
held-out TEST split with that threshold.
- precision = correct suggestions / all suggestions (micro);
- recall = correct suggestions / all true labels (micro);
- coverage = share of answers with at least one true label that got at least one suggestion.

The labelled answers are SYNTHETIC: written by the project for testing, not collected from users. The same team wrote
the lexicon, so results are optimistic; collect and label real (consented) answers before trusting them.
"""

import argparse
import json
import shutil
from datetime import datetime
from pathlib import Path

from app.services import interest_ai
from simulation import paths

DATA = Path(__file__).resolve().parent / "labeled_answers.jsonl"
OUT = paths.OUTPUT / "interests"
THRESHOLDS = [round(0.05 * i, 2) for i in range(2, 20)]
EMBEDDING_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"


def load(path: Path = DATA) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    for row in rows:
        assert set(row["labels"]) <= set(interest_ai.CATEGORIES), row
    return rows


def predictions(model, rows) -> list[dict]:
    """category -> confidence for every row (no threshold), computed once per model."""
    return [{c: conf for c, (conf, _, _) in model.scores([{"question_key": "long_talk", "text": r["text"]}]).items()}
            for r in rows]


def metrics(rows, scores, threshold) -> dict:
    tp = fp = fn = 0
    labelled = covered = 0
    for row, score in zip(rows, scores):
        predicted = {c for c, conf in score.items() if conf >= threshold}
        truth = set(row["labels"])
        tp += len(predicted & truth)
        fp += len(predicted - truth)
        fn += len(truth - predicted)
        if truth:
            labelled += 1
            covered += bool(predicted)
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f05 = ((1.25 * precision * recall) / (0.25 * precision + recall)
           if precision and recall else 0.0)
    return {"precision": round(precision, 4) if precision is not None else None,
            "recall": round(recall, 4) if recall is not None else None,
            "coverage": round(covered / labelled, 4) if labelled else None,
            "f0_5": round(f05, 4), "suggestions": tp + fp, "correct": tp, "missed": fn}


def evaluate(name, label, model, val, test) -> dict:
    val_scores, test_scores = predictions(model, val), predictions(model, test)
    sweep = [{"threshold": t, **metrics(val, val_scores, t)} for t in THRESHOLDS]
    best = max(sweep, key=lambda m: (m["f0_5"], m["threshold"]))
    return {"name": name, "label": label, "available": True, "model": model.name, "threshold": best["threshold"],
            "validation": {k: best[k] for k in ("precision", "recall", "coverage", "f0_5")},
            "test": metrics(test, test_scores, best["threshold"]), "validation_sweep": sweep}


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-embedding", action="store_true", help="skip the optional embedding model")
    parser.add_argument("--no-copy", action="store_true")
    args = parser.parse_args(argv)
    rows = load()
    val = [r for r in rows if r["split"] == "validation"]
    test = [r for r in rows if r["split"] == "test"]
    results = [
        evaluate("keyword_baseline", "Keyword baseline", interest_ai.KeywordBaseline(), val, test),
        evaluate("local_model", "Local model (app default)", interest_ai.LocalSuggester(), val, test),
    ]
    if args.no_embedding:
        results.append({"name": "embedding_model", "label": "Multilingual embedding model", "available": False,
                        "unavailable_reason": "skipped with --no-embedding"})
    else:
        try:
            model = interest_ai.EmbeddingSuggester(EMBEDDING_MODEL)
            results.append(evaluate("embedding_model", "Multilingual embedding model (Arabic-capable)", model, val, test))
        except Exception as error:  # noqa: BLE001
            results.append({"name": "embedding_model", "label": "Multilingual embedding model", "available": False,
                            "unavailable_reason": f"{type(error).__name__}: {str(error)[:120]}"})
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "synthetic": True,
        "dataset": {"file": DATA.name, "validation": len(val), "test": len(test),
                    "description": f"{len(rows)} SYNTHETIC Egyptian Arabic answers written for testing and labelled by "
                                   "hand with up to 3 of 12 interest categories (some with none)."},
        "method": "Threshold chosen on validation by F0.5 (precision weighted), reported on the test split.",
        "models": results,
        "test": {"rows": len(test)},
        "note": "Synthetic labelled examples written by the project team, who also wrote the lexicon: results are "
                "optimistic. Real, consented and independently labelled answers are needed before trusting them.",
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "interest_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    if not args.no_copy:
        paths.APP_STATIC.mkdir(parents=True, exist_ok=True)
        shutil.copy(OUT / "interest_summary.json", paths.APP_STATIC / "interest_summary.json")
    for r in results:
        if r["available"]:
            print(f"{r['label']:48} threshold {r['threshold']:.2f}  test P {r['test']['precision']}  "
                  f"R {r['test']['recall']}  coverage {r['test']['coverage']}")
        else:
            print(f"{r['label']:48} unavailable: {r['unavailable_reason']}")


if __name__ == "__main__":
    main()
