# Quickstart: validate that a `null` clears a schema value

Use these scenarios to check the feature end to end. The automated tests are listed in `tasks.md`; this guide is for a manual check against a running instance.

## Prerequisites

- A development instance started with `uv run invoke dev.start`.
- `infrahubctl` from the `python_sdk` submodule, configured with `INFRAHUB_ADDRESS` and `INFRAHUB_API_TOKEN`.

## Scenario 1: clear a regex on a branch and merge it (User Story 1)

1. Write `device.yml`:

   ```yaml
   version: "1.0"
   nodes:
     - name: Device
       namespace: Infra
       attributes:
         - name: name
           kind: Text
           unique: true
           parameters:
             regex: "^dev-"
   ```

2. Load it on main and create a branch:

   ```bash
   infrahubctl schema load device.yml
   infrahubctl branch create clear-regex
   ```

3. Change the file to `regex: null`, check it, and load it on the branch:

   ```bash
   infrahubctl schema check device.yml --branch clear-regex
   infrahubctl schema load device.yml --branch clear-regex
   ```

   Expected: the check shows a change to `parameters` for `name` (FR-008). The load does not report that the schema was already up to date, which is what it reports today. `GET /api/schema/InfraDevice?branch=clear-regex` shows `parameters.regex: null` and `regex: null` for `name`.

4. Create an `InfraDevice` named `router-1` on the branch, open a proposed change from `clear-regex` to main, and wait for the checks.

   Expected: the schema integrity check passes.

5. Merge the proposed change. Expected: `GET /api/schema/InfraDevice` on main shows no regex.

6. Load the file again on main. Expected: `infrahubctl` reports that the schema is already up to date.

## Scenario 2: clear `default_value` and keep `optional` (User Story 2, FR-003)

1. Load an attribute `status` of kind `Text` with `default_value: "up"` and no `optional` key.
2. Create a node of that kind without a value for `status`.
3. Load the attribute again with `default_value: null` and no `optional` key, then load the same file a second time.

Expected: `status` has no default value and `optional: true` after both loads. The node from step 2 keeps `status = "up"`.

## Scenario 3: a `null` off the allow-list (FR-006)

Load `branch: null` on an attribute. Expected: `infrahubctl` prints one warning of type `ignored_value` that names `branch`, and the schema does not change.

## Scenario 4: Git repository sync logs the warnings (FR-010)

Add a repository whose schema file contains the Scenario 3 attribute. Expected: the task log of the repository sync contains the same warning once, at warning level.

## Scenario 5: a `null` on NumberPool parameters is ignored (FR-004)

1. Load a node `InfraVlan` with an attribute `vlan_id` of kind `NumberPool`, `read_only: true` and `parameters: {ranges: [{start: 100, end: 199}]}`.
2. Load `parameters: null` on `vlan_id`.
3. Load `parameters: {ranges: null}` on `vlan_id`.

Expected after each load: `infrahubctl` prints one warning that names `vlan_id` (warning type `ignored_value`), `GET /api/schema/InfraVlan` still shows the range 100 to 199, and the NumberPool that Infrahub created for `vlan_id` still has the range 100 to 199.

## Scenario 6: clear a field of an attribute on a generic (FR-001)

1. Load a generic `InfraInterface` with an attribute `name` of kind `Text` and `parameters: {regex: "^eth"}`, and a node `InfraEthernet` that inherits from it.
2. Load `parameters.regex: null` on the generic's `name` attribute.

Expected: `GET /api/schema/InfraInterface` and `GET /api/schema/InfraEthernet` both show no regex for `name`.

## Scenario 7: removing a key keeps the value and warns (FR-012)

1. Copy `device.yml` from Scenario 1 to `shelf.yml`, change `name: Device` to `name: Shelf`, and load it with `regex: "^dev-"` on main. Scenario 1 leaves `router-1` on main, which does not match `^dev-`, so this scenario uses a node kind that has no nodes.
2. Remove the `regex` line and the `parameters` line from the file, and load the file again.

Expected: `infrahubctl` reports that the schema is already up to date and prints one warning of type `kept_value` that names `parameters.regex` and `InfraShelf.name`. `GET /api/schema/InfraShelf` still shows the regex. Loading `regex: null` then clears it, as in Scenario 1.

## Scenario 8: a key with no value does not clear (FR-013)

1. Load `shelf.yml` from Scenario 7 with `regex: "^dev-"` on main.
2. Remove the `regex` line and keep the `parameters:` line with nothing under it. Load the file again.

   Expected: the same result as Scenario 7: the schema is already up to date, one `kept_value` warning names `parameters.regex`, and the regex stays.

3. Change the line to `parameters: null` and run `infrahubctl schema format device.yml`.

   Expected: the formatted file still holds `parameters: null`. Loading it clears every parameter of `name`.

4. Write `{name: name, kind: Text, description: }` in flow style for the attribute and run `infrahubctl schema format shelf.yml`.

   Expected: the formatter refuses the file with an error and leaves it unchanged, because writing the empty value as `null` would change what the load does.

## Scenario 9: a `FULL` export keeps a required attribute required (FR-011, SC-005)

1. Write `cabinet.yml` with a node `InfraCabinet` that has a unique attribute `name` of kind `Text` and an attribute `status` of kind `Text` with `optional: false`. Load it on main and create a branch `export-target`. Scenario 1 leaves `router-1` on main without a `status`, so a required `status` cannot be added to `InfraDevice`.
2. Load the same file with `optional: true` on `status` on `export-target`.
3. Run `infrahubctl schema export --mode FULL --namespaces Infra --single-file`, then load the written `schema.yml` on `export-target`.

Expected: `GET /api/schema/InfraCabinet?branch=export-target` shows `optional: false` for `status`. With `--mode BRIEF` instead, the export has no `optional` key for `status`, and the attribute stays optional on `export-target`.
