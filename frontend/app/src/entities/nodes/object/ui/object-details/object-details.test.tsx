import { beforeEach, describe, expect, it, vi } from "vitest";

import type { NodeObjectWithMetadata } from "@/entities/nodes/object/domain/model/node";
import { getTargetLineageMetadata } from "@/entities/nodes/object/domain/use-cases/get-target-lineage-metadata";
import { ObjectDetails } from "@/entities/nodes/object/ui/object-details/object-details";
import { getRepositoryBranchStatus } from "@/entities/repository/domain/use-cases/get-repository-branch-status";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";

import { render } from "../../../../../../tests/components/render";
import { generateNodeAttributeWithMetadata } from "../../../../../../tests/fake/node";
import { generatePermission } from "../../../../../../tests/fake/permission";
import {
  generateAttributeSchema,
  generateNodeSchema,
  generateProfileSchema,
  generateTemplateSchema,
} from "../../../../../../tests/fake/schema";

vi.mock("@/entities/nodes/object/domain/use-cases/get-target-lineage-metadata");
vi.mock("@/entities/repository/domain/use-cases/get-repository-branch-status");
vi.mock("@/entities/repository/ui/repository-push-to-remote-card", () => ({
  RepositoryPushToRemoteCard: () => <p>Push to remote</p>,
}));

const branchStatusMock = vi.mocked(getRepositoryBranchStatus);

const permission = generatePermission();

const attributes = [
  generateAttributeSchema({ name: "name", label: "Name", branch: "agnostic", order_weight: 1000 }),
  generateAttributeSchema({ name: "commit", label: "Commit", branch: "local", order_weight: 2000 }),
];

const tagSchema: ModelSchema = generateNodeSchema({
  kind: "BuiltinTag",
  name: "Tag",
  namespace: "Builtin",
  label: "Tag",
  branch: "aware",
  inherit_from: [],
  attributes,
  relationships: [],
});

const repositorySchema: ModelSchema = generateNodeSchema({
  kind: "CoreRepository",
  name: "Repository",
  namespace: "Core",
  label: "Repository",
  branch: "agnostic",
  inherit_from: ["CoreGenericRepository"],
  attributes,
  relationships: [],
});

const readOnlyRepositorySchema: ModelSchema = generateNodeSchema({
  ...repositorySchema,
  kind: "CoreReadOnlyRepository",
  name: "ReadOnlyRepository",
  label: "Read-only repository",
});

const objectData: NodeObjectWithMetadata = {
  id: "object-1",
  display_label: "demo-object",
  __typename: "BuiltinTag",
  name: generateNodeAttributeWithMetadata({ value: "demo-object" }),
  commit: generateNodeAttributeWithMetadata({ value: "abc1234" }),
};

beforeEach(() => {
  branchStatusMock.mockResolvedValue({ rows: [], count: 0 });
  vi.mocked(getTargetLineageMetadata).mockReset();
  vi.mocked(getTargetLineageMetadata).mockResolvedValue({
    object: { ownership: { status: "not-set" }, sources: { nodes: [], deletedIds: [] } },
    fields: {},
  });
});

describe("ObjectDetails target lineage gate", () => {
  it("shows what a profile gives to its target objects", async () => {
    // GIVEN
    const profileSchema = generateProfileSchema({ kind: "ProfileBuiltinTag", attributes });

    // WHEN
    const component = await render(
      <ObjectDetails
        objectSchema={profileSchema}
        objectData={{ ...objectData, __typename: "ProfileBuiltinTag" }}
        permission={permission}
      />
    );

    // THEN
    await expect
      .element(
        component.getByRole("button", {
          name: "Target object Owner inherited Source 0",
          exact: true,
        })
      )
      .toBeVisible();
  });

  it("shows what an object template gives to its target objects", async () => {
    // GIVEN
    const templateSchema = generateTemplateSchema({ kind: "TemplateBuiltinTag", attributes });

    // WHEN
    const component = await render(
      <ObjectDetails
        objectSchema={templateSchema}
        objectData={{ ...objectData, __typename: "TemplateBuiltinTag" }}
        permission={permission}
      />
    );

    // THEN
    await expect
      .element(
        component.getByRole("button", {
          name: "Target object Owner inherited Source 0",
          exact: true,
        })
      )
      .toBeVisible();
  });

  it("does not request target lineage for a node of another kind", async () => {
    // GIVEN
    const nodeSchema = tagSchema;

    // WHEN
    const component = await render(
      <ObjectDetails objectSchema={nodeSchema} objectData={objectData} permission={permission} />
    );

    // THEN
    await expect.element(component.getByText("Commit", { exact: true })).toBeVisible();
    expect(getTargetLineageMetadata).not.toHaveBeenCalled();
    await expect
      .element(component.getByRole("button", { name: /^Target object/ }))
      .not.toBeInTheDocument();
  });
});

describe("ObjectDetails repository kind gate", () => {
  it("renders a single details card for a non-repository kind", async () => {
    const component = await render(
      <ObjectDetails objectSchema={tagSchema} objectData={objectData} permission={permission} />
    );

    await expect.element(component.getByText("Details", { exact: true })).toBeVisible();
    await expect.element(component.getByText("Name", { exact: true })).toBeVisible();
    await expect.element(component.getByText("Commit", { exact: true })).toBeVisible();

    expect(component.getByText("Details", { exact: true }).elements()).toHaveLength(1);
    expect(component.getByText("On this branch", { exact: true }).elements()).toHaveLength(0);
    expect(component.getByRole("region", { name: "Details" }).elements()).toHaveLength(1);
  });

  it("renders the two-card split for the read-write repository kind", async () => {
    const component = await render(
      <ObjectDetails
        objectSchema={repositorySchema}
        objectData={{ ...objectData, __typename: "CoreRepository" }}
        permission={permission}
      />
    );

    await expect.element(component.getByRole("region", { name: "Details" })).toBeVisible();
    await expect
      .element(component.getByRole("region", { name: "On this branch test-branch" }))
      .toBeVisible();
  });

  it("renders the two-card split for a kind that inherits from the repository generic", async () => {
    const component = await render(
      <ObjectDetails
        objectSchema={readOnlyRepositorySchema}
        objectData={{ ...objectData, __typename: "CoreReadOnlyRepository" }}
        permission={permission}
      />
    );

    await expect.element(component.getByRole("region", { name: "Details" })).toBeVisible();
    await expect
      .element(component.getByRole("region", { name: "On this branch test-branch" }))
      .toBeVisible();
  });
});
