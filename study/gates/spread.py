"""spread — where a tree's size sits: in its functions or in its files. No agent, no tokens.

  spread.py <tree> <suffixes> [<tree> ...]

  spread.py ~/study/chains/cleat-1/snapshots/100 .py
  spread.py ~/study/chains/cleat-1/snapshots/100 .py ~/study/chains/plain-1/snapshots/100

For the question a gate on function size leaves open: does the size it takes out of a function
leave the file, or stay in it as more functions? `suffixes` are the production file endings,
comma separated; test files are left out by name, as in reach.py. One row per tree: production
files, non-blank lines, functions, the median and upper-decile function length, the upper decile
of functions per file, the largest file, and the share of lines in files over 500 lines. Compare
trees that started from the same commit. Needs `pip install lizard`.
"""
import os
import sys

import lizard

from reach import production

SKIP = {".git", ".venv", "node_modules", "target", "quality", "build", "dist", "__pycache__"}
BIG = 500


def sources(tree, suffixes):
    for folder, names, files in os.walk(tree):
        names[:] = [name for name in names if name not in SKIP]
        for name in files:
            path = os.path.join(folder, name)
            if production(os.path.relpath(path, tree), suffixes):
                yield path


def lines(path):
    with open(path, errors="replace") as text:
        return sum(1 for line in text if line.strip())


def decile(values):
    ordered = sorted(values)
    return ordered[int(len(ordered) * 0.9)] if ordered else 0


def median(values):
    ordered = sorted(values)
    return ordered[len(ordered) // 2] if ordered else 0


def measure(tree, suffixes):
    sizes, lengths, per_file = [], [], []
    for path in sources(tree, suffixes):
        functions = lizard.analyze_file(path).function_list
        sizes.append(lines(path))
        lengths.extend(function.nloc for function in functions)
        per_file.append(len(functions))
    total = sum(sizes)
    big = sum(size for size in sizes if size > BIG)
    return [len(sizes), total, len(lengths), median(lengths), decile(lengths), max(lengths, default=0),
            decile(per_file), max(sizes, default=0), f"{100 * big / total:.1f}%" if total else "none"]


HEAD = ["files", "lines", "functions", "fn median", "fn p90", "fn max", "fns/file p90", "largest file", f"lines in files >{BIG}"]


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    suffixes = tuple(sys.argv[2].split(","))
    print(" | ".join(HEAD + ["tree"]))
    for tree in [sys.argv[1], *sys.argv[3:]]:
        print(" | ".join(str(cell) for cell in measure(tree, suffixes) + [tree]))


if __name__ == "__main__":
    main()
