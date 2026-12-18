# Feature Specification: Owners and sources in the node metadata popover

**Feature Branch**: `bab-node-metadata-popover-ifc-3638`

**Created**: 2026-12-17

**Status**: Draft

**Input**: User description: "Implement the object level metadata popover: show the owners and the sources of a node
in the info button of the header of its details page, as the prototype on the branch `bab-proto-lineage-filters`
shows it."

This specification says "node" for what users create in Infrahub. The text that users view in the popover says
"object".

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Find who owns a node (Priority: P1)

A network engineer finds a device with a wrong configuration and needs to contact the team that is responsible for
it. They open the info button in the header of the details page of the device, and view its owners and where these
owners come from.

Today the popover of a node shows only when the node was created and updated, and by whom. No page shows the owners of
a node.

**Why this priority**: Finding who is responsible for a node is the question users ask most. The story is useful
without the two others.

**Independent Test**: Open the details page of a node that takes its owners from a profile, open the info button in
the header, and compare the owners and their origin with the ones that are set.

**Acceptance Scenarios**:

1. **Given** a device with 3 owners, **When** the engineer opens the info button in the header, **Then** the popover
   shows, in this order: when and by whom the device was created, when and by whom it was updated, and "3 owners".
2. **Given** that popover is open, **When** the engineer selects "3 owners", **Then** a card opens inside the popover,
   under the row. It says "Set on this object", then lists the 3 owners in the order Infrahub returns them, each with
   the icon of its kind and a link to its page.
3. **Given** a device with one owner, **When** the engineer opens the popover, **Then** the row shows the icon and the
   name of the owner, and selecting it opens the same card.
4. **Given** a device that takes its owners from a profile, **When** the engineer opens the card, **Then** the card
   says "Inherited from" with the badge of the profile.
5. **Given** a device that takes its owners from an object template, **When** the engineer opens the card, **Then**
   the card says "Inherited from" with the badge of the template.
6. **Given** an interface that takes the owners of its parent device, **When** the engineer opens the card, **Then**
   the card says "Inherited from parent" with a link to the device.
7. **Given** the details page of a branch, **When** the engineer opens the info button in the header, **Then** the
   popover shows only the created and the updated rows, because a branch has no owners and no sources.

---

### User Story 2 - Find where the data of a node comes from (Priority: P2)

A network engineer wants to know which system or person feeds a device before changing it, so that the change is not
overwritten by the next import. They open the same info button and view the sources of the device.

**Why this priority**: It answers the second question about a node, with the same popover and the same card as the
owners.

**Independent Test**: Open the details page of a node with 2 sources, open the info button in the header, and
compare the sources with the ones that are set.

**Acceptance Scenarios**:

1. **Given** a device with no source, **When** the engineer opens the popover, **Then** the source row shows "-".
2. **Given** a device with one source, a repository, **When** the engineer opens the popover, **Then** the source row
   shows the icon and the name of the repository, with a link to its page, and opens no card.
3. **Given** a device with 2 sources, **When** the engineer opens the popover, **Then** the row shows "2 sources", and
   selecting it opens a card that lists both, in the order Infrahub returns them, each with the icon of its kind and
   a link.
4. **Given** a device whose sources include a profile or an object template, **When** the engineer opens the card,
   **Then** the profile or the template shows with the badge that it has today.

---

### User Story 3 - Tell a decision from a missing owner (Priority: P3)

A team lead reviews the devices of a site and needs to know which ones still need an owner. A device that a colleague
set to "No owner" needs no action. A device for which nobody set anything does. Owners that were deleted since they
were set also need attention.

**Why this priority**: It prevents wrong follow-up work, but users get most of the value from the first two stories.

**Independent Test**: Compare the popover of a node that is set to no owner with the popover of a node for which no
owner was ever set, and with the popover of a node whose owner was deleted.

**Acceptance Scenarios**:

1. **Given** a device that a user set to no owner, **When** the team lead opens the popover, **Then** the owner row
   shows "No owner", and selecting it opens a card that says "Set on this object" and lists no names.
2. **Given** an interface whose parent device is set to no owner, **When** the team lead opens the card, **Then** the
   card says "Inherited from parent" with a link to the device, and lists no names.
3. **Given** a device for which neither the device, nor a profile, a template or a parent sets an owner, **When** the
   team lead opens the popover, **Then** the owner row shows "-", and there is no card to open.
4. **Given** a device with 3 owners, of which one group was deleted, **When** the team lead opens the popover,
   **Then** the row shows "3 owners", and the card lists the 2 other owners, then "1 deleted owner" as its last line.
5. **Given** a device whose only owner was deleted, **When** the team lead opens the popover, **Then** the row shows
   "Deleted owner" in muted text.
6. **Given** a device that takes its owners from a template that was deleted, **When** the team lead opens the card,
   **Then** the card says "Inherited from a deleted template".

---

### Edge Cases

- **Many owners or sources**: A card shows about 6 names, then its list of names scrolls inside the card. Where the
  owners come from, and the count of the deleted ones, stay in view. The list is never shortened. The popover itself
  scrolls only when it is taller than the screen.
- **Long names**: A name stays on one line. Hovering it shows the full name. A name never makes
  the popover wider.
- **Card open, popover closed**: Each time the popover opens, every card is closed.
- **Deleted sources**: The same rules as deleted owners apply, with "Deleted source" and "N deleted sources".
- **Deleted origin**: When the profile, the template or the parent that gives the owners was deleted, the card says
  "Inherited from a deleted profile", "Inherited from a deleted template" or "Inherited from a deleted parent".
- **Failed request**: When the metadata of a node cannot load, the popover shows the error, and the rest of the page
  keeps working.
- **Another branch or a past date**: The popover shows the owners and the sources for the branch and the date that
  the user selected, as it does for the dates today.
- **Owner whose page the user cannot view**: The popover shows the name. The page of the owner refuses the access, as
  today.
- **Node created or changed by Infrahub itself**: The name of the system account shows without a link, as today.
- **Profile or object template**: The popover in the header of its details page shows its own owners and sources,
  not the ones that it gives to other nodes.

## Requirements *(mandatory)*

### Functional Requirements

#### Where users find the popover

- **FR-001**: Users MUST be able to open the new popover from the info button in the header of every details page
  that has one today: nodes, IP prefixes, artifacts, number pools, IP pools and branches.

#### Dates

- **FR-002**: The popover MUST show the rows "Created" and "Updated", in this order, before the owners and the
  sources. They replace the rows "Created at", "Created by", "Updated at" and "Updated by".
- **FR-003**: Each date row MUST show the time since the change, the account that made it, with a link to its page,
  and the exact date and time under it. A date that is not known MUST show "-".

#### Owners

- **FR-004**: The owner row MUST come after the dates. It MUST show:

  | What applies to the node | Row |
  | --- | --- |
  | Nothing sets an owner | "-" |
  | Set to no owner, on the node or inherited | "No owner" |
  | One owner | The icon of its kind and its name |
  | One owner, deleted | "Deleted owner", in muted text |
  | Several owners | "N owners" |

- **FR-005**: Users MUST be able to open a card from every value of the owner row except "-". The card MUST open
  inside the popover, under the row, and MUST start with where the owners come from:

  | Where the owners come from | Text |
  | --- | --- |
  | The node itself | Set on this object |
  | A profile | Inherited from, with the badge of the profile |
  | An object template | Inherited from, with the badge of the template |
  | The parent of the node | Inherited from parent, with a link to the parent |
  | A profile, a template or a parent that was deleted | Inherited from a deleted profile, template or parent |

- **FR-006**: The card MUST list the owners that exist in the order Infrahub returns them, each with the icon of its
  kind and a link to its page. When some owners were deleted, the card MUST end with "N deleted owners", and the count in the row
  MUST include them.

#### Sources

- **FR-007**: The source row MUST come after the owner row. It MUST show "-" for no source, the source for one
  source, "Deleted source" in muted text for one deleted source, and "N sources" for several.
- **FR-008**: Users MUST be able to open a card from "N sources". It MUST list the sources that exist in the order
  Infrahub returns them, each with the icon of its kind and a link to its page, and MUST end with "N deleted sources" when some were
  deleted. It says nothing about where the sources come from.
- **FR-009**: A profile or an object template MUST show with the badge that it has today, in the row and in the card.

#### Behavior

- **FR-010**: A node that cannot have owners or sources, such as a branch, MUST show neither row.
- **FR-011**: The width of the popover MUST NOT change when a card opens or closes.

### Key Entities

- **Node**: What the details page shows. It has dates, owners and sources.
- **Owner**: An account or an account group that is responsible for a node. A node can have several. It can set its
  own owners, set "no owner", or take them from a profile, an object template or its parent.
- **Origin of the owners**: Where the owners that apply to a node come from: the node itself, a profile, an object
  template or the parent.
- **Source**: Where the data of a node comes from, such as an account, a repository, a resource pool, a profile or an
  object template. A node can have several.
- **Deleted owner or source**: An owner or a source that was deleted after it was set. Infrahub keeps only its ID, so
  users view no name for it.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: From the details page of a node, users find every owner of the node in at most 2 clicks.
- **SC-002**: For each of these cases, the popover shows the same owners, the same origin and the same sources as
  Infrahub stores: several owners, one owner, no owner, nothing set, a deleted owner, owners from the node, a profile,
  an object template and a parent, no source, one source, several sources and a deleted source.
- **SC-003**: Users can tell "No owner" from a missing owner without opening another page.
- **SC-004**: Every details page that has the info button in its header shows the new popover, and every one of them
  except the details page of a branch shows the owners and the sources.
- **SC-005**: Users notice no difference in the time that the popover takes to show its content.

## Assumptions

### Dependencies

- Infrahub returns the owners, their origin and the sources of a node. The change that adds them is not merged, so
  this work is stacked on the frontend branch of that feature, after the refactor of the metadata of fields.
- Infrahub returns a deleted owner, source or origin with its ID only, without a name or a kind.

### Scope decisions

- The browser tests that read the old date rows are updated in the same pull request.
- This pull request adds no changelog entry. One entry covers the whole feature when all its pull requests are in the
  feature branch.
- The layout follows the chosen version of the prototype: rows with the label on the left and the value on the right,
  and the card that opens under its row.

### Out of scope

- The popovers of attributes and relationships, which come in the next pull request.
- The owners and the sources that a profile or an object template gives to other nodes.
- Changing owners or sources from the popover.
- The Profiles and Groups card of the details page.
