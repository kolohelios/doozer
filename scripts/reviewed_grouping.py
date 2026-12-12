"""Pack an already-reviewed pair of ranked matches without changing scores."""


def choose_pair(hits, members, limit):
    """The caller must bind and verify the review before calling this function."""
    plain = hits[:limit]
    matched = [(i, hit) for i, hit in enumerate(hits) if hit["claim"]["id"] in members]
    if len(matched) != 2 or {hit["claim"]["id"] for _, hit in matched} != set(members):
        return "leave-unchanged", plain
    (first_index, first), (second_index, _) = matched
    candidate = [{**first, "reviewed_matches": [hit for _, hit in matched]} if i == first_index else hit
                 for i, hit in enumerate(hits) if i != second_index][:limit]
    visible = {hit["claim"]["id"] for hit in plain}
    if any(hit["claim"]["id"] not in visible for hit in candidate):
        return "group-reviewed", candidate
    return "leave-unchanged", plain
