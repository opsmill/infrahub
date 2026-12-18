# How we would like reports written

## Layout and length

- Under one page, with these sections in this order: Summary, Attacker's starting position, Affected code,
  Reproduction, Impact, Severity, Suggested fix.
- Start the title with the area, for example "GraphQL", "Permissions", "Authentication", "Webhooks" or "Frontend",
  followed by what an attacker can do.

## What every report should state

- The commit that was scanned.
- The attacker's starting position: anonymous, or a signed-in account with its role, its global permissions and its
  object permissions, and the branch the request runs on.
- The API endpoint, GraphQL query or mutation, or frontend page that reaches the faulty code, and the file paths and
  line numbers of that code.
- Whether the proof of concept was run against the API server in the image, or the finding comes only from reading
  the code.
- Which rule in `threat_model.md` the severity comes from.

## Style

- Plain English and short sentences.
- One root cause per report. Findings that share the same missing check go in one report that lists each place.
- Give the proof of concept as a `curl` command or a short Python script against `http://localhost:8000`, started
  with `.oss-scanner/start-services.sh all`. Include the requests that create the account and role it uses.
