import { createStore, Provider } from "jotai";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";

import { datetimeAtom } from "@/shared/stores/time.atom";

import type { ColumnSurface } from "@/entities/nodes/columns/domain/model/column-surface";
import {
  IP_ADDRESS_COLUMN_SURFACE,
  IP_PREFIX_COLUMN_SURFACE,
  OBJECT_COLUMN_SURFACE,
} from "@/entities/nodes/columns/domain/rules/column-surfaces";
import { getExportFileName } from "@/entities/nodes/object/domain/rules/get-export-file-name";
import {
  type ExportObjectsParams,
  type ExportObjectsResult,
  exportObjects,
} from "@/entities/nodes/object/domain/use-cases/export-objects";
import { SORT_DIRECTION, type Sort } from "@/entities/nodes/sort/domain/model/sort";

import { render } from "../../../../../../tests/components/render";
import { initPointerTracking } from "../../../../../../tests/components/utils";
import { generateAttributeSchema } from "../../../../../../tests/fake/schema";
import { ExportObjectsDialog, type ExportObjectsDialogProps } from "./export-objects-dialog";

vi.mock("@/entities/nodes/object/domain/use-cases/export-objects");

const KIND = "InfraDevice";
const SEPARATOR_STORAGE_KEY = "csv-export-separator";
const AT_DATE = new Date("2026-11-30T14:05:00Z");
// The branch the test render helper provides.
const BRANCH_NAME = "test-branch";

const nameField = generateAttributeSchema({ name: "name", kind: "Text" });

const COMPLETED: ExportObjectsResult = {
  status: "completed",
  rows: [["node-1", "node-1", "Node 1", KIND, "edge-1"]],
  nodeCount: 1,
};

const renderDialog = (overrides: Partial<ExportObjectsDialogProps> = {}) => {
  const jotaiStore = createStore();
  jotaiStore.set(datetimeAtom, AT_DATE);

  return render(
    <Provider store={jotaiStore}>
      <ExportObjectsDialog
        kind={KIND}
        fields={[nameField]}
        filters={[]}
        sort={null}
        columnSurface={OBJECT_COLUMN_SURFACE}
        isOpen
        onOpenChange={vi.fn()}
        {...overrides}
      />
    </Provider>
  );
};

// `Blob.text()` drops the byte-order mark, which the file has to keep.
const readFile = async (blob: Blob | undefined) =>
  blob && new TextDecoder("utf-8", { ignoreBOM: true }).decode(await blob.arrayBuffer());

/** An export that stays in progress until the test settles it. */
const deferExport = () => {
  let settle: (result: ExportObjectsResult) => void = () => {};
  const calls: ExportObjectsParams[] = [];
  const pending = new Promise<ExportObjectsResult>((resolve) => {
    settle = resolve;
  });
  vi.mocked(exportObjects).mockImplementation((params) => {
    calls.push(params);
    return pending;
  });
  return { calls, pending, settle };
};

describe("ExportObjectsDialog", () => {
  const exportObjectsMock = vi.mocked(exportObjects);
  const downloadedFileNames: string[] = [];
  const downloadedBlobs: Blob[] = [];

  beforeEach(() => {
    downloadedFileNames.length = 0;
    downloadedBlobs.length = 0;
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement
    ) {
      downloadedFileNames.push(this.download);
    });
    const createObjectURL = URL.createObjectURL.bind(URL);
    vi.spyOn(URL, "createObjectURL").mockImplementation((object) => {
      if (object instanceof Blob) downloadedBlobs.push(object);
      return createObjectURL(object);
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    exportObjectsMock.mockReset();
    localStorage.removeItem(SEPARATOR_STORAGE_KEY);
  });

  describe("separator", () => {
    test("preselects the separator stored in the browser", async () => {
      // GIVEN
      localStorage.setItem(SEPARATOR_STORAGE_KEY, JSON.stringify(";"));

      // WHEN
      const component = await renderDialog();

      // THEN
      await expect.element(component.getByRole("radio", { name: "Semicolon (;)" })).toBeChecked();
    });

    test("preselects the comma when the stored value is not a separator", async () => {
      // GIVEN
      localStorage.setItem(SEPARATOR_STORAGE_KEY, JSON.stringify("|"));

      // WHEN
      const component = await renderDialog();

      // THEN
      await expect.element(component.getByRole("radio", { name: "Comma (,)" })).toBeChecked();
    });

    test("stores the separator the user picks", async () => {
      // GIVEN
      const component = await renderDialog();

      // WHEN
      await component.getByText("Semicolon (;)").click();

      // THEN
      await expect.poll(() => localStorage.getItem(SEPARATOR_STORAGE_KEY)).toBe('";"');
    });

    test("writes the file with the chosen separator", async () => {
      // GIVEN
      exportObjectsMock.mockResolvedValue(COMPLETED);
      const component = await renderDialog();
      await component.getByText("Semicolon (;)").click();

      // WHEN
      await component.getByRole("button", { name: "Export", exact: true }).click();

      // THEN
      await expect
        .poll(() => readFile(downloadedBlobs[0]))
        .toBe(
          "\uFEFFid;hfid;display_label;kind;name\r\nnode-1;node-1;Node 1;InfraDevice;edge-1\r\n"
        );
    });
  });

  describe("metadata", () => {
    test("leaves the metadata option off when the dialog opens", async () => {
      // GIVEN
      const columnSurface = OBJECT_COLUMN_SURFACE;

      // WHEN
      const component = await renderDialog({ columnSurface });

      // THEN
      const checkbox = component.getByRole("checkbox", { name: "Include metadata" });
      await expect.element(checkbox).not.toBeChecked();
      await expect.element(checkbox).toBeEnabled();
    });

    test("requests the metadata columns when the option is checked", async () => {
      // GIVEN
      const { calls } = deferExport();
      const component = await renderDialog();
      await component.getByText("Include metadata").click();

      // WHEN
      await component.getByRole("button", { name: "Export", exact: true }).click();

      // THEN
      await expect.poll(() => calls[0]?.includeMetadata).toBe(true);
      expect(calls[0]?.columns.slice(-4).map((column) => column.name)).toEqual([
        "created_at",
        "updated_at",
        "created_by",
        "updated_by",
      ]);
    });

    test.each<[string, ColumnSurface]>([
      ["IP prefix", IP_PREFIX_COLUMN_SURFACE],
      ["IP address", IP_ADDRESS_COLUMN_SURFACE],
    ])("disables the metadata option on the %s list", async (_, columnSurface) => {
      // GIVEN
      const props = { columnSurface };

      // WHEN
      const component = await renderDialog(props);

      // THEN
      await expect
        .element(component.getByRole("checkbox", { name: "Include metadata" }))
        .toBeDisabled();
    });

    test("explains why the metadata option is disabled on an IPAM list", async () => {
      // GIVEN
      const component = await renderDialog({ columnSurface: IP_PREFIX_COLUMN_SURFACE });
      const heading = component.getByRole("heading", { name: "Export to CSV" });
      await initPointerTracking(heading);

      // WHEN
      await component.getByText("Include metadata").hover();

      // THEN
      await expect
        .element(
          component.getByRole("tooltip", {
            name: "Metadata is not available for IP prefixes and IP addresses.",
          })
        )
        .toBeVisible();
      await initPointerTracking(heading);
    });
  });

  describe("progress", () => {
    test("shows that the nodes are being counted", async () => {
      // GIVEN
      deferExport();
      const component = await renderDialog();

      // WHEN
      await component.getByRole("button", { name: "Export", exact: true }).click();

      // THEN
      await expect.element(component.getByText("Counting nodes…")).toBeVisible();
    });

    test("shows how many nodes have been read, with the locale's digit grouping", async () => {
      // GIVEN
      exportObjectsMock.mockImplementation(({ onProgress }) => {
        onProgress(1500, 3000);
        return new Promise(() => {});
      });
      const component = await renderDialog();

      // WHEN
      await component.getByRole("button", { name: "Export", exact: true }).click();

      // THEN
      await expect
        .element(
          component.getByText(`Read ${(1500).toLocaleString()} of ${(3000).toLocaleString()} nodes`)
        )
        .toBeVisible();
    });
  });

  describe("outcomes", () => {
    test("explains that too many nodes match the filters", async () => {
      // GIVEN
      exportObjectsMock.mockResolvedValue({ status: "refused", count: 12_345, limit: 10_000 });
      const component = await renderDialog();

      // WHEN
      await component.getByRole("button", { name: "Export", exact: true }).click();

      // THEN
      await expect
        .element(
          component.getByText(
            `${(12_345).toLocaleString()} nodes match the filters, more than the limit of ${(10_000).toLocaleString()}. Add filters to export fewer nodes.`
          )
        )
        .toBeVisible();
    });

    test("explains that no node matches the filters", async () => {
      // GIVEN
      exportObjectsMock.mockResolvedValue({ status: "empty" });
      const component = await renderDialog();

      // WHEN
      await component.getByRole("button", { name: "Export", exact: true }).click();

      // THEN
      await expect.element(component.getByText("No nodes match the filters.")).toBeVisible();
    });

    test("shows the error of a failed export and downloads nothing", async () => {
      // GIVEN
      exportObjectsMock.mockRejectedValue(new Error("Request failed"));
      const component = await renderDialog();

      // WHEN
      await component.getByRole("button", { name: "Export", exact: true }).click();

      // THEN
      await expect.element(component.getByText("The export failed: Request failed")).toBeVisible();
      expect(downloadedFileNames).toEqual([]);
    });
  });

  describe("closing", () => {
    test("stops the export when Cancel is pressed while the nodes are read", async () => {
      // GIVEN
      const { calls } = deferExport();
      const component = await renderDialog();
      await component.getByRole("button", { name: "Export", exact: true }).click();
      await vi.waitFor(() => expect(calls).toHaveLength(1));

      // WHEN
      await component.getByRole("button", { name: "Cancel" }).click();

      // THEN
      expect(calls[0]?.signal.aborted).toBe(true);
    });

    test("stops the export when Escape is pressed while the nodes are read", async () => {
      // GIVEN
      const { calls } = deferExport();
      const onOpenChange = vi.fn();
      const component = await renderDialog({ onOpenChange });
      await component.getByRole("button", { name: "Export", exact: true }).click();
      await vi.waitFor(() => expect(calls).toHaveLength(1));

      // WHEN
      await userEvent.keyboard("{Escape}");

      // THEN
      expect(calls[0]?.signal.aborted).toBe(true);
      expect(onOpenChange).toHaveBeenCalledWith(false);
    });

    test("does not download the file of an export stopped by closing the dialog", async () => {
      // GIVEN
      const { calls, pending, settle } = deferExport();
      const component = await renderDialog();
      await component.getByRole("button", { name: "Export", exact: true }).click();
      await vi.waitFor(() => expect(calls).toHaveLength(1));
      await component.getByRole("button", { name: "Cancel" }).click();

      // WHEN
      settle(COMPLETED);
      await pending;

      // THEN
      expect(downloadedFileNames).toEqual([]);
    });

    test("stops the export when the dialog leaves the page while the nodes are read", async () => {
      // GIVEN
      const { calls } = deferExport();
      const component = await renderDialog();
      await component.getByRole("button", { name: "Export", exact: true }).click();
      await vi.waitFor(() => expect(calls).toHaveLength(1));

      // WHEN
      await component.unmount();

      // THEN
      expect(calls[0]?.signal.aborted).toBe(true);
    });
  });

  describe("download", () => {
    test("downloads the file named after the kind, the branch and the export moment", async () => {
      // GIVEN
      exportObjectsMock.mockResolvedValue(COMPLETED);
      const component = await renderDialog();

      // WHEN
      await component.getByRole("button", { name: "Export", exact: true }).click();

      // THEN
      await expect
        .poll(() => downloadedFileNames)
        .toEqual([getExportFileName(KIND, BRANCH_NAME, AT_DATE)]);
    });

    test("closes the dialog once the file is downloaded", async () => {
      // GIVEN
      exportObjectsMock.mockResolvedValue(COMPLETED);
      const onOpenChange = vi.fn();
      const component = await renderDialog({ onOpenChange });

      // WHEN
      await component.getByRole("button", { name: "Export", exact: true }).click();

      // THEN
      await vi.waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    });

    test("reads the list's kind, filters, sort and selected nodes at the export moment", async () => {
      // GIVEN
      const { calls } = deferExport();
      const filters = [{ name: "name__value", value: "ams1" }];
      const sort: Sort[] = [{ field: "name__value", direction: SORT_DIRECTION.DESC }];
      const component = await renderDialog({ filters, sort, ids: ["node-1", "node-2"] });

      // WHEN
      await component.getByRole("button", { name: "Export", exact: true }).click();

      // THEN
      await vi.waitFor(() =>
        expect(calls[0]).toMatchObject({
          kind: KIND,
          filters,
          sort,
          ids: ["node-1", "node-2"],
          includeMetadata: false,
          branchName: BRANCH_NAME,
          atDate: AT_DATE,
        })
      );
    });
  });
});
