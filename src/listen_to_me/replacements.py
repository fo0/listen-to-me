"""The text replacements: the user's `find => replace` rules, read, applied,
described and tried out. Qt-free."""

from __future__ import annotations

import logging

# App's logger, as before the split — the log file prints logger names.
log = logging.getLogger("listen_to_me.app")

# Hard cap on the rule list. A hand-edited config is untrusted input, and the
# rules are compiled and applied after every single dictation.
_MAX_REPLACEMENT_RULES = 500
# …and on the *lines walked*, which is the cap that actually bounds the work:
# the rule cap only stops at accepted rules, so blank lines, `#` comments and
# malformed lines were free — 200 000 of them cost ~90 ms (and ~140 ms while
# collecting the issues, plus a log line each) after every single dictation, on
# the worker thread, for zero rules. Four times the rule cap, so a full list
# can be written with a comment and a blank line around every rule and still
# fit. Mirrors fillers.parse_filler_phrases, which is capped the same way.
_MAX_REPLACEMENT_LINES = _MAX_REPLACEMENT_RULES * 4
# How many skipped lines describe_replacements names before it counts the rest:
# the status is one line under a text field, and a rule list pasted in from
# somewhere else can have dozens of bad lines.
_MAX_REPORTED_ISSUES = 3
# How many are collected at all. The status names three and counts the rest, so
# past a few dozen the exact number is not information any more — and the
# `issues` list belongs to the caller, which is a Qt widget refreshing on every
# keystroke. Where the cap bites, describe_replacements says "50+" rather than
# a total it no longer knows.
_MAX_COLLECTED_ISSUES = 50


def _collect_issue(issues: list[str] | None, issue: str) -> None:
    """Append `issue` to the caller's optional list, up to the collection cap.

    A no-op without a list (the dictation path passes none) and a no-op once
    the cap is reached: the report names three of them, and holding thousands
    of short strings for a status line nobody can read is the kind of work a
    hand-edited config should not be able to ask for.
    """
    if issues is not None and len(issues) < _MAX_COLLECTED_ISSUES:
        issues.append(issue)


def parse_replacements(
    spec: str, issues: list[str] | None = None, counts: dict | None = None
) -> list[tuple[str, str]]:
    """The `find => replace` rules in `spec`, in the order they are written.

    One rule per line. Blank lines and lines starting with `#` are comments; a
    line without the `=>` separator is skipped with a warning rather than
    failing the list, because this is hand-edited text and one typo must not
    cost the other rules. An empty right-hand side is allowed on purpose — it
    deletes the word (a stock filler this speaker never wants written out).

    Pass a list as `issues` to collect the lines that were skipped, as short
    phrases naming each one ("line 4 has no “=>”"). The skips only ever reached
    the log file, which is not where anyone editing the rules is looking — see
    `describe_replacements`, the one caller that wants them. The list is
    appended to and never read here, so the rules a call returns are exactly
    the same with and without it, and it is capped at _MAX_COLLECTED_ISSUES.
    Only per-line problems land in it; hitting either cap is not one of them,
    and `describe_replacements` reports those from the counts instead.

    Two caps, because they bound different things: _MAX_REPLACEMENT_RULES stops
    the rules that get compiled and applied, and _MAX_REPLACEMENT_LINES stops
    the *walk* — a spec that is 200 000 comment or malformed lines produces no
    rules at all, so the rule cap never fires and the whole file was walked
    after every dictation, on the worker thread the user is waiting for.

    Pass a dict as `counts` to learn what the line ceiling cost: `unread_lines`
    is True when it stopped the walk with text left over. That is the one thing
    neither the rules nor the issues can show — a spec of nothing but comments
    produces neither of them — and it is what lets `describe_replacements` stay
    exact about reporting a prefix instead of the whole list.
    `fillers.parse_filler_phrases` reports the same key, plus an `ignored`
    total this parser does not need: it collects only the three bad lines its
    status can name, while this one keeps fifty and says "50+" where it stopped.

    Qt-free and side-effect free so the rule syntax is testable headlessly.
    """
    rules: list[tuple[str, str]] = []
    unread_lines = False
    for number, line in enumerate(str(spec or "").splitlines(), start=1):
        if number > _MAX_REPLACEMENT_LINES:
            # Getting handed this line is the proof that one exists, so the flag
            # is set only when something really was left unread — a spec of
            # exactly _MAX_REPLACEMENT_LINES lines is read whole and says so.
            unread_lines = True
            log.warning(
                "replacement rules are longer than %d lines — the rest is ignored",
                _MAX_REPLACEMENT_LINES,
            )
            break
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=>" not in line:
            log.warning("replacement rule on line %d has no “=>” separator, ignored: %.60r", number, line)
            _collect_issue(issues, f"line {number} has no “=>”")
            continue
        find, replace = line.split("=>", 1)
        find = find.strip()
        if not find:
            log.warning("replacement rule on line %d has an empty search term, ignored", number)
            _collect_issue(issues, f"line {number} has nothing to search for")
            continue
        rules.append((find, replace.strip()))
        if len(rules) >= _MAX_REPLACEMENT_RULES:
            log.warning("more than %d replacement rules — the rest is ignored", _MAX_REPLACEMENT_RULES)
            break
    if counts is not None:
        counts["unread_lines"] = unread_lines
    return rules


def describe_replacements(spec: str) -> str:
    """The one-line status for the Text replacements field: how many rules are
    in force, and which lines were thrown away.

    A rule with a typo — an arrow written as `->`, a line whose left-hand side
    is empty — is skipped silently as far as the user is concerned: the warning
    goes to the log file, and the field looks exactly like one whose rules all
    work. The next dictation is then the first hint that a correction never
    happened, and the line that caused it is not named anywhere. This is that
    line, shown under the field while it is being edited.

    Empty for an empty field: a field nobody has written in yet needs its
    placeholder, not a count of zero.

    A list long enough to hit the line ceiling gets its own sentence, and that
    sentence has to survive the empty case: 2 000 lines of comments produce no
    rule and no bad line either, so an early return that looked at those two
    alone said nothing at all about a spec whose tail was never read — the same
    silent shortening this line exists to prevent. Such a walk therefore reports
    "0 rules active" plus the ceiling, exactly like its sibling
    `fillers.describe_filler_phrases`, whose status is read next to this one.
    """
    issues: list[str] = []
    counts: dict = {}
    rules = parse_replacements(spec, issues, counts)
    if not rules and not issues and not counts.get("unread_lines"):
        return ""
    status = f"{len(rules)} rule{'' if len(rules) == 1 else 's'} active"
    if issues:
        shown = issues[:_MAX_REPORTED_ISSUES]
        listed = ", ".join(shown)
        hidden = len(issues) - len(shown)
        if hidden:
            listed += f", and {hidden} more"
        # "50+" once the collection cap was hit: the parser stopped collecting
        # there and does not know the real total, and a count that quietly
        # understates is worse than one that admits where it stops.
        total = len(issues)
        counted = f"{total}+" if total >= _MAX_COLLECTED_ISSUES else str(total)
        status += f" · {counted} line{'' if total == 1 else 's'} ignored: {listed}"
    status += "."
    if len(rules) >= _MAX_REPLACEMENT_RULES:
        # Its own sentence, not one of the ignored lines: the parser stops
        # counting at the cap, so it does not know how many lines came after it.
        status += f" Only the first {_MAX_REPLACEMENT_RULES} rules are used."
    elif counts.get("unread_lines"):
        # The other cap, and only when the rule cap did not fire: a list this
        # long that still holds fewer than the maximum number of rules is
        # mostly comments or typos, and the lines past the ceiling were never
        # read at all — a truncation nothing else on this line would mention.
        # From the parser's own flag, not a second splitlines() over a spec
        # whose size is the reason the ceiling exists.
        status += f" Only the first {_MAX_REPLACEMENT_LINES} lines are read."
    return status


def preview_replacements(sample: str, spec: str) -> str:
    """The line under the Text replacements "Try" field: what the rules in
    `spec` make of the sentence `sample`.

    `describe_replacements` says which lines were accepted, not what they do.
    Whether a rule catches the word at the start of a sentence, leaves a
    longer word alone ("scala => Scala" and "scalable"), or needs the words of
    a two-word term in exactly the order Whisper writes them was only found
    out by dictating and reading what arrived at the cursor. This runs the
    same rule application a finished transcript goes through (`_apply_rules`,
    behind `apply_replacements`), so the answer is the one a dictation would
    get — for the rules alone: the assistant runs before them and is not part
    of the preview.

    Empty for an empty sample (nothing typed yet needs its placeholder, not a
    verdict). "Unchanged" rather than "no rule matched": a rule that finds the
    word already spelled its way matches and changes nothing, and that is the
    fact the user can act on. Never raises — `_apply_rules` does not.
    """
    sample = str(sample or "")
    if not sample.strip():
        return ""
    rules = parse_replacements(spec)
    if not rules:
        return "No rule is active yet — write one in the field above to try it here."
    result = _apply_rules(sample, rules)
    if result == sample:
        return "Unchanged — no rule changes this sentence."
    if replacements_left_nothing(sample, result, rules):
        return "Result: nothing — the rules delete every word of it."
    return f"Result: {result}"


# What a rule writes to start a new line. Not a backslash code: a backslash is
# literal text in a replacement ("project folder => C:\new").
LINE_BREAK = "<newline>"
# The longest selection the History page offers to turn into a text
# replacement. A rule is for a word or a short term Whisper keeps getting
# wrong; a selected sentence is a copy, not a misheard word.
_MAX_RULE_SELECTION = 80
# What a selection is trimmed of before it becomes the search side of a rule:
# a word selected by double-click or drag usually brings the comma, period or
# quote next to it along, and whole-word matching would then never fire. "#"
# too: a rule line that starts with it is a comment.
_RULE_SELECTION_TRIM = " \t#.,;:!?…\"'“”„‘’‚«»()[]{}"


def replacement_rule_for(selected: str) -> str | None:
    """The search side of a text replacement rule for the text `selected` in a
    History transcript — None when that selection cannot be one.

    Not a rule: nothing (left) after trimming the punctuation around it, a
    selection across a line break (a rule is one line), one that contains the
    "=>" separator (it would split there) or one longer than
    _MAX_RULE_SELECTION. Qt-free, so the History page's context menu and its
    self-test share one answer.
    """
    text = str(selected or "")
    if any(ch in text for ch in "\n\r\u2028\u2029"):
        return None
    text = " ".join(text.split()).strip(_RULE_SELECTION_TRIM)
    if not text or "=>" in text or len(text) > _MAX_RULE_SELECTION:
        return None
    return text


def apply_replacements(text: str, spec: str) -> str:
    """`text` with the user's `find => replace` rules applied, in order.

    Whisper mis-hears the same domain words the same way every time — a product
    name, a colleague's surname, an acronym — and the initial prompt only
    *biases* recognition, it cannot guarantee a spelling. These rules are the
    deterministic second half of that: what the recognizer got wrong anyway is
    corrected before the text reaches the cursor.

    Matching is case-insensitive and on whole words, and the replacement is
    inserted exactly as written — one rule therefore catches the word at the
    start of a sentence as well as inside it, and always produces the spelling
    the user typed. The word-boundary guards are only added on a side that
    starts/ends with a word character, so a rule for “z.B.” or “:-)” still
    matches.

    Never raises: this runs on the worker thread between a finished dictation
    and its insertion, so a bad rule (a search term that is somehow not
    compilable even escaped) must cost the correction, never the transcript.
    """
    if not text:
        return text
    return _apply_rules(text, parse_replacements(spec))


def replacements_left_nothing(text: str, result: str, rules: list[tuple[str, str]]) -> bool:
    """Whether `rules` deleted everything that was said in `text`, so `result`
    (what `_apply_rules` made of it) is empty or only the punctuation around
    it — "Thank you." with the rule ``thank you =>`` is a lone ".", which
    nobody dictated.

    A transcript that had no words to begin with is not the rules' doing, and
    punctuation a rule writes for a word (``punkt => .``) is wanted output —
    one that only restyles punctuation (``... => …``) puts nothing there.
    Only punctuation counts: an emoji or a symbol is kept, whoever wrote it.
    Takes the parsed rules for the reason `_apply_rules` does.
    """
    import unicodedata

    def bare(part: str) -> bool:
        return all(ch.isspace() or unicodedata.category(ch).startswith("P") for ch in part)

    if not result.strip():
        return bool(text.strip())
    if bare(text) or not bare(result):
        return False
    for find, replace in rules:
        changed = _apply_rules(text, [(find, replace)])
        if changed != text and replace and bare(replace) and not bare(find):
            return False
        text = changed
    return True


def _apply_rules(text: str, rules: list[tuple[str, str]]) -> str:
    """`apply_replacements` for rules that are already parsed.

    Split out for `preview_replacements`, which parses the rules itself to
    tell "no rule is active" from "no rule changes this" and must not parse
    them a second time: the parser logs a warning for every malformed line,
    and the preview re-runs on every keystroke in either field. `App._process`
    needs the rules more than once per take as well. The regex
    construction stays in this one place, so the preview can never apply a
    rule differently from a dictation.
    """
    if not rules:
        return text
    import re

    for find, replace in rules:
        try:
            pattern = re.escape(find)
            if find[0].isalnum() or find[0] == "_":
                pattern = r"\b" + pattern
            if find[-1].isalnum() or find[-1] == "_":
                pattern = pattern + r"\b"
            if not replace:
                # An empty right-hand side deletes the word — and the blank
                # that separated it from its neighbour with it. Removing the
                # word alone left "over the  dog" in the inserted text and in
                # the history (#489). Spaces and tabs only: a line break next
                # to the word is the text's structure, not its spacing.
                text = re.sub(
                    r"([ \t]*)" + pattern + r"([ \t]*)",
                    lambda m: " " if m.group(1) and m.group(2) else "",
                    text,
                    flags=re.IGNORECASE,
                )
                continue
            if LINE_BREAK in replace.lower():
                text = _write_line_breaks(text, pattern, replace)
                continue
            # A backslash or \1 in the replacement is literal text here, not a
            # group reference — the user wrote a word, not a regex.
            text = re.sub(pattern, replace.replace("\\", r"\\"), text, flags=re.IGNORECASE)
        except Exception:
            log.exception("replacement rule %r could not be applied", find)
    return text


def _write_line_breaks(text: str, pattern: str, replace: str) -> str:
    """`text` with each match of `pattern` replaced by `replace`, whose
    LINE_BREAKs become real ones.

    Whisper writes a spoken "new line" like any other words, with punctuation
    of its own: "Milk. New line. Bread." The mark behind it belongs to the
    command and goes with it, and so do the blanks on the side where the line
    breaks. The mark before it ends the sentence and stays.
    """
    import re

    written = re.sub(re.escape(LINE_BREAK), "\n", replace, flags=re.IGNORECASE)
    before = r"[ \t]*" if written.startswith("\n") else ""
    after = r"[.,;:!?…]*" + (r"[ \t]*" if written.endswith("\n") else "")
    return re.sub(before + pattern + after, lambda _match: written, text, flags=re.IGNORECASE)
