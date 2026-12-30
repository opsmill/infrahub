# Feature Specification: Owners and sources in the relationship metadata popover

**Feature Branch**: `bab-relationship-metadata-popover-ifc-3638`

**Created**: 2026-12-18

**Status**: Draft

**Input**: User description: "Following the attribute metadata popover (#12106), show the owners and the sources of
each relationship in its metadata popover on the details page of an object, as the prototype `metadata-popover` on
the branch `bab-proto-lineage-filters` shows it. Show them at the level of the relationship only: no update row,
because a relationship has no update time, and no metadata for each peer, because that metadata is not the metadata
of the relationship."

This specification says "node" for what users create in Infrahub. The text that users view in the popover says
"object". A "link" is the edge between the node and one of its peers.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Find who owns a relationship and where its owners come from (Priority: P1)

A network engineer views the details page of a device before changing one of its relationships, such as its site or
its tags. They need to know whom to ask, or whether they may change the relationship at all, and where to make the
change: in a profile or an object template that sets the owners, instead of on the device. They open the info button
of the relationship row, and view its owners, where these owners come from, and its sources.

Today the popover of a relationship with one peer shows the metadata of the link to that peer: one source, the time of
its last update, an owner that is always empty, and "is protected". A relationship with several peers has one popover
for each peer, and none for the relationship. No popover shows the owners of the relationship.

**Why this priority**: It is the only story of this feature. The node popover and the attribute popover already answer
the same questions for the node and for its attributes.

**Independent Test**: Open the details page of a device whose "Site" relationship takes the "Network team" owners from
the profile "Edge devices" and has one source, open the info button of the "Site" row, and compare the rows with what
is set.

**Acceptance Scenarios**:

1. **Given** a device whose "Site" relationship takes the "Network team" owners from the profile "Edge devices" and
   has one source, **When** the engineer opens the info button of the "Site" row, **Then** the popover shows the
   label "Site", then, in this order, the owner row with "Network team" and the source row with the source. It shows
   no "Updated" row.
2. **Given** that popover is open, **When** the engineer selects the owner row, **Then** a card opens inside the
   popover, under the row. It says "Inherited from" with the badge of the profile "Edge devices", then lists the
   owner with the icon of its kind and a link to its page.
3. **Given** a device whose "Tags" relationship has 3 peers, **When** the engineer views the "Tags" row, **Then** the
   row has one info button, and no info button or lock icon beside each tag.
4. **Given** a device whose "Tags" relationship has no peer and takes its owners from the device, **When** the
   engineer opens the info button of the "Tags" row, **Then** the popover shows the owner row, and its card says
   "Inherited from the object", without a link.
5. **Given** a relationship for which nothing sets an owner and that has no source, **When** the engineer opens its
   popover, **Then** the owner row and the source row each show "-".
6. **Given** a relationship with one peer that users can edit, **When** the engineer opens its popover, **Then** the
   popover shows the Edit button beside the label, and the Edit button opens today's edit panel.

---

### Edge Cases

- **Where the owners come from**: The card of the owner row starts with one of the lines that the attribute popover
  uses:
  - "Set directly", for owners or "no owner" set on the relationship itself.
  - "Inherited from the object", for owners the relationship takes from its node, including the owners that the node
    takes from its parent.
  - "Inherited from" with the badge of a profile or an object template.
  - "Inherited from a deleted profile" or "template", when that profile or template was deleted.
- **Relationship without peers**: The row shows "-" and the info button. The popover shows the owners and the sources
  of the relationship, which exist without peers.
- **Deleted owners and sources**: They are counted and shown as in the attribute popover.
- **Many owners or sources**: The card scrolls inside itself, as in the attribute popover.
- **Profile that adds peers**: A profile that adds peers to a relationship is the source of each of these links today,
  and not a source of the relationship. Until Infrahub adds it to the sources of the relationship, the popover does
  not show it, and no other place on the details card shows that a peer comes from a profile.
- **Row filled from a resource pool on an object template**: The row shows the label of an attribute or of a
  relationship, and the pool that fills it. Its popover shows the owners and the sources of the relationship to the
  pool that the row displays, like any other relationship row.
- **Another branch or a past date**: The popover shows the owners and the sources for the branch and the date that
  the user selected, as the rest of the details page does.
- **Details page of a profile or an object template**: The popover of one of its relationships shows the owners and
  the sources of that relationship of the profile or the template, not the ones that it gives to other nodes.
- **Owners not returned**: When Infrahub returns no owner information for a relationship, the popover shows only the
  label, as the attribute popover does.

## Requirements *(mandatory)*

### Functional Requirements

#### Where users find the popover

- **FR-001**: Every relationship row of the details card MUST have one info button, whether the relationship has
  peers or not.
- **FR-002**: A relationship row with several peers MUST NOT show an info button or a lock icon beside each peer.
- **FR-003**: The popover MUST always start with the label of the relationship. It MUST show the Edit button beside
  the label only for a relationship that can hold only one peer, also when it has no peer, and that users can edit,
  as today.

#### Rows

- **FR-004**: The popover MUST show the owner row, then the source row, with the same values, cards and wording as
  the attribute popover.
- **FR-005**: The popover MUST NOT show the rows of the link any more: its "Source", "Owner", "Updated at", "Update
  time" and "Is protected". It MUST NOT show an "Updated" row.
- **FR-006**: Owners and sources MUST be listed in the order that Infrahub returns them.

#### Row filled from a resource pool

- **FR-007**: On an object template, the popover of a row that a resource pool fills MUST show the owners and the
  sources of the relationship to the pool that the row displays.

#### Behavior

- **FR-008**: Opening the popover MUST NOT wait for data: the owners and the sources of each relationship load with
  the details page.
- **FR-009**: For a relationship with one peer, the lock icon and the edit panel that the Edit button opens MUST behave
  as they do today.
- **FR-010**: The relationship tabs MUST stay as they are. The Profiles and Groups card MUST keep its rows, and the
  table of these rows MUST fill the width of the popover.

### Key Entities

- **Relationship**: A field of a node that links it to peers. It has owners and sources, with or without peers.
  In this spec, "a relationship with one peer" is a relationship that can hold only one peer, also when it has no
  peer, and "a relationship with several peers" is one that can hold several.
- **Link**: The edge between the node and one of its peers. It has its own source and update time, which this feature
  no longer shows on the details card.
- **Owner**: An account or an account group that is responsible for a relationship. A relationship can have several.
  It can set its own owners, set "no owner", or take them from a profile, an object template or its node.
- **Origin of the owners**: Where the owners that apply to a relationship come from: the relationship itself, a
  profile, an object template or its node.
- **Source**: Where the relationship comes from. A relationship can have several.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: From the details page of a node, users find the owners of any relationship in the details card, and
  where these owners come from, in at most 2 clicks: open the info button, then select the owner row. This holds for
  relationships with or without peers.
- **SC-002**: The popover of a relationship shows its content as soon as it opens, without a loading state.
- **SC-003**: No relationship row of the details card shows an info button for each peer.
- **SC-004**: The relationship popover shows the same rows, in the same order and with the same wording, as the
  attribute popover for each of these cases: owners set directly, owners from a profile, owners from an object
  template, owners from the node, nothing set, and a deleted owner or source.

## Assumptions

### Dependencies

- Infrahub returns the owners, their origin and the sources of each relationship, also for a relationship without
  peers. This work is stacked on the attribute metadata popover (#12106).
- The backend team is adding the profile that adds peers to a relationship to the sources of that relationship, as it
  does for attributes. The popover shows the sources that Infrahub returns, so it needs no change when that lands.
- Infrahub still returns the source and "is protected" of each link, which the lock icon and the edit panel of a
  relationship with one peer use.

### Scope decisions

- The owners and the sources of every relationship in the details card load with the details page. A separate
  request each time a popover opens was rejected, unless details pages are measured as slow.
- The metadata of each link is no longer shown on the details card, because it is not the metadata of the
  relationship.
- The relationship keeps its owners and sources as one value for the whole relationship, so that the next pull
  request, the edit panel for several owners and sources, can read them.
- Any browser test that reads the old rows of a relationship popover is updated in the same pull request.
- This pull request adds no changelog entry. One entry covers the whole feature when all its pull requests are in the
  feature branch.

### Out of scope

- The relationship tabs, and the button that the prototype `relationship-tab-metadata` adds to each tab.
- Changing the rows of the Profiles and Groups card of the details page.
- The new edit panel for owners and sources, and changing owners or sources from the popover.
- Showing the metadata of each link anywhere else.
- Removing the lock icon and the Edit button of a relationship with one peer.
