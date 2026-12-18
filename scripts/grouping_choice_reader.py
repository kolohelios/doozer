"""Read-only display-label layout control for an explicit reader task."""

import argparse
from hashlib import sha256
import json

from scripts import grouping_choice as trial


FIXTURE_SHA256 = "9e253fbb06ababce3317694a329d1a7f9d22d6bd6bafb6b4dd1f4d2d907ec61a"
REQUIRED = {"routes": {"guide", "exception"}, "wording": {"guide", "notice"}}


def view(raw, tasks, *, limit, proposed_action=None):
    if sha256(raw).hexdigest() != FIXTURE_SHA256:
        raise ValueError("requires the exact reviewed display-label fixture")
    tasks = set(tasks)
    if not tasks or not tasks <= REQUIRED.keys() or type(limit) is not int or limit not in (2, 3):
        raise ValueError("supply an explicit reviewed task and a two- or three-row limit")
    if proposed_action is not None and proposed_action not in trial.ACTIONS:
        raise ValueError("unknown proposed grouping action")
    fixture = json.loads(raw)
    required = set().union(*(REQUIRED[task] for task in tasks))
    base = {"tasks": sorted(tasks), "limit": limit, "scope": fixture["scope"], "required_originals": sorted(required)}
    actions = trial.ACTIONS
    if proposed_action is not None:
        actions = (proposed_action,)
        base["proposed_action"] = proposed_action
    alternatives = {}
    for action in actions:
        layout = trial.render(fixture, action)
        missing = required - {row["id"] for row in layout["rows"]}
        if not missing:
            return {**base, "status": "fits", "action": action, "view": layout}
        links = layout["follow"] + [link for row in layout["rows"] for link in row.get("follow", [])]
        alternatives[action] = {"visible_ids": [row["id"] for row in layout["rows"]],
                                "required_but_linked": [link for link in links if link["id"] in missing]}
    if proposed_action is not None:
        return {**base, "status": "proposal-does-not-fit", "action": None, "view": None,
                **alternatives[proposed_action]}
    if limit >= len(required):
        return {**base, "status": "fits", "action": "show-originals",
                "view": {"scope": fixture["scope"], "rows": [trial.bundle(fixture, key) for key in fixture["bundles"]],
                         "follow": []}}
    return {**base, "status": "does-not-fit", "action": None, "view": None,
            "minimum_rows_in_this_fixture": len(required), "alternatives": alternatives}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", required=True, action="append", choices=tuple(REQUIRED))
    parser.add_argument("--limit", required=True, type=int, choices=(2, 3))
    parser.add_argument("--proposed-action", choices=trial.ACTIONS, help="Check only this layout, without a fallback")
    args = parser.parse_args(argv)
    try:
        result = view(trial.FIXTURE.read_bytes(), args.task, limit=args.limit, proposed_action=args.proposed_action)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "fits" else 2


if __name__ == "__main__":
    raise SystemExit(main())
