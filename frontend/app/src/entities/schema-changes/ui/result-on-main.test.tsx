import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { useIsBranchMerged } from "@/entities/branches/ui/hooks/use-is-branch-merged";
import { calculateBeforeMergeResultFromApi } from "@/entities/schema-changes/api/calculate-before-merge-result-from-api";
import { getBeforeMergeFailingNodesFromApi } from "@/entities/schema-changes/api/get-before-merge-failing-nodes-from-api";
import { getBeforeMergeResultFromApi } from "@/entities/schema-changes/api/get-before-merge-result-from-api";
import { getMergeApplicationFromApi } from "@/entities/schema-changes/api/get-merge-application-from-api";
import { getSchemaChangeFromApi } from "@/entities/schema-changes/api/get-schema-change-from-api";
import { getSchemaChangeOperationCountsFromApi } from "@/entities/schema-changes/api/get-schema-change-operation-counts-from-api";
import { getSchemaChangeOperationsFromApi } from "@/entities/schema-changes/api/get-schema-change-operations-from-api";
import { getSchemaChangesFromApi } from "@/entities/schema-changes/api/get-schema-changes-from-api";
import { getStagedSchemaChangeFromApi } from "@/entities/schema-changes/api/get-staged-schema-change-from-api";

import { render } from "../../../../tests/components/render";
import {
  generateBeforeMergeFailingNodesApiResult,
  generateBeforeMergeMigrationWire,
  generateBeforeMergeResultApiResult,
  generateBeforeMergeResultWire,
  generateBeforeMergeStepWire,
  generateFailingNodeWires,
  generateWouldFailStepWire,
} from "../../../../tests/fake/before-merge-result";
import { generateBranch } from "../../../../tests/fake/branch";
import {
  generateDetailWire,
  generateOperationsApiResult,
  generateOperationWire,
  generateSchemaChangeApiResult,
  generateSchemaChangeOperation,
  generateSchemaChangesApiResult,
  generateSummaryWire,
} from "../../../../tests/fake/schema-change";
import { MergeCheckOnMainSummary } from "./merge-check-on-main-summary";
import { SchemaMigrationsTabContent } from "./schema-migrations-tab-content";

vi.mock("@/entities/schema-changes/api/get-merge-application-from-api");
vi.mock("@/entities/schema-changes/api/get-staged-schema-change-from-api");
vi.mock("@/entities/authentication/ui/auth-provider");
vi.mock("@/entities/branches/ui/hooks/use-default-branch");
vi.mock("@/entities/branches/ui/hooks/use-is-branch-merged");
vi.mock("@/entities/schema-changes/api/get-schema-changes-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-operations-from-api");
vi.mock("@/entities/schema-changes/api/get-schema-change-operation-counts-from-api");
vi.mock("@/entities/schema-changes/api/get-before-merge-result-from-api");
vi.mock("@/entities/schema-changes/api/get-before-merge-failing-nodes-from-api");
vi.mock("@/entities/schema-changes/api/calculate-before-merge-result-from-api");

const resultApiMock = vi.mocked(getBeforeMergeResultFromApi);
const failingNodesApiMock = vi.mocked(getBeforeMergeFailingNodesFromApi);
const calculateApiMock = vi.mocked(calculateBeforeMergeResultFromApi);

const SOURCE_BRANCH = "add-serial";

const OPERATION_TITLE = "Make shortname of LocationSite mandatory";

const NEWEST = generateSummaryWire({ id: "change-2", name: "00002_serial", version: 2 });
const OLDEST = generateSummaryWire({ id: "change-1", name: "00001_serial", version: 1 });
const STAGED = generateSummaryWire({
  id: "staged-1",
  name: "serial_update",
  status: "STAGED",
  version: null,
  applied_at: null,
});

function mockHistory(summaries = [NEWEST, OLDEST]) {
  vi.mocked(getSchemaChangesFromApi).mockResolvedValue(generateSchemaChangesApiResult(summaries));
  vi.mocked(getSchemaChangeFromApi).mockImplementation(async ({ schemaChangeId }) => {
    const summary = summaries.find(({ id }) => id === schemaChangeId);
    return generateSchemaChangeApiResult(
      summary ? generateDetailWire({ ...summary, branch: SOURCE_BRANCH }) : null
    );
  });
  vi.mocked(getSchemaChangeOperationsFromApi).mockImplementation(async ({ schemaChangeId }) =>
    generateOperationsApiResult(schemaChangeId, [
      generateOperationWire({ position: 0 }),
      generateOperationWire({ position: 1, element_name: "serial", property_name: "label" }),
    ])
  );
  vi.mocked(getSchemaChangeOperationCountsFromApi).mockImplementation(
    async ({ schemaChangeIds }) => ({
      data: {
        InfrahubSchemaChange: {
          edges: summaries
            .filter(({ id }) => schemaChangeIds.includes(id))
            .map(({ id }) => ({ node: { id, operations: { count: 2 } } })),
        },
      },
    })
  );
}

function mockResult(wire: ReturnType<typeof generateBeforeMergeResultWire> | null) {
  resultApiMock.mockResolvedValue(generateBeforeMergeResultApiResult(wire));
}

/** Selects a schema change through the URL, as the merge entry is selected by default. */
function renderProposedChangeTab(schemaChangeId = NEWEST.id) {
  window.history.replaceState(null, "", `?schema_change=${schemaChangeId}`);
  return render(
    <SchemaMigrationsTabContent
      branchName={SOURCE_BRANCH}
      schemaDiffUrl="/proposed-changes/pc-1/schema"
      includeStaged={false}
      isMergeCheckExpected
    />
  );
}

function renderBranchTab() {
  return render(
    <SchemaMigrationsTabContent
      branchName={SOURCE_BRANCH}
      schemaDiffUrl={`/branches/${SOURCE_BRANCH}/schema`}
    />
  );
}

describe("the result of the merge into the default branch", () => {
  const initialPath = window.location.pathname;

  beforeEach(() => {
    vi.mocked(getMergeApplicationFromApi).mockResolvedValue({
      data: { InfrahubSchemaChangeMergeApplication: null },
    });
    vi.mocked(getStagedSchemaChangeFromApi).mockResolvedValue({
      data: { InfrahubSchemaChange: { edges: [] } },
    });
    vi.mocked(useAuth).mockReturnValue({
      accessToken: "token",
      isAuthenticated: true,
      setToken: () => {},
      user: { id: "user-1" },
    });
    vi.mocked(useDefaultBranch).mockReturnValue(generateBranch({ name: "main", is_default: true }));
    vi.mocked(useIsBranchMerged).mockReturnValue(false);
    mockHistory();
    calculateApiMock.mockResolvedValue({
      data: { SchemaChangeBeforeMergeResultCalculate: { ok: true, started: true, task: null } },
    });
  });

  afterEach(() => {
    vi.resetAllMocks();
    window.history.replaceState(null, "", initialPath);
  });

  test("shows on a proposed change that the merge would fail, when it was checked, and the result of each revision", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire({}, [generateWouldFailStepWire()]));

    // WHEN
    const component = await renderProposedChangeTab();

    // THEN
    await expect
      .element(
        component.getByText(
          "The schema changes of this branch that the merge applies to main, with their result there."
        )
      )
      .toBeVisible();
    const check = component.getByRole("region", { name: "Merge into main" });
    await expect.element(check).toMatchTextContent("Merging into main would fail · 37 objects");
    await expect.element(check).toMatchTextContent(/Checked/);
    const history = component.getByRole("complementary");
    await expect
      .element(history.getByRole("button", { name: /00002/ }))
      .toMatchTextContent("Would fail on main · 37 objects");
    await expect
      .element(history.getByRole("button", { name: /00001/ }))
      .toMatchTextContent("Not checked against main");
    await expect
      .element(component.getByRole("list", { name: "Result of the schema change" }))
      .toMatchTextContent("Would become revision 00014 on main");
    expect(resultApiMock).toHaveBeenCalledWith(
      expect.objectContaining({ branchName: SOURCE_BRANCH })
    );
  });

  test("says on a proposed change that the merge and each revision are not checked when no result is stored", async () => {
    // GIVEN
    mockResult(null);

    // WHEN
    const component = await renderProposedChangeTab();

    // THEN
    await expect
      .element(component.getByRole("region", { name: "Merge into main" }))
      .toMatchTextContent("Not checked against main");
    await expect
      .element(component.getByRole("complementary").getByText("Not checked against main"))
      .toHaveLength(3);
  });

  test("starts a new check of the merge with Check the merge, and reads the result again", async () => {
    // GIVEN
    mockResult(null);
    const component = await renderProposedChangeTab();

    // WHEN
    await component.getByRole("button", { name: "Check the merge" }).click();

    // THEN
    await vi.waitFor(() =>
      expect(calculateApiMock).toHaveBeenCalledWith({ branch: SOURCE_BRANCH })
    );
    await vi.waitFor(() => expect(resultApiMock).toHaveBeenCalledTimes(2));
  });

  test("says that the merge would pass", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire());

    // WHEN
    const component = await renderProposedChangeTab();

    // THEN
    await expect.element(component.getByText("Merging into main passes")).toBeVisible();
    await expect
      .element(
        component
          .getByRole("complementary")
          .getByRole("button", { name: /00002/ })
          .getByText("Passes on main")
      )
      .toBeVisible();
    await expect.element(component.getByRole("button", { name: "Check again" })).toBeVisible();
  });

  test("says why the merge would be refused, and which revision the merge refuses", async () => {
    // GIVEN
    mockResult(
      generateBeforeMergeResultWire(
        { refusals: ["The default branch renamed description to notes."] },
        [
          generateBeforeMergeStepWire({
            status: "CONFLICT",
            error: "The default branch removed InfraPlatform.",
            target_version: null,
          }),
        ]
      )
    );

    // WHEN
    const component = await renderProposedChangeTab();

    // THEN
    await expect.element(component.getByText("Merging into main would be refused")).toBeVisible();
    await expect
      .element(component.getByText("The default branch renamed description to notes."))
      .toBeVisible();
    const summary = component.getByRole("list", { name: "Result of the schema change" });
    await expect.element(summary).toMatchTextContent("Refused on main");
    await expect.element(summary).toMatchTextContent("The default branch removed InfraPlatform.");
  });

  test("says that the check is out of date", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire({ out_of_date: true }));

    // WHEN
    const component = await renderProposedChangeTab();

    // THEN
    await expect
      .element(
        component
          .getByRole("region", { name: "Merge into main" })
          .getByText(/Out of date: the schema of add-serial or main changed/)
      )
      .toBeVisible();
  });

  test("says that the check could not finish, with its error", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire({ status: "FAILED", error: "Out of memory" }, []));

    // WHEN
    const component = await renderProposedChangeTab();

    // THEN
    await expect
      .element(component.getByText("The check of the merge into main could not finish"))
      .toBeVisible();
    await expect.element(component.getByText("Out of memory").first()).toBeVisible();
  });

  test("shows the objects of the default branch that an operation would make fail, ten at a time, linked to the default branch", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire({}, [generateWouldFailStepWire()]));
    failingNodesApiMock.mockResolvedValue(
      generateBeforeMergeFailingNodesApiResult(generateFailingNodeWires(2, 11), 12)
    );
    const component = await renderProposedChangeTab();
    const operations = component.getByRole("region", { name: "2 operations" });

    // WHEN
    await operations
      .getByRole("button", { name: new RegExp(OPERATION_TITLE) })
      .first()
      .click();

    // THEN
    await expect
      .element(operations.getByRole("button", { name: new RegExp(OPERATION_TITLE) }).first())
      .toMatchTextContent("37 objects would fail on main");
    const link = component.getByRole("link", { name: "device-01" });
    await expect.element(link).toBeVisible();
    expect(link.element().getAttribute("href")).not.toContain("branch=");
    await expect
      .element(component.getByText("The check kept 12 of the 37 objects that would fail."))
      .toBeVisible();

    // WHEN
    await component
      .getByRole("navigation", { name: /Pages of the objects that fail/ })
      .getByRole("button", { name: "Next" })
      .click();

    // THEN
    await expect.element(component.getByRole("link", { name: "device-11" })).toBeVisible();
    expect(failingNodesApiMock).toHaveBeenCalledWith(
      expect.objectContaining({
        branchName: SOURCE_BRANCH,
        stepPosition: 0,
        validationPosition: 0,
        offset: 10,
        limit: 10,
      })
    );
  });

  test("shows an operation that the merge leaves out, and the migrations another one would run on the default branch", async () => {
    // GIVEN
    mockResult(
      generateBeforeMergeResultWire({}, [
        generateBeforeMergeStepWire({
          left_out_operations: [
            {
              reason: "ALREADY_EXISTS_ON_DEFAULT_BRANCH",
              operation: generateSchemaChangeOperation({ position: 1 }),
            },
          ],
          migrations: { count: 1, edges: [{ node: generateBeforeMergeMigrationWire() }] },
        }),
      ])
    );
    const component = await renderProposedChangeTab();
    const operations = component.getByRole("region", { name: "2 operations" });

    // THEN
    await expect
      .element(operations.getByRole("button", { name: new RegExp(OPERATION_TITLE) }).first())
      .toMatchTextContent("would change 120 objects on main");
    await expect.element(operations.getByText("left out on main")).toBeVisible();

    // WHEN
    await operations
      .getByRole("button", { name: new RegExp(OPERATION_TITLE) })
      .first()
      .click();

    // THEN
    await expect.element(component.getByText("Migrations on main")).toBeVisible();
    await expect
      .element(component.getByText("would change 120 objects of InfraDevice"))
      .toBeVisible();

    // WHEN
    await operations.getByText("left out on main").click();

    // THEN
    await expect.element(component.getByText("Already exists on default branch")).toBeVisible();
  });

  test("shows the result of the whole merge and of each applied revision on the branch tab", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire({}, [generateWouldFailStepWire()]));

    // WHEN
    const component = await renderBranchTab();

    // THEN
    await expect
      .element(component.getByRole("region", { name: "Merge into main" }))
      .toMatchTextContent("Merging into main would fail · 37 objects");
    await expect
      .element(component.getByRole("complementary").getByText("Would fail on main · 37 objects"))
      .toBeVisible();
    expect(component.getByRole("button", { name: "Check again" }).elements()).toHaveLength(1);
  });

  test("counts the operations of the merge by their outcome on the default branch", async () => {
    // GIVEN
    mockResult(
      generateBeforeMergeResultWire({}, [
        generateWouldFailStepWire(),
        generateBeforeMergeStepWire({
          id: "before-merge-step-2",
          position: 1,
          schema_change: { id: "change-1", branch: SOURCE_BRANCH, version: 1 },
          left_out_operations: [
            {
              reason: "ALREADY_EXISTS_ON_DEFAULT_BRANCH",
              operation: generateSchemaChangeOperation({ position: 0 }),
            },
          ],
        }),
      ])
    );

    // WHEN
    const component = await renderBranchTab();

    // THEN
    const bar = component.getByRole("list", { name: "Operations of the merge by outcome on main" });
    await expect
      .element(bar.getByRole("button", { name: "1 operation would fail on main" }))
      .toBeVisible();
    await expect
      .element(bar.getByRole("button", { name: "2 operations would change no data on main" }))
      .toBeVisible();
    await expect
      .element(bar.getByRole("button", { name: "1 operation not checked or left out on main" }))
      .toBeVisible();
    expect(bar.getByRole("button").elements()).toHaveLength(3);
  });

  test("opens the first revision with an outcome at its operation when its section is pressed", async () => {
    // GIVEN
    mockResult(
      generateBeforeMergeResultWire({}, [
        generateBeforeMergeStepWire(),
        generateBeforeMergeStepWire({
          id: "before-merge-step-2",
          position: 1,
          schema_change: { id: "change-1", branch: SOURCE_BRANCH, version: 1 },
          left_out_operations: [
            {
              reason: "ALREADY_EXISTS_ON_DEFAULT_BRANCH",
              operation: generateSchemaChangeOperation({ position: 1 }),
            },
          ],
        }),
      ])
    );
    const component = await renderBranchTab();

    // WHEN
    await component
      .getByRole("button", { name: "1 operation not checked or left out on main" })
      .click();

    // THEN
    await expect
      .element(component.getByRole("complementary").getByRole("button", { name: /00001/ }))
      .toHaveAttribute("aria-current", "true");
    const row = component
      .getByRole("region", { name: "2 operations" })
      .getByRole("button", { name: /LocationSite\.serial/ });
    await expect.element(row).toHaveAttribute("aria-expanded", "true");
    await expect.element(row).toHaveFocus();
  });

  test("offers to check the merge on the branch tab when no result is stored, and lists no result in the history", async () => {
    // GIVEN
    mockResult(null);

    // WHEN
    const component = await renderBranchTab();

    // THEN
    const summary = component.getByRole("list", { name: "Result of the schema change" });
    await expect.element(summary).toMatchTextContent("Not checked against main");
    await expect
      .element(
        component
          .getByRole("region", { name: "Merge into main" })
          .getByRole("button", { name: "Check the merge" })
      )
      .toBeVisible();
    expect(summary.getByRole("button", { name: /^Check/ }).elements()).toHaveLength(0);
    expect(component.getByRole("complementary").element().textContent).not.toMatch(/main/);
    expect(document.body.textContent).not.toMatch(
      /(Passes|Would fail|Left out|Refused|passes|would fail|left out) on main|Would become revision/
    );
  });

  test("starts a new check of the merge from the overview on the branch tab", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire({}, [generateWouldFailStepWire()]));
    const component = await renderBranchTab();
    const band = component.getByRole("region", { name: "Merge into main" });

    // WHEN
    await band.getByRole("button", { name: "Check again" }).click();

    // THEN
    await vi.waitFor(() =>
      expect(calculateApiMock).toHaveBeenCalledWith({ branch: SOURCE_BRANCH })
    );
    await vi.waitFor(() => expect(resultApiMock).toHaveBeenCalledTimes(2));
  });

  test("waits while a check of the merge runs, with the button disabled", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire({ status: "RUNNING" }, []));

    // WHEN
    const component = await renderBranchTab();

    // THEN
    const band = component.getByRole("region", { name: "Merge into main" });
    await expect.element(band).toMatchTextContent("Checking the merge into main…");
    await expect.element(band.getByRole("button", { name: "Check again" })).toBeDisabled();
    expect(band.getByText(/Checking/).elements()).toHaveLength(1);
  });

  test("says why the check of the merge could not start", async () => {
    // GIVEN
    mockResult(null);
    calculateApiMock.mockRejectedValue(new Error("The server could not be reached."));
    const component = await renderBranchTab();

    // WHEN
    await component.getByRole("button", { name: "Check the merge" }).click();

    // THEN
    await expect
      .element(component.getByRole("alert"))
      .toHaveTextContent("Could not start the check: The server could not be reached.");
  });

  test("offers no check of the merge for a merged branch, and says why", async () => {
    // GIVEN
    vi.mocked(useIsBranchMerged).mockReturnValue(true);
    mockResult(generateBeforeMergeResultWire({}, [generateWouldFailStepWire()]));

    // WHEN
    const component = await renderBranchTab();

    // THEN
    await expect
      .element(component.getByRole("region", { name: "Merge into main" }))
      .toMatchTextContent("add-serial is merged into main, so its merge cannot be checked again.");
    await expect
      .element(component.getByRole("list", { name: "Result of the schema change" }))
      .toBeVisible();
    expect(component.getByRole("button", { name: /^Check/ }).elements()).toHaveLength(0);
  });

  test("offers one check of the merge on a proposed change, above the history", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire());

    // WHEN
    const component = await renderProposedChangeTab();

    // THEN
    await expect.element(component.getByRole("button", { name: "Check again" })).toBeVisible();
    await expect
      .element(component.getByRole("list", { name: "Result of the schema change" }))
      .toMatchTextContent("Passes on main");
    expect(component.getByRole("button", { name: "Check again" }).elements()).toHaveLength(1);
  });

  test("shows no result on main for the staged schema change, which applies to the branch only", async () => {
    // GIVEN
    mockHistory([STAGED, NEWEST]);
    mockResult(generateBeforeMergeResultWire({}, [generateWouldFailStepWire()]));

    // WHEN
    const component = await renderBranchTab();

    // THEN
    const history = component.getByRole("complementary");
    await expect
      .element(history.getByRole("button", { name: /00002/ }))
      .toMatchTextContent("Would fail on main · 37 objects");
    expect(history.getByRole("button", { name: /^staged/ }).element().textContent).not.toMatch(
      /main/
    );
    const summary = component.getByRole("list", { name: "Result of the schema change" });
    await expect.element(summary).toBeVisible();
    expect(summary.getByRole("button", { name: /^Check/ }).elements()).toHaveLength(0);
  });

  test("does not read a result for the default branch, which merges into no other branch", async () => {
    // GIVEN
    vi.mocked(useDefaultBranch).mockReturnValue(
      generateBranch({ name: SOURCE_BRANCH, is_default: true })
    );

    // WHEN
    const component = await renderBranchTab();

    // THEN
    await expect.element(component.getByRole("heading", { name: OPERATION_TITLE })).toBeVisible();
    expect(resultApiMock).not.toHaveBeenCalled();
    expect(component.getByRole("button", { name: /^Check/ }).elements()).toHaveLength(0);
    expect(component.getByRole("region", { name: "Merge into main" }).elements()).toHaveLength(0);
  });

  test("sums up the result of the merge on the overview of a proposed change, linked to the Schema migrations tab", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire({}, [generateWouldFailStepWire()]));

    // WHEN
    const component = await render(
      <MergeCheckOnMainSummary
        branchName={SOURCE_BRANCH}
        detailsUrl="/proposed-changes/pc-1/schema-migrations"
      />
    );

    // THEN
    const link = component.getByRole("link", {
      name: "Merging into main would fail · 37 objects",
    });
    await expect.element(link).toBeVisible();
    expect(link.element().getAttribute("href")).toBe("/proposed-changes/pc-1/schema-migrations");
  });
});

describe("the merge entry of a proposed change", () => {
  const initialPath = window.location.pathname;

  beforeEach(() => {
    vi.mocked(getMergeApplicationFromApi).mockResolvedValue({
      data: { InfrahubSchemaChangeMergeApplication: null },
    });
    vi.mocked(getStagedSchemaChangeFromApi).mockResolvedValue({
      data: { InfrahubSchemaChange: { edges: [] } },
    });
    vi.mocked(useAuth).mockReturnValue({
      accessToken: "token",
      isAuthenticated: true,
      setToken: () => {},
      user: { id: "user-1" },
    });
    vi.mocked(useDefaultBranch).mockReturnValue(generateBranch({ name: "main", is_default: true }));
    vi.mocked(useIsBranchMerged).mockReturnValue(false);
    mockHistory();
  });

  afterEach(() => {
    vi.resetAllMocks();
    window.history.replaceState(null, "", initialPath);
  });

  test("is selected first and lists the schema changes in merge order, each with its result on main", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire({}, [generateWouldFailStepWire()]));
    window.history.replaceState(null, "", initialPath);

    // WHEN
    const component = await render(
      <SchemaMigrationsTabContent
        branchName={SOURCE_BRANCH}
        schemaDiffUrl="/proposed-changes/pc-1/schema"
        includeStaged={false}
        isMergeCheckExpected
      />
    );

    // THEN
    await expect.element(component.getByRole("heading", { name: "Merge into main" })).toBeVisible();
    const history = component.getByRole("complementary");
    await expect
      .element(history.getByRole("button", { name: /^merge/ }))
      .toHaveAttribute("aria-current", "true");
    await expect
      .element(component.getByRole("list", { name: "Result of the merge" }))
      .toMatchTextContent("Merging into main would fail · 37 objects");
    const order = component.getByRole("list", {
      name: `Schema changes of ${SOURCE_BRANCH}, in merge order`,
    });
    await expect.element(order.getByRole("listitem").first()).toMatchTextContent(/^1.*00001/);
    await expect
      .element(order.getByRole("listitem").nth(1))
      .toMatchTextContent("Would fail on main · 37 objects");

    // WHEN
    await order.getByRole("button").first().click();

    // THEN
    await expect
      .element(component.getByRole("list", { name: "Result of the schema change" }))
      .toBeVisible();
    expect(window.location.search).toBe("?schema_change=change-1");
  });

  test("moves between the merge and the schema changes with Newer and Older", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire());
    window.history.replaceState(null, "", initialPath);
    const component = await render(
      <SchemaMigrationsTabContent
        branchName={SOURCE_BRANCH}
        schemaDiffUrl="/proposed-changes/pc-1/schema"
        includeStaged={false}
        isMergeCheckExpected
      />
    );
    const pager = component.getByRole("navigation", { name: "Newer and older schema changes" });

    // THEN
    await expect.element(pager).toHaveTextContent("1 / 3");
    await expect
      .element(
        pager.getByRole("button", { name: "Newer: Merge into main comes first in the history." })
      )
      .toHaveAttribute("aria-disabled", "true");

    // WHEN
    await pager.getByRole("button", { name: /^Older/ }).click();

    // THEN
    await expect.element(pager).toHaveTextContent("2 / 3");
    expect(window.location.search).toBe("?schema_change=change-2");

    // WHEN
    await pager.getByRole("button", { name: "Newer: Merge into main" }).click();

    // THEN
    await expect.element(component.getByRole("heading", { name: "Merge into main" })).toBeVisible();
    expect(window.location.search).toBe("?schema_change=merge");
  });

  test("lists every schema change of the branch in merge order, fifty at a time", async () => {
    // GIVEN
    const summaries = Array.from({ length: 52 }, (_, index) =>
      generateSummaryWire({
        id: `change-${52 - index}`,
        name: `${String(52 - index).padStart(5, "0")}_change`,
        version: 52 - index,
      })
    );
    mockHistory(summaries);
    vi.mocked(getSchemaChangesFromApi).mockImplementation(async ({ limit, offset }) =>
      generateSchemaChangesApiResult(
        summaries.slice(offset ?? 0, (offset ?? 0) + (limit ?? 50)),
        52
      )
    );
    mockResult(generateBeforeMergeResultWire());
    window.history.replaceState(null, "", initialPath);

    // WHEN
    const component = await render(
      <SchemaMigrationsTabContent
        branchName={SOURCE_BRANCH}
        schemaDiffUrl="/proposed-changes/pc-1/schema"
        includeStaged={false}
        isMergeCheckExpected
      />
    );

    // THEN
    await expect
      .element(component.getByRole("heading", { name: "52 schema changes, in merge order" }))
      .toBeVisible();
    const order = component.getByRole("list", {
      name: `Schema changes of ${SOURCE_BRANCH}, in merge order`,
    });
    expect(order.getByRole("listitem").elements()).toHaveLength(50);
    await expect.element(order.getByRole("listitem").first()).toMatchTextContent(/00001/);
    await expect.element(component.getByText(/scroll the history/)).not.toBeInTheDocument();

    // WHEN
    await component.getByRole("button", { name: "Show the next 2 schema changes" }).click();

    // THEN
    await expect.element(order.getByRole("listitem").nth(51)).toMatchTextContent(/00052/);
    expect(vi.mocked(getSchemaChangesFromApi)).toHaveBeenCalledWith(
      expect.objectContaining({ offset: 50, includeStaged: false })
    );
  });

  test("says when the schema changes of the merge could not be read, and reads them again", async () => {
    // GIVEN
    mockResult(generateBeforeMergeResultWire());
    window.history.replaceState(null, "", initialPath);
    vi.mocked(getSchemaChangesFromApi)
      .mockResolvedValueOnce(generateSchemaChangesApiResult([NEWEST, OLDEST]))
      .mockResolvedValueOnce({
        data: undefined,
        errors: [{ message: "Too many requests" }],
      } as never)
      .mockResolvedValue(generateSchemaChangesApiResult([NEWEST, OLDEST]));

    // WHEN
    const component = await render(
      <SchemaMigrationsTabContent
        branchName={SOURCE_BRANCH}
        schemaDiffUrl="/proposed-changes/pc-1/schema"
        includeStaged={false}
        isMergeCheckExpected
      />
    );

    // THEN
    await expect
      .element(component.getByRole("alert"))
      .toMatchTextContent("Could not load the schema changes of the merge: Too many requests");

    // WHEN
    await component.getByRole("alert").getByRole("button", { name: "Try again" }).click();

    // THEN
    await expect
      .element(component.getByRole("heading", { name: "2 schema changes, in merge order" }))
      .toBeVisible();
  });
});
