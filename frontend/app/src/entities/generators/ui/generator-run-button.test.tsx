import { expect, test, vi } from "vitest";

import { runGeneratorFromApi } from "@/entities/generators/api/run-generator-from-api";
import { useCanRunGenerators } from "@/entities/generators/ui/hooks/use-can-run-generators";

import { render } from "../../../../tests/components/render";
import { GeneratorRunButton } from "./generator-run-button";

vi.mock("@/entities/generators/api/run-generator-from-api");

vi.mock("@/entities/generators/ui/hooks/use-can-run-generators");

test("runs a generator for the supplied nodes and links to the task outside a node page", async () => {
  // GIVEN
  vi.mocked(useCanRunGenerators).mockReturnValue({ isAllowed: true });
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

test("disables the instance action when generator runs are denied", async () => {
  vi.mocked(useCanRunGenerators).mockReturnValue({
    isAllowed: false,
    message: "Sign in to run generators",
  });
  const component = await render(<GeneratorRunButton generatorId="gen-1" isDisabled={false} />);
  await expect.element(component.getByRole("button", { name: "Run" })).toBeDisabled();
});
