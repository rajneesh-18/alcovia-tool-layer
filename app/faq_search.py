"""Keyword FAQ search that prefers returning nothing over a near miss.

An entry qualifies only if it explains more than half of the (rarity-weighted)
query, or if the query contains most of the entry's question. Words found only
in an answer help ranking but cannot qualify an entry on their own: "programme
fee" appears in the sibling-discount answer, which does not tell you the fee.
"""

import math
import re

MAX_RESULTS = 3
MIN_QUERY_COVERAGE = 0.5
MIN_QUESTION_COVERAGE = 0.75
ANSWER_WEIGHT = 0.45  # below MIN_QUERY_COVERAGE on purpose
GENERIC_WEIGHT = 0.2
KEEP_RATIO = 0.6  # drop results scoring far below the best one

STOPWORDS = set(
    "a an the and or but if of in on at to for from by with as is are was were be been am do does did "
    "can could will would should may might must i me my we our us you your he she his her they them their it its "
    "this that these those there here what when where who why how which any some have has had get got "
    "please want need know tell about happens happen much many take policy student kid child children son "
    "daughter teen so not no s m t ve re ll d hi hello im ok up out just time times during over".split()
)
# Words that name Alcovia itself, so matching on them says little.
GENERIC = {"alcovia", "programme"}

PHRASES = [
    (r"\bhow long\b", " duration "),
    (r"\bhow much (does|do|is|will|are)\b", " price "),
    (r"\bmoney back\b", " refund "),
    (r"\bnew year\b", " break "),
    (r"\btake a break\b", " pause "),
    (r"\b(change|switch|swap)\b(?!.*\bmentor).*\b(session|time|timing|date|day|slot)s?\b", " reschedule session "),
]
SYNONYMS = {
    "programme": "program",
    "reschedule": "move shift postpone rebook",
    "change": "switch swap replace different",
    "refund": "reimburse reimbursement",
    "payment": "pay upi card cards netbanking instalment installment emi",
    "price": "cost fee charge",
    "discount": "concession",
    "sibling": "brother sister",
    "break": "holiday vacation christmas",
    "miss": "skip absent",
    "pause": "freeze",
    "certificate": "certification diploma",
    "contact": "reach message talk",
    "download": "install",
    "university": "college",
    "protect": "private privacy secure safe visible see",
    "often": "frequent frequently",
    "session": "meeting class",
    "parent": "mother father mom dad",
    "duration": "length",
}


def _stem(word):
    """Crude, but applied to both sides alike: plural first, then verb endings."""
    for suffixes in (("s",), ("ing", "ed", "e")):
        for suffix in suffixes:
            if word.endswith(suffix) and len(word) - len(suffix) >= 3 and not word.endswith("ss"):
                word = word[: -len(suffix)]
                break
    return word


CANONICAL = {_stem(w): _stem(head) for head, words in SYNONYMS.items() for w in words.split()}
GENERIC_STEMS = {_stem(word) for word in GENERIC}


def _terms(text):
    text = text.casefold().replace("’", "'").replace("'s", "")
    for pattern, replacement in PHRASES:
        text = re.sub(pattern, replacement, text)
    words = (w for w in re.findall(r"[a-z0-9]+", text) if w not in STOPWORDS)
    return {CANONICAL.get(_stem(w), _stem(w)) for w in words}


def search(faqs, query):
    wanted = _terms(query)
    if not wanted:
        return []
    entries = [(faq, _terms(faq["question"]), _terms(faq["answer"])) for faq in faqs]

    def weight(term):
        if term in GENERIC_STEMS:
            return GENERIC_WEIGHT
        seen = sum(term in question or term in answer for _, question, answer in entries)
        return math.log(1 + len(entries) / max(seen, 1))

    def total(terms):
        return sum(weight(term) for term in terms)

    scored = []
    for faq, question, answer in entries:
        matched = total(wanted & question)
        if not matched:
            continue
        query_coverage = (matched + ANSWER_WEIGHT * total((wanted & answer) - question)) / total(wanted)
        question_coverage = matched / total(question)
        if query_coverage > MIN_QUERY_COVERAGE or question_coverage >= MIN_QUESTION_COVERAGE:
            scored.append((query_coverage + question_coverage / 2, faq))
    scored.sort(key=lambda pair: -pair[0])
    return [faq for score, faq in scored[:MAX_RESULTS] if score >= KEEP_RATIO * scored[0][0]]
