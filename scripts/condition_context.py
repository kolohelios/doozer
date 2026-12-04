"""Narrow contextual checks for the offline comparison-compiler replay."""

import re


LABEL = r"[a-z]+(?:-[a-z]+)*"
MINUTES = r"(?:0|[1-9][0-9]{0,3}|a dozen|twelve|thirteen|thirty-one)"
COMPARISON = rf"(?:more than|at least|fewer than|at most|exactly) {MINUTES} (?:whole )?minutes? (?:before closing|left)"
CLOSING = r"(?:before closing|whenever the building hasn't closed yet)"
FEWER = rf"(?:once there are )?{MINUTES} minutes or fewer left(?:, including closing time)?"
AWAY = rf"closing is still at least {MINUTES} whole minutes away"
TIME = rf"(?:{COMPARISON}|{CLOSING}|{FEWER})"

# Full sentences only. Do not search for positive substrings inside examples,
# negations, compound conditions, or uncited portions of a sentence.
SENTENCES = tuple(re.compile(pattern, re.ASCII) for pattern in (
    rf"(?P<audience>{LABEL}) can leave trays on the (?P<route>{LABEL}) (?P<phrase>{TIME})\.",
    rf"(?P<audience>{LABEL}) should go to the (?P<route>{LABEL}) (?P<phrase>{TIME})\.",
    rf"for (?P<audience>{LABEL}) with (?P<phrase>{TIME}), use the (?P<route>{LABEL}) for trays\.",
    rf"(?P<audience>{LABEL}) can use the badge (?P<route>{LABEL}) if (?P<phrase>{AWAY})\.",
    rf"(?P<audience>{LABEL}) (?:must|should) use the (?P<route>{LABEL}) (?P<phrase>{TIME})\.",
))
OPERATORS = {"more than": "gt", "at least": "ge", "fewer than": "lt", "at most": "le", "exactly": "eq"}
WORDS = {"a dozen": 12, "twelve": 12, "thirteen": 13, "thirty-one": 31}


def parse(phrase):
    text = phrase.casefold()
    if text == "hasn't closed yet" or re.fullmatch(CLOSING, text):
        return "gt", 0
    if match := re.fullmatch(rf"(?:once there are )?({MINUTES}) minutes or fewer left(?:, including closing time)?", text):
        word = match[1]
        return "le", WORDS[word] if word in WORDS else int(word)
    match = re.fullmatch(rf"(?:closing is still )?(more than|at least|fewer than|at most|exactly) ({MINUTES}) (?:whole )?minutes? (?:before closing|left|away)", text)
    if match:
        op, word = match.groups()
        return OPERATORS[op], WORDS[word] if word in WORDS else int(word)
    return None


def _audience(label, allowed):
    matches = [key for key in allowed if label in {key, key + "s"}]
    return matches[0] if len(matches) == 1 else None


def sentences(text, audiences, routes):
    """Return recognized full-sentence and temporal ranges; otherwise withhold the source."""
    position = 0
    result = []
    for entry in re.finditer(r"\s*([^.!?]+\.)", text, re.ASCII):
        if entry.start() != position:
            return []
        start, end = entry.span(1)
        sentence = entry[1]
        lowered = sentence.lower()  # Grammar is ASCII, and offsets must remain literal.
        if not sentence.isascii():
            return []
        match = next((m for pattern in SENTENCES if (m := pattern.fullmatch(lowered))), None)
        if match is None:
            return []
        audience = _audience(match["audience"], audiences)
        route = match["route"]
        if audience is None or route not in routes:
            return []
        byte_start = len(text[:start].encode())
        time_start, time_end = match.span("phrase")
        result.append({"range": (byte_start, byte_start + len(sentence)), "time_range": (byte_start + time_start, byte_start + time_end),
                       "audience": audience, "route": route, "comparison": parse(match["phrase"])})
        position = end
    return result if not text[position:].strip() else []


def rejected_proposal(text, audiences, routes):
    match = re.fullmatch(rf"could (?P<audience>{LABEL}) use the (?P<route>{LABEL}) with {MINUTES} minutes still to go\? "
                         r"we aren't making that change\.", text.casefold())
    return bool(match and _audience(match["audience"], audiences) and match["route"] in routes)


def supports(anchors, rule, quote, spans, comparisons):
    # Only complete affirmative sentences are covered by this grammar.
    if rule["effect"] != "use" or len(spans) != 1:
        return None
    span, = spans
    comparison, = comparisons
    for anchor in anchors:
        start, end = anchor["range"]
        lo, hi = anchor["time_range"]
        if (quote["startByte"] <= start < end <= quote["endByte"] and lo <= span["startByte"] < span["endByte"] <= hi
                and (rule["audience"], rule["route"]) == (anchor["audience"], anchor["route"])
                and parse(span["quote"]) == comparison == anchor["comparison"]):
            return anchor["range"]
    return None
