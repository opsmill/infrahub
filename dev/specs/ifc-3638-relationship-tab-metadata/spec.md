# Feature Specification: Owners and sources of a relationship on its tab

**Feature Branch**: `bab-relationship-tab-metadata-ifc-3638`

**Created**: 2026-12-18

**Status**: Draft

**Input**: User description: "Following the relationship metadata popover (#12108), show the owners and the sources of
a relationship on its relationship tab, as the prototype `relationship-tab-metadata` on the branch
`bab-proto-lineage-filters` shows it, in its version 'Count turns into info'. Show the metadata of the relationship
only, not the metadata of each link."

This specification says "node" for what users create in Infrahub. The text that users view in the popover says
"object". A "link" is the edge between the node and one of its peers.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Find who owns a relationship from its tab (Priority: P1)

A network engineer works in a relationship tab of a device, such as its interfaces, before adding or removing peers.
They need to know whom to ask, or whether they may change the relationship at all, and where to make the change: in a
profile or an object template that sets the owners, instead of on the device. They hover the tab of the relationship,
open the info button that takes the place of the count, and view the owners of the relationship, where these owners
come from, and its sources.

Today no relationship tab shows owners or sources. A relationship that users view only as a tab, such as the
interfaces of a device, has no info button anywhere on the page.

**Why this priority**: It is the only story of this feature. The details card already answers the same question for
the relationships that it shows.

**Independent Test**: Open the "Interfaces" tab of a device whose "Interfaces" relationship takes the "Network team"
owners from the profile "Edge devices" and has one source, open the info button of the tab, and compare the rows with
what is set.

**Acceptance Scenarios**:

1. **Given** a device whose "Interfaces" relationship takes the "Network team" owners from the profile "Edge devices"
   and has one source, **When** the engineer hovers the "Interfaces" tab, **Then** the count of the tab fades out and
   an info button takes its place, and the tab keeps its width.
2. **Given** the engineer hovers the "Interfaces" tab, **When** they open its info button, **Then** a popover opens
   under the tab, aligned with its left edge. It shows the label "Interfaces", then, in this order, the owner row with
   "Network team" and the source row with the source.
3. **Given** that popover is open, **When** the engineer selects the owner row, **Then** a card opens inside the
   popover, under the row. It says "Inherited from" with the badge of the profile "Edge devices", then lists the owner
   with the icon of its kind and a link to its page.
4. **Given** the details page of an IP prefix, **When** the engineer hovers one of its relationship tabs, **Then** the
   blue count of the tab fades out and the same info button takes its place. Its popover shows the same rows as on the
   details page of any other node.
5. **Given** the engineer moves to a relationship tab with the keyboard, **When** the focus reaches the info button of
   the tab, **Then** the count fades out and the info button shows, as when the tab is hovered.
6. **Given** the popover of an inactive tab is open, **When** the pointer leaves the tab, **Then** the tab keeps its
   hover look and the info button until the popover closes.

---

### Edge Cases

- **Count still loading**: The tab shows its loading indicator in place of the count, and still shows the info
  button on hover, because the owners and the sources load on their own.
- **Popover opened before the owners load**: The popover shows the label and a loading indicator, then the rows.
- **Owners fail to load**: The popover shows the label and the error message.
- **Relationship without peers**: The tab shows the count 0 and keeps its info button. The popover shows the owners
  and the sources of the relationship, which exist without peers.
- **Owners not returned**: When Infrahub returns no owner information for the relationship, the popover shows only
  the label, as the popover of the details card does.
- **Peers added or removed**: The count of the tab loads again, and so do the owners and the sources once they
  were loaded.
- **Another branch or a past date**: The popover shows the owners and the sources for the branch and the date that
  the user selected, as the count does.
- **Where the owners come from, deleted owners and sources, many owners or sources**: The popover shows them as the
  popover of a relationship row with several peers on the details card does.
- **Touch screens**: A screen without hover shows the count of each tab and no info button, because the button
  would hide the count. Users on these screens view the owners of the relationships in the details card, whose
  info buttons stay shown there.

## Requirements *(mandatory)*

### Functional Requirements

#### Which tabs have the info button

- **FR-001**: Every relationship tab of the details page of a node, and every relationship tab of the IPAM details
  page of an IP prefix or an IP address, MUST have an info button.
- **FR-002**: The "Objects" tab of a repository and the "Tasks" tab MUST NOT have an info button.

#### How the tab shows the info button

- **FR-003**: When a relationship tab is hovered, holds the keyboard focus, or has its popover open, its count MUST
  fade out and the info button MUST show at its place. At rest, the tab MUST show its count as it does today.
- **FR-004**: The tab MUST keep the same width in every state, so that the tabs next to it never move.
- **FR-005**: The relationship tabs of the details page and of the IPAM details page MUST each keep their current look:
  the IPAM tabs keep the icon of the peer kind before the label and their blue count. Both MUST use the same info
  button and the same popover.
- **FR-006**: A tab MUST show the info button on hover whether its count has loaded or not.
- **FR-007**: On a screen without hover, the tab MUST show its count and MUST NOT show the info button.

#### Popover

- **FR-008**: The popover MUST open under the whole tab, aligned with its left edge.
- **FR-009**: The popover MUST show the label of the relationship, then the owner row, then the source row, with the
  same values, cards and wording as the popover of a relationship row with several peers on the details card. It
  MUST NOT show an Edit button or the icon of the peer kind.
- **FR-010**: The info button MUST have an accessible name that names the relationship. The link of the tab MUST
  keep its accessible name, the label and the count, in every state of the tab.

#### Loading

- **FR-011**: The owners and the sources of a relationship MUST start loading when its tab is hovered or holds the
  keyboard focus, and MUST NOT load before.
- **FR-012**: While they load, the popover MUST show the label and a loading indicator. When they fail to load, it
  MUST show the label and the error message.

### Key Entities

- **Relationship**: A field of a node that links it to peers. It has owners and sources, with or without peers.
- **Relationship tab**: A tab of the details page of a node that lists the peers of one relationship and shows their
  count.
- **Owner**: An account or an account group that is responsible for a relationship. A relationship can have several.
  It can set its own owners, set "no owner", or take them from a profile, an object template or its node.
- **Source**: Where the relationship comes from. A relationship can have several.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: From any relationship tab of the details page of a node or of the IPAM details page, users view the
  owners of that relationship, and where they come from, in at most 2 clicks: open the info button, then select the
  owner row.
- **SC-002**: When users move the pointer to the info button and open it, as they do to open any popover, the
  popover shows its rows without a loading state on a local network.
- **SC-003**: No relationship tab changes width when it is hovered, focused or has its popover open, and every tab
  shows the same count at rest as it does today.
- **SC-004**: For the same relationship, the popover of the tab and the popover of the details card row show the same
  rows, in the same order, with the same wording.

## Assumptions

### Dependencies

- Infrahub returns the owners, their origin and the sources of a relationship asked without its peers, also for a
  relationship without peers. No change to the API is needed.
- This work is stacked on the relationship metadata popover (#12108), and reuses the content of its popover.

### Scope decisions

- The tab uses the version "Count turns into info" of the prototype. The version "Unfold next to the label" was
  rejected.
- The owners and the sources load in a request of their own, when the tab is hovered or focused. Rejected on
  2026-12-18: one request with the count for each tab (the count is not part of the owners), and the owners in the
  request of the details page (the tab relationships are not in it, and adding them without peers changes the shared
  types of the object data).
- The "Objects" tab of a repository has no info button, because its count is the members of the group of the
  repository, not a relationship of the repository: its owners would not be the owners of the repository.
- This pull request adds no changelog entry. One entry covers the whole feature when all its pull requests are in the
  feature branch.

### Out of scope

- The metadata of each link (created, updated, the source of the link), and the item "View metadata" in the menu of
  each row of the relationship table.
- Giving the IPAM relationship tabs the look of the relationship tabs of the details page.
- The new edit panel for owners and sources, and changing owners or sources from the popover.
- An info button on the relationship tabs of a screen without hover.
