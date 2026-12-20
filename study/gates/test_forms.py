"""A made-up draft and refusal: what forms.py measures, and which edits it replays."""
import unittest

import forms

DRAFT = '''
def pick(env, flags):
    """Docstring."""
    if env.get("A") or env.get("B"):
        return True
    for flag in flags:
        if flag:
            return False
    return None
'''
LEFT = '''
def pick(env, flags):
    seen = {"A": True, "B": True}.get(env.get("KIND"))
    seen |= bool(env.get("B"))
    return seen if seen else next(filter(None, flags), None)
'''
REFUSAL = """  FAIL  complexity
        FAIL: 1 baselined production function(s) got worse — the ratchet only tightens:
          src/app/cli.py:2  cc 5, 8 lines, was cc 3, 6 lines  def pick(env, flags):
        NOTE: 1 baselined production function(s) improved — the baseline still records the old value:
          src/app/cli.py:40  cc 9, 38 lines, baseline says cc 9, 39 lines  def other(
"""


class Measuring(unittest.TestCase):
    def test_a_draft_reads_as_the_gate_reads_it(self):
        draft = forms.shape(DRAFT, "pick")
        self.assertEqual((draft.cc, draft.lines, draft.decisions, draft.or_assign), (5, 8, 4, False))

    def test_unseen_forms_count_as_decisions(self):
        left = forms.shape(LEFT, "pick")
        self.assertEqual((left.cc, left.decisions, left.or_assign), (2, 5, True))
        self.assertIsNone(forms.shape(LEFT, "absent"))

    def test_the_refusal_gives_the_draft_and_not_a_noted_function(self):
        self.assertEqual(forms.reported(REFUSAL, "pick"), (5, 8))
        self.assertIsNone(forms.reported(REFUSAL, "other"))

    def test_only_edits_to_the_file_are_replayed(self):
        edit = dict(name="Edit", input=dict(file_path="/work/repo/src/app/cli.py", old_string="x = 1", new_string="x = 2"))
        self.assertEqual(forms.applied("x = 1\nx = 1\n", edit, "src/app/cli.py"), "x = 2\nx = 1\n")
        self.assertEqual(forms.applied("x = 1\n", edit, "src/app/other.py"), "x = 1\n")
        edit["input"]["replace_all"] = True
        self.assertEqual(forms.applied("x = 1\nx = 1\n", edit, "src/app/cli.py"), "x = 2\nx = 2\n")
        write = dict(name="Write", input=dict(file_path="/work/repo/src/app/cli.py", content="y = 0\n"))
        self.assertEqual(forms.applied("x = 1\n", write, "src/app/cli.py"), "y = 0\n")


if __name__ == "__main__":
    unittest.main()
