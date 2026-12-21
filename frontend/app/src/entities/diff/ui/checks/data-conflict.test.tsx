import { afterEach, describe, expect, test, vi } from "vitest";

import { useProposedChange } from "@/entities/proposed-changes/ui/hooks/use-proposed-change";

import { render } from "../../../../../tests/components/render";
import { generateProposedChange } from "../../../../../tests/fake/proposed-change";
import { DataConflict } from "./data-conflict";

vi.mock("@/shared/components/ui/id", () => ({ Id: () => null }));
vi.mock("@/entities/proposed-changes/ui/hooks/use-proposed-change");

describe("DataConflict", () => {
  const useProposedChangeMock = vi.mocked(useProposedChange);

  afterEach(() => {
    vi.resetAllMocks();
  });

  test("shows the destination branch change before the source branch change when the destination is not named main", async () => {
    // GIVEN
    useProposedChangeMock.mockReturnValue(
      generateProposedChange({
        source_branch: { value: "feature-1" },
        destination_branch: { value: "primary" },
      })
    );
    const changes = [
      { branch: "feature-1", previous: "old-feature", new: "new-feature" },
      { branch: "primary", previous: "old-primary", new: "new-primary" },
    ];

    // WHEN
    const component = await render(
      <DataConflict id="conflict-node-1" kind="InfraDevice" name="description" changes={changes} />
    );

    // THEN
    await expect
      .element(component.getByRole("link"))
      .toMatchTextContent(/old-primary.*new-primary.*old-feature.*new-feature/);
  });
});
