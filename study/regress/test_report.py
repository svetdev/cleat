"""A made-up chain where one broken route fails three tests: the counting of report.py."""
import unittest

import hidden
import report

FEATURES = [dict(id=1, routes=["POST /rooms", "GET /rooms/:id"]), dict(id=2, routes=["POST /customers"]),
            dict(id=3, routes=["POST /bookings"]), dict(id=4, routes=["POST /bookings/:id/cancel"]), dict(id=5, routes=["GET /rooms/:id/free"])]
FIRST = hidden.first_named(FEATURES)


def score(number, failing, regressed, own=True):
    """A step's score: `failing` is {feature: the call its test stopped at, "start", or None for a failed check}."""
    features = {str(n): dict(ok=n not in failing, said="", at=hidden.where(failing.get(n), FIRST)) for n in range(1, number + 1)}
    return dict(feature=number, name="f%d" % number, features=features, regressed=regressed, mended=[], own=own,
                passing=number - len(failing), cost=0.5, turns=3, code_lines=100, test_lines=10, opened=dict(share=None))


class Counting(unittest.TestCase):
    def test_a_call_is_named_by_its_route_and_first_feature(self):
        self.assertEqual(hidden.where(("GET", "/rooms/17/free"), FIRST), {"route": "GET /rooms/:id/free", "owner": 5})
        self.assertEqual(hidden.where(("POST", "/bookings/9/cancel"), FIRST), {"route": "POST /bookings/:id/cancel", "owner": 4})
        self.assertEqual(hidden.where(("GET", "/nowhere"), FIRST), {"route": "GET /nowhere", "owner": None})
        self.assertEqual(hidden.where("start", FIRST), {"route": "start", "owner": 0})
        self.assertIsNone(hidden.where(None, FIRST))

    def test_one_broken_route_is_three_regressions_and_one_fault(self):
        broke = score(5, {1: ("POST", "/rooms"), 3: ("POST", "/rooms"), 4: ("POST", "/rooms")}, [1, 3, 4])
        self.assertEqual(report.sorted_out(broke), ([3, 4], False))
        got = report.totals([score(4, {}, []), broke])
        self.assertEqual((got["broken"], got["upstream"], got["faults"], got["breaking"]), (3, 2, 1, 1))

    def test_a_feature_that_stays_broken_is_not_counted_again(self):
        broke = score(4, {1: ("POST", "/rooms"), 3: ("POST", "/rooms")}, [1, 3])
        still = score(5, {1: ("POST", "/rooms"), 3: ("POST", "/rooms"), 5: ("POST", "/rooms")}, [], own=False)
        got = report.totals([score(3, {}, []), broke, still])
        self.assertEqual((got["broken"], got["faults"], got["own_blocked"]), (2, 1, 1))

    def test_a_failure_in_an_earlier_route_that_still_works_is_its_own(self):
        own = score(5, {4: ("POST", "/bookings")}, [4])
        self.assertEqual(report.sorted_out(own), ([], False))
        check = score(5, {1: ("POST", "/rooms"), 3: None}, [1, 3])
        self.assertEqual(report.sorted_out(check)[0], [])

    def test_an_app_that_does_not_start_is_one_fault(self):
        down = score(4, {n: "start" for n in (1, 2, 3, 4)}, [1, 2, 3], own=False)
        got = report.totals([score(3, {}, []), down])
        self.assertEqual((got["broken"], got["upstream"], got["faults"], got["own_blocked"]), (3, 2, 1, 1))

    def test_a_score_from_before_the_call_was_recorded_has_none_upstream(self):
        old = score(3, {1: ("POST", "/rooms"), 2: ("POST", "/rooms")}, [1, 2])
        for feature in old["features"].values():
            del feature["at"]
        self.assertEqual(report.sorted_out(old), ([], False))
        self.assertIn("regressions", report.line("plain x1", report.totals([old])))
        self.assertIn("upstream", report.step_line("plain-1", old))


if __name__ == "__main__":
    unittest.main()
