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


def _sentences(text):
    position = 0
    result = []
    if not text.isascii():  # Grammar is ASCII, so character ranges are literal byte ranges.
        return []
    for entry in re.finditer(r"\s*([^.!?]+\.)", text, re.ASCII):
        if entry.start() != position:
            return []
        result.append((entry.span(1), entry[1].lower()))
        position = entry.end()
    return result if not text[position:].strip() else []


def sentences(text, audiences, routes):
    """Return recognized full-sentence and temporal ranges; otherwise withhold the source."""
    result = []
    for (byte_start, end), lowered in _sentences(text):
        match = next((m for pattern in SENTENCES if (m := pattern.fullmatch(lowered))), None)
        if match is None:
            return []
        audience = _audience(match["audience"], audiences)
        route = match["route"]
        if audience is None or route not in routes:
            return []
        time_start, time_end = match.span("phrase")
        result.append({"range": (byte_start, end), "time_range": (byte_start + time_start, byte_start + time_end),
                       "audience": audience, "route": route, "comparison": parse(match["phrase"])})
    return result


def scoped_sentences(text, audiences, routes):
    """Recognize complete heading/early/late blocks, with optional immediate prohibition."""
    entries = _sentences(text)
    result, included, excluded = [], set(), set()
    i = 0
    while i < len(entries):
        heading_range, heading = entries[i]
        head = re.fullmatch(rf"the return instructions below are for ({LABEL}) ({LABEL})s\.", heading)
        if head is None or i + 2 >= len(entries):
            return []
        audience, item = _audience(head[1], audiences), head[2]
        if audience is None or audience in excluded:
            return []
        included.add(audience)
        (early_range, early), (late_range, late) = entries[i + 1:i + 3]
        early_match = re.fullmatch(
            rf"if (?:you've got|there are) (?P<time>more than (?:a half hour|[1-9][0-9]{{0,3}} minutes) before closing), "
            rf"(?:drop|put) the {item} in the (?P<route>{LABEL})\.", early)
        late_match = re.fullmatch(
            rf"(?P<time>once the clock reaches the (?P<number>half-hour|[1-9][0-9]{{0,3}}-minute) mark), "
            rf"hand it to the (?P<route>{LABEL}) instead; the (?P=route) stays until closing itself\.", late)
        if not early_match or not late_match:
            return []
        threshold = 30 if late_match["number"] == "half-hour" else int(late_match["number"].split("-", 1)[0])
        early_time = early_match["time"]
        expected = ("gt", 30) if early_time == "more than a half hour before closing" else parse(early_time)
        early_route, late_route = early_match["route"], late_match["route"]
        if expected != ("gt", threshold) or early_route == late_route or not {early_route, late_route} <= set(routes):
            return []

        def anchor(location, route, effect, terms, *links):
            return {"range": location, "audience": audience, "route": route, "effect": effect,
                    "terms": terms, "links": {"audience-heading": heading_range, **dict(links)}}

        early_term = (early_range[0] + early_match.start("time"), early_range[0] + early_match.end("time"))
        late_term = (late_range[0] + late_match.start("time"), late_range[0] + late_match.end("time"))
        result.append(anchor(early_range, early_route, "use", {early_term: ("gt", threshold)}))
        result.append(anchor(late_range, late_route, "use", {late_term: ("le", threshold)}, ("closing-clock", early_range)))
        i += 3
        if i < len(entries):
            ref_range, ref = entries[i]
            prohibition = re.fullmatch(rf"keep {item}s out of the {early_route} (?P<ref>during that stretch)\.", ref)
            if prohibition:
                pronoun = (ref_range[0] + prohibition.start("ref"), ref_range[0] + prohibition.end("ref"))
                result.append(anchor(ref_range, early_route, "do-not-use", {late_term: ("le", threshold), pronoun: ("le", threshold)},
                                     ("closing-clock", early_range), ("window-antecedent", late_range)))
                i += 1
        if i < len(entries):
            exclusion = re.fullmatch(rf"({LABEL}) {item}s aren't covered here\.", entries[i][1])
            if exclusion:
                key = _audience(exclusion[1], audiences)
                if key is None or key in included:
                    return []
                excluded.add(key)
                i += 1
    return result


def supports_linked(anchors, rule, quote, spans, comparisons):
    for anchor in anchors:
        start, end = anchor["range"]
        if not (quote["startByte"] <= start < end <= quote["endByte"]
                and all(rule[k] == anchor[k] for k in ("audience", "route", "effect"))):
            continue
        # A reference may repeat its antecedent's comparison, but must not widen it.
        if all(quote["startByte"] <= span["startByte"] < span["endByte"] <= quote["endByte"]
               and anchor["terms"].get((span["startByte"], span["endByte"])) == comparison
               for span, comparison in zip(spans, comparisons, strict=True)):
            return anchor
    return None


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
