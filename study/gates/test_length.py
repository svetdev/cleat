"""A made-up refusal with a NOTE in it: what length.py reads as refused, and what each rule leaves."""
import unittest

import length

SAID = """  ok    escapes
  FAIL  complexity
        FAIL: 2 new production function(s) over the complexity gate (cyclomatic > 8 or body > 60 lines), beyond the 3 the baseline holds:
          App/Social Sharing/Share View.swift:20  cc 1, 70 lines  func layout() {
          App/Feed.swift:9  cc 4, 130 lines  var body: some View {
        FAIL: 1 baselined production function(s) got worse — the ratchet only tightens:
          App/Feed.swift:200  cc 12, 66 lines, was cc 12, 58 lines  func reload() {
        Make the function simpler: fewer decisions.
        NOTE: 1 baselined production function(s) improved — the baseline still records the old value:
          App/Player.swift:563  cc 13, 38 lines, baseline says cc 21, 41 lines  private func fire() {
        Tighten the baseline (this only ever lowers it): quality/bin/check-complexity.py --tighten
  ok    manifests
gate: 3 gate(s), 1 failed.
"""


class Reading(unittest.TestCase):
    def test_a_function_under_a_note_is_not_refused(self):
        found = length.named(SAID)
        self.assertEqual([(f.file, f.line, f.cc, f.lines, f.was_cc) for f in found], [
            ("App/Social Sharing/Share View.swift", 20, 1, 70, None), ("App/Feed.swift", 9, 4, 130, None),
            ("App/Feed.swift", 200, 12, 66, 12)])

    def test_a_commit_with_no_complexity_refusal_names_nothing(self):
        self.assertEqual(length.named("  ok    complexity\n          a.py:1  cc 9, 70 lines  def f(\n"), [])

    def test_a_rule_frees_a_function_by_its_own_numbers(self):
        plain, screen, branchy = length.named(SAID)
        self.assertEqual([length.over(plain, k, 60) for k in (0, 1)], [True, False])
        self.assertEqual([length.over(screen, k, n) for k, n in ((2, 60), (4, 60), (0, 120), (0, 150))], [True, False, True, False])
        self.assertTrue(length.over(branchy, 8, 60))
        self.assertFalse(length.branchy_growth(branchy))
        self.assertTrue(length.branchy_growth(branchy._replace(cc=14)))
        self.assertTrue(length.branchy_growth(branchy._replace(was_cc=None)))

    def test_kinds_are_told_by_length_and_cyclomatic(self):
        plain, screen, branchy = length.named(SAID)
        self.assertEqual([length.kind(f) for f in (plain, screen, branchy)], list(length.KINDS))
        self.assertIsNone(length.kind(screen._replace(lines=40)))


if __name__ == "__main__":
    unittest.main()
