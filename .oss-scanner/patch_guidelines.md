# How we would like patches made

## Size and scope of a fix

- Fix the root cause in the layer that owns the check, not only the call site the proof of concept uses.
  `dev/knowledge/backend/permissions.md` describes where permissions are enforced.
- When the same check is missing in several places, fix all of them in the same patch.
- No refactoring or unrelated changes.

## Code style

- Follow `dev/guidelines/backend/python.md` and the code around the change. Add type hints to new functions.
- Write a comment only to explain why, in one sentence, as `dev/guidelines/code-doc-style.md` describes. Do not put
  report IDs or ticket references in code, comments or test names.
- Format backend code with `uv run invoke format` and frontend code with `cd frontend/app && pnpm biome:fix`.

## Tests

- Add a test that fails without the fix and passes with it.
  - Backend: `dev/guidelines/backend/testing.md` describes which tier to use. Tests without a database go under
    `backend/tests/unit/`. Tests that use the database go under `backend/tests/component/` and run against the
    services that `.oss-scanner/start-services.sh deps` starts.
  - Frontend: under `frontend/app/tests/unit/`.

## Branch, commit message and changelog

- Make the patch against the `stable` branch.
- Write the commit subject as `fix: <what changed>`.
- Add a changelog fragment `changelog/+<short-name>.security.md` with one sentence on what the fix prevents.
