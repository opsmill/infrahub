# Feature Specification: Field lock from permissions

**Feature Branch**: `bab-field-lock-permissions-ifc-3791`

**Created**: 2026-12-18

**Status**: Draft

**Input**: User description: "Replace the lock icon of the Details card, which today shows when a field is
protected, with the lock of the prototype `read-only-access` on the branch `bab-proto-lineage-filters`, in its
version 'Reason, then all permissions', based on the permission of each field that #11922 returns. Remove the
protected flag everywhere in the frontend."

This specification says "node" for what users create in Infrahub, and "field" for an attribute or a relationship of
a node. The text that users view says "object".

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Find why a field cannot be edited (Priority: P1)

A network engineer views the details page of a device before changing it. Some fields of the device are not theirs
to edit: their role does not allow it, the field belongs to another team (in Infrahub Enterprise), or they can edit
it only in a branch. They view a lock next to each of these fields on the Details card, open it, and read why they
cannot edit the field. When they need more, they expand all their permissions on the field: whether they can read it,
edit it in the default branch, and edit it in other branches.

Today the Details card shows a lock only when a field is protected, a flag that Infrahub replaces with owners.
Nothing on the page says which fields the engineer cannot edit, or why. They find out only when the Edit form
disables a field, or when Infrahub refuses to save it.

**Why this priority**: It is the only story of this feature.

**Independent Test**: As a user whose role allows editing devices only in branches, open the details page of a device
in the default branch, open the lock of one field, then expand all permissions, and compare the text with the
permission of the role.

**Acceptance Scenarios**:

1. **Given** a user on the default branch whose role allows editing devices only in branches, **When** they view the
   Details card of a device, **Then** every field that is not read only in the schema shows a lock after its value,
   before its info button.
2. **Given** that Details card, **When** the user opens the lock of "Description", **Then** a popover shows the title
   "Read only" and the sentence "You can edit Description in any branch except the default branch.
   Switch to a branch from the branch selector to edit it."
3. **Given** that popover is open, **When** the user presses "All permissions", **Then** the popover shows three rows:
   "Read" with Yes, "Edit in the default branch" with No, and "Edit in other branches" with Yes.
4. **Given** the same user switches to another branch, **When** they view the Details card of the device, **Then** no
   field shows a lock.
5. **Given** a user whose role denies editing devices, **When** they open the lock of "Description", **Then** the
   popover shows the title "Read only" and the sentence "You don't have permission to edit Description."
6. **Given** a user who can edit devices only in the default branch, **When** they view the device in another branch
   and open the lock of "Description", **Then** the popover shows the title "Read only" and the
   sentence "You can edit Description only in the default branch. Switch to it from the branch selector to edit it."
7. **Given** a user who can edit every field of the device on the current branch, **When** they view its Details
   card, **Then** no field shows a lock.
8. **Given** a field that the user cannot edit, **When** they reach its lock with the keyboard or tap it on a touch
   screen, **Then** the popover opens as it does with a mouse.

---

### Edge Cases

- **Whole node not editable**: When the user cannot edit the node at all, every field that is not read only in the
  schema shows its lock, so that users find the reason on any field.
- **Field read only in the schema**: A field that no user can edit, such as a computed attribute or the IP prefix of
  an IP address, shows no lock, whatever the permission of the user.
- **Field without a permission**: When Infrahub returns no permission for a field, the field shows no lock.
- **Relationship with several peers**: The row shows one lock for the relationship, as it shows one info button.
- **Merged branch, or branch that needs a rebase**: Infrahub refuses every edit on these branches, for every role
  including administrators, so every editable field shows its lock. The reason is the branch, not a permission (FR-009).
- **Page fails to load**: The page shows its existing error. The lock has no error state of its own, because its
  permissions load with the page.

## Requirements *(mandatory)*

### Functional Requirements

#### Which fields show the lock

- **FR-001**: On the Details card of the details page of a node, every attribute row and every relationship row
  (with one peer or several peers) MUST show a lock when the permission of the user on that field does not allow
  editing it on the current branch: the permission denies editing, allows it only in other branches while the user
  is on the default branch, or allows it only in the default branch while the user is on another branch.
- **FR-002**: A row MUST NOT show the lock when the permission allows editing the field on the current branch.
- **FR-003**: A field that is read only in the schema MUST NOT show the lock, whatever the permission of the user.
- **FR-004**: A field for which Infrahub returns no permission MUST NOT show the lock.
- **FR-005**: The lock MUST sit after the value of the field and before its info button.

#### Lock popover

- **FR-006**: The lock MUST be a button that opens a popover with a mouse, the keyboard or a touch screen. Its
  accessible name MUST be "Why can't I edit {field}?", where {field} is the label of the field.
- **FR-007**: The popover MUST show the title "Read only", which states what the user can do with the field on the
  current branch, then a sentence that explains the reason:
  - Editing denied: "You don't have permission to edit {field}."
  - Editing allowed only in other branches, on the default branch: "You can edit {field} in any branch except the
    default branch. Switch to a branch from the branch selector to edit it."
  - Editing allowed only in the default branch, on another branch: "You can edit {field} only in the default branch.
    Switch to it from the branch selector to edit it."
- **FR-008**: Under the sentence, the popover MUST show an "All permissions" button, closed when the popover opens.
  Pressing it MUST show or hide three rows, each with Yes or No:
  - "Read": always Yes.
  - "Edit in the default branch": Yes when the permission allows editing everywhere or only in the default branch.
  - "Edit in other branches": Yes when the permission allows editing everywhere or only in other branches.

  The rows MUST be the same on every branch, with no mark for the branch the user is on: the sentence above them
  already says where the user can edit.
- **FR-009**: On a merged branch, the sentence MUST be "This branch is merged, so you can no longer edit {field} in
  it." On a branch that needs a rebase, it MUST be "This branch needs a rebase. Rebase it to edit {field}." In both
  cases the popover MUST NOT show the "All permissions" button, because Infrahub refuses the edit for every role.

#### Loading

- **FR-009**: The permissions of the fields MUST load in the same request as the details page, so that every lock
  shows when the rows show, with no request of its own.

#### Removal of the protected flag

- **FR-010**: The frontend MUST NOT ask Infrahub for the protected flag of an attribute or a relationship, and MUST
  NOT send it.
- **FR-011**: The "Is protected" row MUST NOT show anywhere: in the popover of a relationship of the Profiles and
  Groups card, and in the properties of a peer in the relationship table.
- **FR-012**: The metadata edit panel MUST NOT show the "is protected" checkbox.
- **FR-013**: The Edit form and the other forms MUST NOT disable a field because it is protected and has another
  owner than the user. They MUST keep disabling a field when its permission denies editing it on the current branch,
  or when it is read only in the schema.

### Key Entities

- **Field**: An attribute or a relationship of a node, shown as one row of the Details card.
- **Field permission**: What the current user may do with one field of one node, as Infrahub returns it: edit it
  everywhere, only in the default branch, only in other branches, or not at all. In Infrahub Community, it is the
  permission of the user's roles on the kind. In Infrahub Enterprise, it also depends on the owners of the node.
- **Current branch**: The branch the user selected. It decides whether a field permission allows editing now.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: For each of these five cases, the Details card shows a lock on exactly the fields the user cannot edit
  on the current branch, and on no other field:
  - the role cannot edit the kind
  - the role can edit only the nodes the user owns
  - the role can edit only the nodes without owners
  - the role can edit only in branches
  - the role can edit everything
- **SC-002**: Users learn why they cannot edit a field in 1 action, opening its lock, with a mouse, the keyboard or a
  touch screen.
- **SC-003**: No request that the frontend sends to Infrahub asks for or sends the protected flag.
- **SC-004**: Opening a details page sends the same number of requests to Infrahub as before this feature.

## Assumptions

### Dependencies

- Infrahub returns, with the metadata of a node, the permission of the current user on each attribute and
  relationship of the node, relative to the branch ([#11922](https://github.com/opsmill/infrahub/pull/11922),
  IFC-3629). The frontend branch of this feature sits on that pull request, so it can merge only after it.
- In Infrahub Community, each field permission is the permission of the kind, so locks there come only from roles and
  branches.
- Infrahub still checks every change when it is saved. The lock only shows the permission that Infrahub returns.

### Scope decisions

- The lock uses the version "Reason, then all permissions" of the prototype. The other versions of the prototype
  were design iterations and are not used.
- A field that is read only in the schema gets no lock, because the lock explains the permissions of the user, and a
  read-only field is the same for every user.
- The permissions load with the details page, as the owners and sources of the fields do. A request for each row
  would delay the locks.
- The protected flag is removed everywhere in the frontend in this feature, because Infrahub replaces it with owners.
- This pull request adds no changelog entry. One entry covers the whole Advanced RBAC feature when all its pull
  requests are in the feature branch.

### Out of scope

- The Edit and Delete buttons of the page, and the Edit button of the metadata popover.
- Relationship tabs, the IPAM details page and the Profiles and Groups card, apart from removing the protected flag
  from them. The forms change only as FR-013 requires, and read the same decisions as the lock.
- A lock or a message for fields that are read only in the schema.
- Removing the deprecated owner and source fields of attributes.
