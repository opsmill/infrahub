---
paths:
  - "backend/**/*.py"
  - "python_testcontainers/**/*.py"
---

# Python naming

Applies when naming a variable, a parameter, an attribute or a method.

- Name a variable, parameter or attribute after what it holds. A plural noun reads as a collection of data, so an object that acts on that data takes its role as the last word: `fingerprint_deleter` or `fingerprint_repository`, not `fingerprints`.
- Name a method after its action and the scope its parameters set. Join the scope with a preposition when the bare noun would read as the target: `delete_for_branch(branch)` deletes records that belong to a branch, while `delete_branch(branch)` reads as deleting the branch.
- Neighbouring code does not make a name right. When the name next to yours breaks these rules, name yours correctly and leave the neighbour for its own change.

Full reference: `dev/guidelines/backend/python.md` §"Naming Conventions".
