# Feature Specification: Collapsed-by-default groups in the menu file

**Feature Branch**: `mla/collapsable-menu-default-1azn3` (spec directory `008-menu-collapsed-default`, no ticket yet)

**Created**: 2026-11-27

**Status**: Draft

**Input**: Slack request in `#C09GS16A1GT` ([thread](https://opsmillworkspace.slack.com/archives/C09GS16A1GT/p1795788268102079)): "Could we make the menu items be collapsed by default for the nested items, or make this behavior configurable in the menu file." Follow-up in the same thread: "only the most nested level would make sense to be collapsed as default. The best way could be keep the default as is and have it be configurable in the menu file." Decisions below come from the design discussion that followed.

## Problem

A menu author builds a custom menu with deep nesting, for example an SD-WAN menu with *Features > System features > 15 items*. When a user opens a top-level menu item, the panel shows every nested group expanded. With a large schema the panel is several screens long, and the user scrolls to find the group they want. The menu author cannot choose which groups start collapsed.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Menu author marks a group as collapsed (Priority: P1)

A menu author adds `collapsed: true` to a group in the menu file and loads the file. When a user opens the top-level menu item that holds the group, the group shows only its own label and chevron. Its children stay hidden until the user selects the chevron.

**Why this priority**: This is the request. Without it the feature delivers nothing.

**Independent Test**: Load a menu file with one nested group set to `collapsed: true` and one group without the key. Open the top-level item. The first group shows no children and the second shows its children.

**Acceptance Scenarios**:

1. **Given** a menu file where the nested group *System features* has `collapsed: true`, **When** the user opens its top-level menu item, **Then** the panel shows *System features* with its children hidden.
2. **Given** the same menu, **When** the user selects the chevron on *System features*, **Then** the panel shows its children.
3. **Given** a menu file where a group has no `collapsed` key, **When** the user opens its top-level menu item, **Then** the group shows its children, as it does today.
4. **Given** a group with `collapsed: true` that holds another group with `collapsed: true`, **When** the user expands the outer group, **Then** the inner group stays collapsed.

---

### User Story 2 - The group that holds the current page opens (Priority: P2)

A user is on a page that sits inside a group the menu author marked as collapsed. When the user opens the top-level menu item, the panel expands that group and every group above it, so the user sees where the current page sits in the menu.

**Why this priority**: Without it, collapsed groups hide the current location. The feature is still usable without it, so it comes second.

**Independent Test**: Mark a group as collapsed, go to a page listed inside it, and open the top-level item. The group is expanded and the current page item is visible.

**Acceptance Scenarios**:

1. **Given** the user is on the *NTP* list page and *NTP* sits inside *System features*, which has `collapsed: true`, **When** the user opens the top-level menu item, **Then** the panel expands *System features* and shows *NTP*.
2. **Given** the current page sits inside two nested groups that both have `collapsed: true`, **When** the user opens the top-level menu item, **Then** the panel expands both groups.
3. **Given** the user is on a page that is not inside any collapsed group, **When** the user opens the top-level menu item, **Then** the panel shows every collapsed group as collapsed.

---

### User Story 3 - Menu author learns about the key from the docs (Priority: P3)

A menu author reads the menu file reference and the nested menus guide, and finds the `collapsed` key, what it does and where it has an effect.

**Why this priority**: The feature works without docs, but authors cannot discover the key.

**Independent Test**: Open the menu file reference page. It lists `collapsed` with its type, default and effect.

**Acceptance Scenarios**:

1. **Given** the menu file reference page, **When** the author reads the key table, **Then** it lists `collapsed`, a Boolean that defaults to `false`.
2. **Given** the nested menus guide, **When** the author reads the section on groups, **Then** it states that groups are expanded unless `collapsed: true` is set.

---

### Edge Cases

- **Key on an item with no effect.** The menu file accepts `collapsed` on a leaf item, on a top-level item and on items in the internal section. The menu does not change in those places, and loading does not fail.
- **Reopening the panel.** The user collapses or expands groups, closes the panel and opens it again. The panel starts again from the menu file setting. It does not remember the user's choices.
- **Existing menu files and existing menu items.** Menu files without the key and menu items loaded before the upgrade behave as today: every group is expanded.
- **Built-in menu.** The default Infrahub menu does not set the key, so it does not change.
- **Branches.** The menu is read per branch. A branch can hold a menu with different `collapsed` values, and the user views the values of the branch they are on.
- **Changing the key.** A menu author changes `collapsed` from `true` to `false` and loads the file again. The next time the panel opens, the group is expanded.
- **Removing the key.** A menu author deletes `collapsed: true` from the file and loads it again. A menu load leaves attributes that are absent from the file unchanged, so the group probably stays collapsed. To undo the setting, the author sets `collapsed: false`. A test confirms the actual behavior, and the docs describe the behavior that the test finds.
- **Older Infrahub versions.** A menu file that uses `collapsed` fails to load on a version without the attribute. The docs name the release that adds it.
- **Narrow sidebar.** When the user collapses the whole sidebar to icons, the panel behaves the same way. The narrow sidebar setting and group collapse are independent.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: A menu author MUST be able to set `collapsed`, a Boolean, on any item in a menu file.
- **FR-002**: When `collapsed` is not set, the item MUST behave as if `collapsed` were `false`.
- **FR-003**: When a user opens a top-level object menu item, every nested group with `collapsed: true` MUST show its label and chevron and hide its children.
- **FR-004**: Every nested group without `collapsed: true` MUST show its children when the panel opens, as today.
- **FR-005**: When the current page is an item inside one or more collapsed groups, the panel MUST expand each of those groups when it opens.
- **FR-006**: The user MUST be able to expand and collapse any nested group with its chevron, whatever its `collapsed` value.
- **FR-007**: Each time the panel opens, it MUST start from the menu file setting plus the rule in FR-005. It MUST NOT remember the user's choices from an earlier open.
- **FR-008**: Loading a menu file MUST NOT fail when `collapsed` is set on an item where it has no effect: a leaf item, a top-level item or an internal section item.
- **FR-009**: Menu items that existed before the upgrade MUST behave as `collapsed: false` after the upgrade, with no action from the administrator.
- **FR-010**: The menu that is sent to the user interface MUST include the `collapsed` value of each item.
- **FR-011**: The menu file reference and the nested menus guide MUST document `collapsed`.

### Key Entities

- **Menu item**: An entry in a menu file, with a name, namespace, label, icon, path or kind, order weight, parent and children. This feature adds `collapsed`, a Boolean that defaults to `false`.
- **Nested group**: A menu item that has children and sits below a top-level item. `collapsed` has an effect only on nested groups in the object section.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: With a menu like the SD-WAN menu from the Slack thread, where a group of 15 children is set to `collapsed: true`, the open panel shows those 15 children hidden. A test fixture with the same shape measures this.
- **SC-002**: A user on a page inside a collapsed group sees the current page's item in the open panel without selecting any chevron, in 100% of tested cases.
- **SC-003**: Every existing menu file in the repository's test fixtures loads and renders the same as before the change. These include `models/base_menu.yml` and the car-dealership menus.
- **SC-004**: After an upgrade from the previous release, existing menu items render expanded, with no manual migration step.

## Assumptions

- The key is named `collapsed` and is a Boolean. The user chose this over `expanded: false` and over a `default_state` value with several options.
- The key is set per item. A depth-based rule such as "collapse the deepest level" is not part of this feature.
- The panel does not save the user's expand and collapse choices between opens, which matches today's behavior.
- The schema view's namespace list, which the Slack thread also mentions, is a separate item and is not part of this feature.
- The internal section opens nested items as submenus and has no expand or collapse state, so the key has no effect there.
- Adding the attribute to the core menu node needs a change to the core schema. AGENTS.md lists that as "Ask first", and the request for Bilal's approval in the Slack thread has not been sent yet.
- The upgrade adds the new attribute to existing menu items without a hand-written data migration. This is inferred from how the `section` attribute was added in commit `0a875a4dfe`. It is not tested yet and the plan must verify it.
- Collapse or expand all, tracked in [IFC-191](https://opsmill.atlassian.net/browse/IFC-191), is a separate user action and is not part of this feature.
