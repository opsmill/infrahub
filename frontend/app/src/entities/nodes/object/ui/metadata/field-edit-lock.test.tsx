import { describe, expect, it } from "vitest";
import { userEvent } from "vitest/browser";

import { BranchStatus } from "@/shared/api/graphql/generated/types";

import { CurrentBranchProvider } from "@/entities/branches/ui/current-branch-provider";
import type { FieldPermissions } from "@/entities/nodes/object/domain/model/node";
import type { PermissionDecisionData } from "@/entities/permission/domain/model/permission";

import { render } from "../../../../../../tests/components/render";
import { generateBranch } from "../../../../../../tests/fake/branch";
import { generateNodeAttributeWithMetadata } from "../../../../../../tests/fake/node";
import { generateAttributeSchema } from "../../../../../../tests/fake/schema";
import { FieldEditLock } from "./field-edit-lock";

interface RenderLockParams {
  permissions: FieldPermissions["permissions"];
  isDefaultBranch: boolean;
  isReadOnly?: boolean;
  branchStatus?: BranchStatus;
}

const renderLock = ({
  permissions,
  isDefaultBranch,
  isReadOnly = false,
  branchStatus = BranchStatus.OPEN,
}: RenderLockParams) =>
  render(
    <CurrentBranchProvider
      value={{
        currentBranch: generateBranch({ is_default: isDefaultBranch, status: branchStatus }),
        setCurrentBranch: () => {},
      }}
    >
      <button type="button">Start</button>
      <FieldEditLock
        fieldSchema={generateAttributeSchema({
          name: "description",
          label: "Description",
          read_only: isReadOnly,
        })}
        fieldData={generateNodeAttributeWithMetadata({ permissions })}
      />
    </CurrentBranchProvider>
  );

const LOCK_NAME = "Why can't I edit Description?";

describe("FieldEditLock", () => {
  it.each<[PermissionDecisionData, boolean]>([
    ["ALLOW", true],
    ["ALLOW", false],
    ["ALLOW_DEFAULT", true],
    ["ALLOW_OTHER", false],
  ])(
    "shows no lock when %s lets the user edit on the current branch (default branch: %s)",
    async (decision, isDefaultBranch) => {
      // WHEN
      const component = await renderLock({ permissions: { edit: decision }, isDefaultBranch });

      // THEN
      await expect.element(component.getByRole("button", { name: "Start" })).toBeVisible();
      await expect
        .element(component.getByRole("button", { name: LOCK_NAME }))
        .not.toBeInTheDocument();
    }
  );

  it("shows no lock on a field that is read only in the schema", async () => {
    // WHEN
    const component = await renderLock({
      permissions: { edit: "DENY" },
      isDefaultBranch: true,
      isReadOnly: true,
    });

    // THEN
    await expect.element(component.getByRole("button", { name: "Start" })).toBeVisible();
    await expect
      .element(component.getByRole("button", { name: LOCK_NAME }))
      .not.toBeInTheDocument();
  });

  it("shows no lock on a field without permissions", async () => {
    // WHEN
    const component = await renderLock({ permissions: null, isDefaultBranch: true });

    // THEN
    await expect.element(component.getByRole("button", { name: "Start" })).toBeVisible();
    await expect
      .element(component.getByRole("button", { name: LOCK_NAME }))
      .not.toBeInTheDocument();
  });

  it("says the field is read only when the decision denies editing", async () => {
    // GIVEN
    const component = await renderLock({ permissions: { edit: "DENY" }, isDefaultBranch: true });

    // WHEN
    await component.getByRole("button", { name: LOCK_NAME }).click();

    // THEN
    await expect.element(component.getByText("Read only", { exact: true })).toBeVisible();
    await expect
      .element(component.getByText("You don't have permission to edit Description."))
      .toBeVisible();
  });

  it("says the field is read only and can be edited in a branch when the user is on the default branch", async () => {
    // GIVEN
    const component = await renderLock({
      permissions: { edit: "ALLOW_OTHER" },
      isDefaultBranch: true,
    });

    // WHEN
    await component.getByRole("button", { name: LOCK_NAME }).click();

    // THEN
    await expect.element(component.getByText("Read only", { exact: true })).toBeVisible();
    await expect
      .element(
        component.getByText(
          "You can edit Description in any branch except the default branch. Switch to a branch from the branch selector to edit it."
        )
      )
      .toBeVisible();
  });

  it("says the field is read only and can be edited in the default branch when the user is on another branch", async () => {
    // GIVEN
    const component = await renderLock({
      permissions: { edit: "ALLOW_DEFAULT" },
      isDefaultBranch: false,
    });

    // WHEN
    await component.getByRole("button", { name: LOCK_NAME }).click();

    // THEN
    await expect.element(component.getByText("Read only", { exact: true })).toBeVisible();
    await expect
      .element(
        component.getByText(
          "You can edit Description only in the default branch. Switch to it from the branch selector to edit it."
        )
      )
      .toBeVisible();
  });

  it("keeps all permissions closed when the lock opens", async () => {
    // GIVEN
    const component = await renderLock({ permissions: { edit: "DENY" }, isDefaultBranch: true });

    // WHEN
    await component.getByRole("button", { name: LOCK_NAME }).click();

    // THEN
    await expect
      .element(component.getByRole("button", { name: "All permissions" }))
      .toHaveAttribute("aria-expanded", "false");
  });

  it("lists where the user can edit when all permissions open", async () => {
    // GIVEN
    const component = await renderLock({
      permissions: { edit: "ALLOW_OTHER" },
      isDefaultBranch: true,
    });
    await component.getByRole("button", { name: LOCK_NAME }).click();

    // WHEN
    await component.getByRole("button", { name: "All permissions" }).click();

    // THEN
    await expect
      .element(component.getByRole("group", { name: "All permissions" }))
      .toMatchTextContent(
        /^Read\s*Yes\s*Edit in the default branch\s*No\s*Edit in other branches\s*Yes$/
      );
  });

  it("lists the same rows when the user is on another branch", async () => {
    // GIVEN
    const component = await renderLock({
      permissions: { edit: "ALLOW_DEFAULT" },
      isDefaultBranch: false,
    });
    await component.getByRole("button", { name: LOCK_NAME }).click();

    // WHEN
    await component.getByRole("button", { name: "All permissions" }).click();

    // THEN
    await expect
      .element(component.getByRole("group", { name: "All permissions" }))
      .toMatchTextContent(
        /^Read\s*Yes\s*Edit in the default branch\s*Yes\s*Edit in other branches\s*No$/
      );
  });

  it("opens the reason from the keyboard", async () => {
    // GIVEN
    const component = await renderLock({ permissions: { edit: "DENY" }, isDefaultBranch: true });
    await component.getByRole("button", { name: "Start" }).click();

    // WHEN
    await userEvent.keyboard("{Tab}{Enter}");

    // THEN
    await expect.element(component.getByText("Read only", { exact: true })).toBeVisible();
  });

  it.each([
    [BranchStatus.MERGED, "This branch is merged, so you can no longer edit Description in it."],
    [BranchStatus.NEED_REBASE, "This branch needs a rebase. Rebase it to edit Description."],
  ])(
    "gives the branch as the reason when the branch is %s, without the permission rows",
    async (branchStatus, reason) => {
      // GIVEN
      const component = await renderLock({
        permissions: { edit: "DENY" },
        isDefaultBranch: false,
        branchStatus,
      });

      // WHEN
      await component.getByRole("button", { name: LOCK_NAME }).click();

      // THEN
      await expect.element(component.getByText("Read only", { exact: true })).toBeVisible();
      await expect.element(component.getByText(reason)).toBeVisible();
      await expect
        .element(component.getByRole("button", { name: "All permissions" }))
        .not.toBeInTheDocument();
    }
  );
});
