import { beforeEach, describe, expect, it } from "vitest";

import { QSP } from "@/shared/config/qsp";

import { METADATA_CREATED_BY } from "@/entities/nodes/object/domain/model/metadata-filter-definitions";
import { UserMetadataFilterForm } from "@/entities/nodes/object/ui/filters/user-metadata-filter-form";

import { render } from "../../../../../../tests/components/render";

function seedFilters(filters: { name: string; value: unknown }[]) {
  window.history.replaceState(
    null,
    "",
    `/?${QSP.FILTER}=${encodeURIComponent(JSON.stringify(filters))}`
  );
}

function getAppliedFilters(): { name: string; value: unknown }[] {
  const raw = new URLSearchParams(window.location.search).get(QSP.FILTER);

  return raw ? JSON.parse(raw) : [];
}

describe("UserMetadataFilterForm", () => {
  beforeEach(() => {
    window.history.replaceState(null, "", window.location.pathname);
  });

  it("keeps the filter of another field whose name starts with its name", async () => {
    // GIVEN
    const otherFilter = { name: `${METADATA_CREATED_BY.name}_team__value`, value: "network" };
    seedFilters([otherFilter]);
    const component = await render(<UserMetadataFilterForm definition={METADATA_CREATED_BY} />);

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    // THEN
    expect(getAppliedFilters()).toEqual([otherFilter]);
  });
});
