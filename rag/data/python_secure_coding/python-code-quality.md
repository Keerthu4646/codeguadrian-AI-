Source: https://peps.python.org/pep-0008/
topic: code-quality
language: python
# Python maintainability guidance (code smells)
- Mutable default arguments (`def f(x, items=[])`) are shared between calls; use `None` and create the
  list inside the function.
- Unused imports and variables add noise and can hide mistakes; remove them.
- Functions with many parameters (more than 5) or many statements (more than about 30) are hard to test;
  split them or group parameters into a dataclass.
- Deeply nested `if` blocks are hard to read; combine conditions or return early.
- Code after an unconditional `return` never runs (dead code).
- Unexplained numeric literals (magic numbers) should be named constants.
- Single-letter function names (except short lambdas) hide intent; use descriptive names.
- Duplicated functions should be merged into one parameterised helper.
