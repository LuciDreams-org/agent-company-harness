# Adapted from sdd-harness: hooks/claude/prompt-quality-check.sh (the scoring part of its embedded Python).
"""Fixed-point scores of a prompt, with no model: word and phrase checks only.

Kept from the hook: the tokenizer, the phrase lookups and four of its dimensions (context provision,
request specificity, scope management, information timing), each scored 1 to 5. Left out: the
correction-quality dimension (a brief is not a correction), the anti-pattern list, the printed advice and the
log file under the home folder. The caller adds its own dimensions and keeps the result.
"""

from __future__ import annotations

from itertools import pairwise


def tokenize(t):
    """Lowercase word tokens. Apostrophes stay inside words ("don't"); every other non-alphanumeric
    character is a separator, so "double-check" is the two tokens "double check"."""
    return ''.join(c if c.isalnum() or c == "'" else ' ' for c in t.lower()).split()


class Text:
    """A prompt as word tokens, with phrase lookups on token boundaries."""

    def __init__(self, t):
        self.raw = t
        self.toks = tokenize(t)
        self.padded = ' ' + ' '.join(self.toks) + ' '

    def has(self, *phrases):
        return any(f' {" ".join(tokenize(p))} ' in self.padded for p in phrases)

    def count(self, *phrases):
        return sum(self.padded.count(f' {" ".join(tokenize(p))} ') for p in phrases)

    def has_the_x_noun(self, nouns):
        """'the <word> <noun>' as three whitespace-separated words, for example 'the parse function'."""
        w = self.raw.split()
        return any(
            w[i].lstrip(PUNCT) == 'the' and is_word(w[i + 1]) and word_head(w[i + 2]) in nouns
            for i in range(len(w) - 2)
        )


PUNCT = '([{"\'`*_-'


def is_word(s):
    return bool(s) and all(c.isalnum() or c == '_' for c in s)


def word_head(s):
    """Leading run of word characters: "agent's" -> "agent", "hook." -> "hook"."""
    head = []
    for c in s:
        if not (c.isalnum() or c == '_'):
            break
        head.append(c)
    return ''.join(head)


ACTION_VERBS = ('implement', 'create', 'refactor', 'extract', 'rename', 'migrate', 'add',
                'remove', 'replace', 'verify', 'check', 'update', 'analyze', 'generate',
                'write', 'find', 'list')
TARGET_NOUNS = {'function', 'class', 'file', 'module', 'component', 'endpoint', 'hook',
                'method', 'script', 'tool', 'agent'}


def mentions_location(t):
    if any(s in t.raw for s in ('file', 'path', '.py', '.ts', '.js', '.sh', 'context:')):
        return True
    toks = t.toks
    if any(toks[i] == 'at' and toks[i + 1] == 'line' and toks[i + 2].isdigit()
           for i in range(len(toks) - 2)):
        return True
    raw_words = t.raw.split()
    return any(w == 'see' and nxt.endswith('.') and nxt[:-1].isalnum()
               for w, nxt in pairwise(raw_words))


def score_context_provision(t, w):
    s = 2
    if mentions_location(t): s += 1
    if t.has('already', 'previously', 'tried', 'broken', 'failing', 'current', 'existing',
             'background', 'prior', 'working on'): s += 1
    if len(w) >= 30: s += 1
    return min(s, 5)


def score_request_specificity(t, w):
    s = 2
    if t.has('help me', 'look at', 'something', 'somehow', 'maybe', 'probably', 'sort of',
             'kind of', 'fix this'): s -= 1
    if t.has(*ACTION_VERBS): s += 1
    if t.has_the_x_noun(TARGET_NOUNS): s += 1
    if len(w) < 10: s -= 1
    return max(1, min(s, 5))


def score_scope_management(t, w):
    s = 2
    if t.has('only', "don't", 'do not', 'must not', 'limited to', 'no other', 'without touching',
             'leave', 'preserve', 'just the', 'exclusively'): s += 2
    if t.has('return', 'output', 'report', 'list', 'show', 'summarize', 'format', 'as json',
             'as markdown', 'emit', 'print'): s += 1
    if t.has('everything', 'all of', 'anywhere', 'any file', 'comprehensive',
             'whatever you need', 'whatever makes sense'): s -= 1
    return max(1, min(s, 5))


def score_information_timing(t, w):
    s = 3
    first_third = Text(' '.join(w[:max(1, len(w) // 3)]))
    if first_third.has('implement', 'create', 'refactor', 'find', 'check', 'verify', 'analyze',
                       'review', 'fix', 'add', 'remove', 'write', 'list', 'generate'): s += 1
    if t.raw.strip().startswith(('given', 'since', 'because', 'as you know', 'note that',
                                 'remember that', 'context:', 'background:')): s -= 1
    return max(1, min(s, 5))
