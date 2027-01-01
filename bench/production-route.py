"""Offline policy experiment for a Nauvis research route. Standard library only.

Run python bench/production-route.py [snapshot.json] or pass --test.
Output is a list of candidate goals. No game connection or model is used.
"""
import json
import sys
import unittest
from dataclasses import dataclass, field, replace
from typing import FrozenSet


@dataclass(frozen=True)
class Snapshot:
    # These defaults describe the example, not a fallback for incomplete scans.
    research: str = "empty"
    research_candidates: tuple = ()
    red_ready: bool = True
    lab_count: int = 1
    green_recipe: str = "unknown"
    green_assemblers: int = 0
    belts_available: bool = True
    inserters_available: bool = True
    spare_kw: int = 100
    required_kw: int = 250  # Example incremental load plus reserve
    power_satisfied: bool = True
    green_made_per_min: float = 0
    green_consumed_per_min: float = 0
    green_research_advanced: bool = False
    sustained_ticks: int = 0
    target_per_min: int = 5
    free_engineers: int = 3
    claimed: FrozenSet[str] = field(default_factory=frozenset)
    blocked: FrozenSet[str] = field(default_factory=frozenset)


def evaluate(s):
    if s.research not in ("empty", "active", "paused"):
        raise ValueError("unrecognized research state")
    if s.green_recipe not in ("unknown", "locked", "unlocked"):
        raise ValueError("unrecognized recipe state")
    if s.target_per_min <= 0 or s.required_kw < 0 or s.free_engineers < 0:
        raise ValueError("invalid target, power budget or free crew count")
    if s.research == "paused":
        return {"status": "paused", "goals": []}
    if (s.research == "active" and s.lab_count > 0 and s.power_satisfied and s.red_ready
            and s.green_recipe == "unlocked" and s.green_assemblers > 0
            and s.green_research_advanced
            and s.green_made_per_min >= s.green_consumed_per_min
            and s.green_consumed_per_min >= s.target_per_min
            and s.sustained_ticks >= 3600):
        return {"status": "checkpoint_met", "goals": []}

    candidates = []
    if not s.power_satisfied:
        candidates.append("restore_power")
    if s.lab_count == 0:
        candidates.append("plan_lab")
    elif not s.red_ready:
        candidates.append("diagnose_red_supply")
    elif s.research == "empty":
        # The adapter must filter by prerequisites, packs and route relevance.
        candidates.append("research/" + sorted(s.research_candidates)[0]
                          if s.research_candidates else "resolve_research_options")

    if s.power_satisfied and s.spare_kw < s.required_kw and not s.green_assemblers:
        candidates.append("plan_power_expansion")
    if s.green_recipe == "unknown":
        candidates.append("check_green_recipe")
    elif s.green_recipe == "locked":
        candidates.append("resolve_green_prerequisites")
    else:
        if not s.belts_available:
            candidates.append("diagnose_belt_supply")
        if not s.inserters_available:
            candidates.append("diagnose_inserter_supply")
        if s.green_assemblers:
            if (s.green_consumed_per_min < s.target_per_min
                    or s.green_made_per_min < s.green_consumed_per_min):
                candidates.append("trace_green_to_lab")
        elif (s.belts_available and s.inserters_available and s.power_satisfied
              and s.spare_kw >= s.required_kw and s.lab_count > 0):
            candidates.append("plan_green_line")

    ready = [g for g in candidates if g not in s.claimed and g not in s.blocked]
    goals = ready[:s.free_engineers]
    status = "ready" if goals else "waiting" if candidates else "measuring"
    return {"status": status, "goals": goals,
            "blocked": [g for g in candidates if g in s.blocked],
            "claimed": [g for g in candidates if g in s.claimed]}


class RouteTests(unittest.TestCase):
    def test_replay_with_delayed_power_and_a_player_built_line(self):
        # External observations advance the example. No task is assumed successful.
        s = Snapshot(research_candidates=("route-prerequisite",))
        self.assertEqual(evaluate(s)["goals"][0], "research/route-prerequisite")
        s = replace(s, research="active", blocked={"plan_power_expansion"},
                    green_recipe="unlocked", inserters_available=False)
        self.assertEqual(evaluate(s)["goals"], ["diagnose_inserter_supply"])
        s = replace(s, blocked=set(), spare_kw=500, inserters_available=True)
        self.assertEqual(evaluate(s)["goals"], ["plan_green_line"])
        s = replace(s, green_assemblers=1)
        self.assertEqual(evaluate(s)["goals"], ["trace_green_to_lab"])
        s = replace(s, green_made_per_min=6, green_consumed_per_min=6,
                    green_research_advanced=True, sustained_ticks=3600)
        self.assertEqual(evaluate(s)["status"], "checkpoint_met")

    def test_starter(self):
        self.assertEqual(evaluate(Snapshot())["goals"], [
            "resolve_research_options", "plan_power_expansion", "check_green_recipe"])

    def test_skip_blocked_and_claimed(self):
        s = Snapshot(blocked={"resolve_research_options"},
                     claimed={"plan_power_expansion"}, free_engineers=1)
        self.assertEqual(evaluate(s)["goals"], ["check_green_recipe"])

    def test_reuse_and_dependencies(self):
        s = Snapshot(research="active", green_recipe="unlocked")
        self.assertEqual(evaluate(s)["goals"], ["plan_power_expansion"])
        s = replace(s, spare_kw=400)
        self.assertEqual(evaluate(s)["goals"], ["plan_green_line"])
        self.assertEqual(evaluate(replace(s, green_assemblers=1))["goals"],
                         ["trace_green_to_lab"])
        self.assertEqual(evaluate(replace(s, belts_available=False))["goals"],
                         ["diagnose_belt_supply"])

    def test_measure_actual_consumption(self):
        s = Snapshot(research="active", green_recipe="unlocked", green_assemblers=1,
                     green_made_per_min=5, green_consumed_per_min=5,
                     green_research_advanced=True, sustained_ticks=3599)
        self.assertEqual(evaluate(s)["status"], "measuring")
        self.assertEqual(evaluate(replace(s, sustained_ticks=3600))["status"],
                         "checkpoint_met")

    def test_consumption_alone_cannot_pass(self):
        s = Snapshot(research="active", green_recipe="unlocked", green_assemblers=1,
                     green_made_per_min=6, green_consumed_per_min=6,
                     green_research_advanced=True, sustained_ticks=3600)
        for change in (dict(red_ready=False), dict(green_recipe="locked"),
                       dict(green_assemblers=0), dict(green_made_per_min=5),
                       dict(green_research_advanced=False), dict(power_satisfied=False)):
            with self.subTest(change=change):
                self.assertNotEqual(evaluate(replace(s, **change))["status"], "checkpoint_met")

    def test_do_not_override_player_or_double_assign(self):
        self.assertEqual(evaluate(Snapshot(research="paused"))["goals"], [])
        self.assertEqual(evaluate(Snapshot(free_engineers=0))["goals"], [])
        self.assertFalse(any(g.startswith("research/") for g in
                             evaluate(Snapshot(research="active"))["goals"]))

    def test_deterministic_research_choice(self):
        s = Snapshot(research_candidates=("b", "a"), free_engineers=1)
        self.assertEqual(evaluate(s)["goals"], ["research/a"])
        self.assertEqual(evaluate(s), evaluate(replace(s, research_candidates=("a", "b"))))


if __name__ == "__main__":
    if sys.argv[1:] == ["--test"]:
        unittest.main(argv=sys.argv[:1])
    elif len(sys.argv) == 1:
        print(json.dumps(evaluate(Snapshot()), indent=2))
    else:
        with open(sys.argv[1], encoding="utf-8") as source:
            raw = json.load(source)
        missing = set(Snapshot.__annotations__) - set(raw)
        if missing:
            raise ValueError("missing fields " + ", ".join(sorted(missing)))
        print(json.dumps(evaluate(Snapshot(**raw)), indent=2))
