import { expect, test, vi } from "vitest";

import { runGeneratorFromApi } from "@/entities/generators/api/run-generator-from-api";

import { render } from "../../../../tests/components/render";
import { GeneratorRunButton } from "./generator-run-button";

vi.mock("@/entities/generators/api/run-generator-from-api");

test("runs a generator for the supplied nodes and links to the task outside a node page", async () => {
  // GIVEN
  vi.mocked(runGeneratorFromApi).mockResolvedValue({
    data: { CoreGeneratorDefinitionRun: { task: { id: "task-1" } } },
  });
  const component = await render(
    <GeneratorRunButton generatorId="gen-1" targetNodeIds={["node-a"]}>
      Run for A
    </GeneratorRunButton>
  );

  // WHEN
  await component.getByRole("button", { name: "Run for A" }).click();

  // THEN
  await expect
    .element(component.getByRole("link", { name: "View task details" }))
    .toHaveAttribute("href", "/tasks/task-1");
  expect(runGeneratorFromApi).toHaveBeenCalledWith(
    expect.objectContaining({ generatorId: "gen-1", targetNodeIds: ["node-a"] })
  );
});
