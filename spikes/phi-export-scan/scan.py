"""Run one candidate scanner over exports and report raw findings and timings (throwaway).

Runs inside the candidate's own environment: ``presidio-sm`` and ``presidio-lg`` need
presidio-analyzer and the named spaCy model, ``presidio-pattern`` presidio-analyzer alone,
``touched`` nothing but the standard library, and ``recommended`` (the presidio-pattern
engine filtered by ``policy.CONFIG_R`` plus the touched match) the presidio-pattern one. Each export file is scanned as its added
lines joined by newlines; every finding is reported with its line and column so the driver
can score it against the seeds and apply thresholds and allow-lists afterwards.

Prints one JSON object: ``load_seconds`` (imports and engine construction, measured from
interpreter start), ``scans`` (per export: seconds per repetition and findings of the first).
"""

from __future__ import annotations

import argparse
import bisect
import json
import re
import sys
import time

T0 = time.perf_counter()

# Entities Presidio is asked for: everything that could be one of the seeded types.
PRESIDIO_ENTITIES = ["PERSON", "DATE_TIME", "PHONE_NUMBER", "EMAIL_ADDRESS", "US_SSN", "LOCATION",
                     "MEDICAL_RECORD_NUMBER", "US_STREET_ADDRESS", "US_DRIVER_LICENSE", "US_BANK_NUMBER",
                     "US_PASSPORT", "US_ITIN", "NRP", "IP_ADDRESS", "URL", "CREDIT_CARD", "IBAN_CODE", "PERSON_NAME_CONTEXT"]


def customize(registry, experiments: bool) -> None:
    """The same recognizer changes in every Presidio candidate, so only the model differs.

    Presidio ships no recognizer for medical record numbers or US street addresses, so both
    are added; the date recognizer's context becomes birth words (its default, "date", sits
    beside every timestamp in code); and a strict NANP phone shape is added beside the
    phonenumbers-based recognizer, which scores any short digit run at 0.4.
    """
    from presidio_analyzer import Pattern, PatternRecognizer
    from presidio_analyzer.predefined_recognizers import DateRecognizer

    registry.remove_recognizer("DateRecognizer")
    registry.add_recognizer(DateRecognizer(context=["dob", "birth", "born"]))
    months = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?"
    registry.add_recognizer(PatternRecognizer(  # "March 14, 1957": no DateRecognizer pattern spells a month name first
        supported_entity="DATE_TIME", name="LongDateRecognizer",
        patterns=[Pattern("month-d-yyyy", rf"(?i)\b{months} \d{{1,2}}, \d{{4}}\b", 0.6)],
        context=["dob", "birth", "born"]))
    registry.add_recognizer(PatternRecognizer(
        supported_entity="MEDICAL_RECORD_NUMBER", name="MrnRecognizer",
        patterns=[Pattern("mrn-prefixed", r"\bMRN[-:#\s]*\d{6,10}\b", 0.85),
                  Pattern("bare-digits", r"\b\d{7,10}\b", 0.05)],
        context=["mrn", "medical", "chart", "patient"]))
    registry.add_recognizer(PatternRecognizer(
        supported_entity="US_STREET_ADDRESS", name="StreetAddressRecognizer",
        patterns=[Pattern("street", r"(?i)\b\d{1,5}\s+(?:[A-Z][a-z]+\s+){1,3}(?:Rd|Road|St|Street|Ave|Avenue|Blvd|"
                          r"Boulevard|Lane|Ln|Drive|Dr|Court|Ct|Way|Pl|Place|Terrace|Pkwy)\b\.?", 0.6)],
        context=["address", "street", "home", "lives", "resides"]))
    if experiments:  # accuracy runs only: is a name findable by its key alone? (slows every scan)
        registry.add_recognizer(PatternRecognizer(
            supported_entity="PERSON_NAME_CONTEXT", name="NameContextRecognizer",
            patterns=[Pattern("first-last", r"\b[A-Z][a-z]+,? [A-Z][a-z]+\b", 0.05),
                      Pattern("upper-first-last", r"\b[A-Z]{2,},? [A-Z]{2,}\b", 0.05)],
            context=["patient", "name"]))
    registry.add_recognizer(PatternRecognizer(
        supported_entity="PHONE_NUMBER", name="NanpStrictRecognizer",
        patterns=[Pattern("nanp", r"(?<!\w)(?<!\d\.)(?:\+1[ .-]?)?(?:\([2-9]\d{2}\) ?|[2-9]\d{2}[ .-])[2-9]\d{2}[ .-]\d{4}(?!\w|\.\d)", 0.7)],
        context=["phone", "tel", "mobile", "cell", "fax"]))


def build_presidio(candidate: str, experiments: bool = False):
    from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
    from presidio_analyzer.nlp_engine import NlpArtifacts, NlpEngine, NlpEngineProvider

    if candidate in ("presidio-sm", "presidio-lg"):
        model = {"presidio-sm": "en_core_web_sm", "presidio-lg": "en_core_web_lg"}[candidate]
        nlp = NlpEngineProvider(nlp_configuration={
            "nlp_engine_name": "spacy", "models": [{"lang_code": "en", "model_name": model}]}).create_engine()
        engine = AnalyzerEngine(nlp_engine=nlp, supported_languages=["en"])
    else:
        import spacy

        blank = spacy.blank("en")  # a rule tokenizer, no trained model: context words work, NER does not run

        class TokensOnly(NlpEngine):
            def load(self): ...
            def is_loaded(self): return True
            def process_text(self, text, language):
                doc = blank(text)
                return NlpArtifacts(entities=[], tokens=doc, tokens_indices=[t.idx for t in doc],
                                    lemmas=[t.lower_ for t in doc], nlp_engine=self, language=language)
            def process_batch(self, texts, language, batch_size=1, n_process=1, **kw):
                for t in texts:
                    yield t, self.process_text(t, language)
            def is_stopword(self, word, language): return blank.vocab[word].is_stop
            def is_punct(self, word, language): return bool(blank.vocab[word].is_punct)
            def get_supported_entities(self): return []
            def get_supported_languages(self): return ["en"]

        registry = RecognizerRegistry(supported_languages=["en"])
        registry.load_predefined_recognizers(languages=["en"])
        registry.remove_recognizer("SpacyRecognizer")  # wraps the model's NER, which this candidate has none of
        engine = AnalyzerEngine(registry=registry, nlp_engine=TokensOnly(), supported_languages=["en"])
    customize(engine.registry, experiments)

    def scan(text: str):
        res = engine.analyze(text=text, language="en", entities=PRESIDIO_ENTITIES)
        return [(r.entity_type, r.start, r.end, float(r.score),
                 (r.recognition_metadata or {}).get("recognizer_name", "")) for r in res]
    return scan


def build_recommended(touched_path: str):
    """presidio-pattern filtered by policy.CONFIG_R, joined with the touched-value match, in one process."""
    import os

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import policy

    pattern, touched = build_presidio("presidio-pattern"), build_touched(touched_path)

    def scan(text: str):
        kept = [r for r in pattern(text) if policy.keep(
            {"entity": r[0], "score": r[3], "recognizer": r[4], "text": text[r[1]:r[2]]}, policy.CONFIG_R)]
        return kept + touched(text)
    return scan


# ---- touched-value match: type-agnostic normalization of each value read ----
_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september",
           "october", "november", "december"]
_SEP = r"[\s\-().+/]*"


def _variants(value: str) -> list[re.Pattern]:
    pats = [re.compile(re.escape(value), re.I)]
    digits = re.sub(r"\D", "", value)
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", value)
    if m:  # a date: every common written form of it
        y, mo, d = int(m[1]), int(m[2]), int(m[3])
        forms = [f"{y}-{mo:02d}-{d:02d}", f"{mo:02d}/{d:02d}/{y}", f"{mo}/{d}/{y}", f"{d:02d}/{mo:02d}/{y}",
                 f"{_MONTHS[mo - 1]} {d}, {y}", f"{_MONTHS[mo - 1][:3]} {d}, {y}", f"{d} {_MONTHS[mo - 1]} {y}",
                 f"{y}{mo:02d}{d:02d}"]
        pats += [re.compile(r"(?<!\d)" + re.escape(f) + r"(?!\d)", re.I) for f in forms]
    elif len(digits) >= 7 and len(digits) >= len(re.sub(r"\s", "", value)) * 0.6:
        # a number (phone, SSN, record number): its digits with any separators between them
        pats.append(re.compile(r"(?<!\d)" + _SEP.join(digits) + r"(?!\d)"))
    else:
        words = re.findall(r"[A-Za-z]+", value)
        if len(words) == 2 and "@" not in value:  # a name: either order, any case, comma allowed
            a, b = map(re.escape, words)
            pats.append(re.compile(rf"\b{a}\W{{1,3}}{b}\b|\b{b}\W{{1,3}}{a}\b", re.I))
        if re.match(r"\d+\s+\w", value) and "," in value:  # an address: its street line alone
            pats.append(re.compile(re.escape(value.split(",")[0]), re.I))
    return pats


def build_touched(path: str):
    values = [v["value"] for v in json.load(open(path))]
    pats = [(v, p) for v in values for p in _variants(v)]

    def scan(text: str):
        out = []
        for _v, p in pats:
            for m in p.finditer(text):
                out.append(("TOUCHED", m.start(), m.end(), 1.0, "TouchedValue"))
        return out
    return scan


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--touched")
    ap.add_argument("--repeat", type=int, default=1, help="scans of each export in this process")
    ap.add_argument("--experiments", action="store_true", help="add the name-by-context experiment recognizer")
    ap.add_argument("exports", nargs="+")
    args = ap.parse_args()
    if args.candidate == "touched":
        scan = build_touched(args.touched)
    elif args.candidate == "recommended":
        scan = build_recommended(args.touched)
    else:
        scan = build_presidio(args.candidate, args.experiments)
    load = time.perf_counter() - T0
    report = {"candidate": args.candidate, "load_seconds": load, "scans": []}
    for path in args.exports:
        export = json.load(open(path))
        times, findings = [], []
        for rep in range(args.repeat):
            t = time.perf_counter()
            per_file = []
            for fi, f in enumerate(export["files"]):
                text = "\n".join(f["lines"])
                starts = [0]
                for line in f["lines"]:
                    starts.append(starts[-1] + len(line) + 1)
                for ent, s, e, score, rec in scan(text):
                    ln = bisect.bisect_right(starts, s) - 1
                    per_file.append({"file": fi, "line": ln, "col": s - starts[ln], "len": e - s, "entity": ent,
                                     "score": round(score, 3), "recognizer": rec, "text": text[s:e][:80]})
            times.append(time.perf_counter() - t)
            if rep == 0:
                findings = per_file
        report["scans"].append({"export": path, "seconds": times, "findings": findings})
    report["total_seconds"] = time.perf_counter() - T0
    # This process's own peak: VmHWM belongs to the address space execve created, where a
    # parent's wait4 ru_maxrss on Linux carries the forking parent's peak into the child.
    with open("/proc/self/status") as status:
        report["peak_rss_kib"] = next(int(x.split()[1]) for x in status if x.startswith("VmHWM:"))
    json.dump(report, sys.stdout)


if __name__ == "__main__":
    main()
