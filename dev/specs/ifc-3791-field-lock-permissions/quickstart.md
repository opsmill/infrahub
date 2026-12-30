# Quickstart: Field lock from permissions

## Automated checks

```bash
cd frontend && pnpm exec biome ci .
cd frontend/app && pnpm knip && pnpm exec betterer ci
cd frontend/app && pnpm vitest run src/entities/permission src/entities/nodes src/shared/components/form src/shared/api
uv run pytest -c tests/e2e/pytest.ini tests/e2e/objects/test_object_metadata.py tests/e2e/tutorial/tutorials/test_tutorial_2_data_lineage_and_metadata.py -s --pdb
```

## On a running stack

Prerequisite: a stack built from this branch, which contains the backend of #11922 (`uv run invoke dev.build`, then
`uv run invoke dev.start --wait`), with the demo data loaded.

1. **Read-only user**: sign in with an account that has only a read-only role. Open the details page of a device.
   Every field that is not read only in the schema shows a lock after its value. Open the lock of "Description":
   "Read only" and "You don't have permission to edit Description." Press "All permissions": Read Yes, Edit in the
   default branch No, Edit in other branches No.
2. **Edit only in branches**: give an account a role whose object permission on devices allows `update` only in
   other branches. On the default branch, the lock of "Description" says "Read only" and the sentence about
   editing in a branch (FR-007). Switch to another branch: no field shows a lock (scenario 4).
3. **Edit only in the default branch**: change that permission to the default branch only. On another branch, the
   lock says "Read only" and the sentence about editing in the default branch.
4. **Administrator**: sign in as an administrator. No field shows a lock (scenario 7).
5. **Read-only fields**: as the read-only user, open an IP address. Its IP prefix relationship, which is read only in
   the schema, shows no lock (FR-003).
6. **Rows that do not render `FieldMetadata` today**: as the read-only user, a relationship with several peers, and
   a relationship of cardinality one that has no peer, show their lock.
7. **Keyboard and touch**: reach a lock with Tab and open it with Enter. In the device toolbar of the browser, tap a
   lock: the popover opens (FR-006, SC-002).
8. **Protected flag gone**:
   - The metadata edit panel has no "is protected" checkbox.
   - The popover of a group in the Profiles and Groups card, and the properties of a peer in a relationship tab, have
     no "Is protected" row.
   - In the network panel of the browser, no request contains `is_protected` (SC-003).
9. **Requests**: open the details page of a device with the network panel open. The page sends the same number of
   GraphQL requests as before the change, and one of them contains `node_metadata { permissions` (SC-004).
