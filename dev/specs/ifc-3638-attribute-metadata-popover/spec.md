# Feature Specification: Owners and sources in the attribute metadata popover

**Feature Branch**: `bab-attribute-metadata-popover-ifc-3638`

**Created**: 2026-12-18

**Status**: Draft

**Input**: User description: "Following the node metadata popover (#12096), show the owners and the sources of each
attribute in its metadata popover on the details page of an object, as the prototype `metadata-popover` on the branch
`bab-proto-lineage-filters` shows it."

This specification says "node" for what users create in Infrahub. The text that users view in the popover says
"object".

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Find who owns an attribute and where its value comes from (Priority: P1)

A network engineer views the details page of a device before changing one of its attributes. They need to know whom
to ask, or whether they may change the attribute at all, and where to make the change: in a repository, a number
pool, a profile or an object template that sets the value, instead of overriding the value on the device. They open
the info button beside the attribute, and view when it was last updated and by whom, its owners, where these owners
come from, and its sources.

Today the popover of an attribute shows at most one owner and one source. It does not show several owners, owners that
the attribute inherits, or an attribute that is set to no owner.

**Why this priority**: It is the only story of this feature. The node popover already answers the same questions for
the whole node.

**Independent Test**: Open the details page of a device whose `description` attribute takes 2 owners from a profile
and its value from a repository, open the info button beside `description`, and compare the rows with what is set.

**Acceptance Scenarios**:

1. **Given** a device whose `description` attribute takes 2 owners from a profile and its value from a repository,
   **When** the engineer opens the info button beside `description`, **Then** the popover shows the label of the
   attribute, then, in this order: "Updated" with the time since the change, the account that made it and the exact
   date, "2 owners", and the repository as its source.
2. **Given** that popover is open, **When** the engineer selects "2 owners", **Then** a card opens inside the popover,
   under the row. It says "Inherited from" with the badge of the profile, then lists both owners, each with the icon
   of its kind and a link to its page.
3. **Given** an attribute that is set to no owner on the device itself, **When** the engineer opens its popover and
   selects the owner row, **Then** the row shows "No owner" and the card says "Set directly".
4. **Given** an attribute that takes its owners from the device, **When** the engineer opens the card of the owner
   row, **Then** the card says "Inherited from the object", without a link.
5. **Given** an attribute for which nothing sets an owner and that has no source, **When** the engineer opens its
   popover, **Then** the owner row and the source row each show "-".
6. **Given** an attribute whose value a number pool tracks and that has another source, **When** the engineer opens
   the card of the source row, **Then** the number pool is the first source in the card.
7. **Given** a read-only attribute, such as a computed one, **When** the engineer opens its popover, **Then** the
   popover shows the label of the attribute and no Edit button.

---

### Edge Cases

- **Where the owners come from**: The card of the owner row starts with one of these lines:
  - "Set directly", for owners or "no owner" set on the attribute itself.
  - "Inherited from the object", for owners the attribute takes from its node, including the owners that the node
    takes from its parent.
  - "Inherited from" with the badge of a profile or an object template, as in the node popover.
  - "Inherited from a deleted profile" or "template", when that profile or template was deleted.
- **Deleted owners and sources**: They are counted and shown as in the node popover: "Deleted owner" in muted text for
  a single deleted owner, and "N deleted owners" as the last line of the card.
- **Many owners or sources**: The card scrolls inside itself after about 6 names, as in the node popover.
- **Attribute never updated**: The "Updated" row shows "-".
- **Updated by Infrahub itself**: The name of the system account shows without a link, as in the node popover.
- **Profile or object template among the sources**: It shows with the badge that it has today.
- **Another branch or a past date**: The popover shows the owners and the sources for the branch and the date that
  the user selected, as the rest of the details page does.
- **Card open, popover closed**: Each time the popover opens, every card is closed.
- **Details page of a profile or an object template**: The popover of one of its attributes shows the owners and the
  sources of that attribute of the profile or the template, not the ones that it gives to other nodes.
- **Saving the edit panel**: The Edit button still opens today's edit panel, with one owner, one source and "is
  protected". When an attribute has several owners, or only inherited owners, that panel shows no owner. Saving it
  unchanged keeps the owners: checked in the code, not on a running stack ([research.md](research.md), R10;
  SC-004).

## Requirements *(mandatory)*

### Functional Requirements

#### Where users find the popover

- **FR-001**: Users MUST be able to open the new popover from the info button beside every attribute on the details
  pages that show one today.
- **FR-002**: The popover MUST always start with the label of the attribute. It MUST show the Edit button beside the
  label unless the attribute is read-only. Without the permission to update the object, the Edit button MUST show
  disabled, as it does today.

#### Rows

- **FR-003**: The popover MUST show these rows, in this order:
  1. "Updated", with the time since the change, the account that made it, with a link to its page, and the exact date
     and time under it.
  2. The owner row.
  3. The source row.
- **FR-004**: The popover MUST NOT show the rows "Updated at", "Update time" and "Is protected" any more. The owner row
  and the source row of FR-005 and FR-007 replace today's "Owner" and "Source" rows.

#### Owners

- **FR-005**: The owner row and its card MUST show the same values as in the node popover: "-" when nothing sets an
  owner, "No owner", one owner with the icon of its kind, "Deleted owner", or "N owners".
- **FR-006**: The card of the owner row MUST start with where the owners come from, as listed under Edge Cases. Owners
  set on the attribute MUST read "Set directly", as owners set on a node do, and owners taken from the node MUST read "Inherited from the
  object", without a link.

#### Sources

- **FR-007**: The source row and its card MUST show the same values as in the node popover: "-", one source, "Deleted
  source", or "N sources".
- **FR-008**: A profile or an object template among the sources MUST show with the badge that it has today.

#### Order

- **FR-009**: Owners and sources MUST be listed in the order that Infrahub returns them, as in the node popover. A
  number pool that tracks the value of an attribute is then the first source.

#### Behavior

- **FR-010**: Opening the popover MUST NOT wait for data: the owners, the sources and the account of the last update
  load with the details page.
- **FR-011**: The lock icon beside a protected attribute and the edit panel that the Edit button opens MUST behave as
  they do today.
- **FR-012**: The info buttons of relationships, and of the Profiles and Groups card, MUST keep today's rows. Their
  popover MUST have the width of the attribute popover, 20 rem (R9). The popover of a read-only relationship with one
  peer MUST start with the label of the relationship, as every attribute popover does.

### Key Entities

- **Attribute**: A field of a node that holds a value. It has the time and the account of its last update, owners and
  sources.
- **Owner**: An account or an account group that is responsible for an attribute. An attribute can have several. It
  can set its own owners, set "no owner", or take them from a profile, an object template or its node.
- **Origin of the owners**: Where the owners that apply to an attribute come from: the attribute itself, a profile,
  an object template or its node.
- **Source**: Where the value of an attribute comes from, such as an account, a repository, a number pool, a profile
  or an object template. An attribute can have several.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: From the details page of a node, users find the owners of any attribute, and where these owners come
  from, in at most 2 clicks: open the info button, then select the owner row.
- **SC-002**: The popover of an attribute shows its content as soon as it opens, without a loading state.
- **SC-003**: Each of these cases shows its own labeled line, with the same values as Infrahub stores: nothing set,
  no owner, owners set on the attribute, owners taken from a profile, an object template or the node, and a deleted
  origin.
- **SC-004**: Saving the unchanged edit panel of an attribute does not change its owners. If a check shows that it
  does, the pull request records it as a known issue, and does not fix it.

## Assumptions

### Dependencies

- Infrahub returns the owners, their origin, the sources and the account of the last update of each attribute. The
  change that adds them is not merged, so this work is stacked on the node metadata popover.
- Infrahub still returns the single owner, the single source and "is protected" of an attribute, which the lock icon
  and the edit panel use.
- Infrahub returns a deleted owner, source or origin with its ID only.

### Scope decisions

- The owners and the sources of every attribute load with the details page. A separate request each time a popover
  opens was rejected, unless details pages are measured as slow.
- The browser tests that read the old rows of the attribute popover are updated in the same pull request.
- This pull request adds no changelog entry. One entry covers the whole feature when all its pull requests are in the
  feature branch.
- The layout follows the chosen version of the prototype, and reuses the rows of the node popover.

### Out of scope

- The popovers of relationships, which come in a later pull request.
- The Profiles and Groups card of the details page.
- The new edit panel for owners and sources, and changing owners or sources from the popover.
- Removing the lock icon.
