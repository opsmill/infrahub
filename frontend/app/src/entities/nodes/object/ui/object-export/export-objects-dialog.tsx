import { Button, Checkbox, Label, Modal, Tooltip } from "@infrahub/ui";
import { useAtom } from "jotai";
import React from "react";
import { Heading, ProgressBar } from "react-aria-components";

import { Radio, RadioGroup } from "@/shared/components/aria/radio-group";
import { Col, Row } from "@/shared/components/container";
import { classNames } from "@/shared/utils/common";

import type { ColumnSurface } from "@/entities/nodes/columns/domain/model/column-surface";
import {
  IP_ADDRESS_COLUMN_SURFACE,
  IP_PREFIX_COLUMN_SURFACE,
} from "@/entities/nodes/columns/domain/rules/column-surfaces";
import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import {
  type CsvSeparator,
  DEFAULT_CSV_SEPARATOR,
  isCsvSeparator,
} from "@/entities/nodes/object/domain/model/object-export";
import { useExportObjects } from "@/entities/nodes/object/ui/hooks/use-export-objects";
import { csvSeparatorAtom } from "@/entities/nodes/object/ui/object-export/csv-separator.atom";
import type { Sort } from "@/entities/nodes/sort/domain/model/sort";
import type { FieldSchema } from "@/entities/schema/domain/model/schema";

// The IPAM list queries return no node metadata.
const SURFACES_WITHOUT_METADATA: ReadonlyArray<ColumnSurface> = [
  IP_PREFIX_COLUMN_SURFACE,
  IP_ADDRESS_COLUMN_SURFACE,
];

const formatCount = (count: number) => count.toLocaleString();

interface ExportProgressProps {
  label: string;
  value?: number;
  maxValue?: number;
}

function ExportProgress({ label, value, maxValue }: ExportProgressProps) {
  return (
    <ProgressBar
      value={value}
      maxValue={maxValue}
      isIndeterminate={value === undefined}
      className="flex flex-col gap-2"
    >
      {({ percentage, isIndeterminate }) => (
        <>
          <Label>{label}</Label>
          <div className="h-2.5 overflow-hidden rounded-full bg-border ring-1 ring-border-strong ring-inset">
            <div
              className={classNames(
                "h-full rounded-full bg-linear-to-b from-cyan-800 to-cyan-600 transition-all",
                isIndeterminate && "w-1/3 animate-pulse"
              )}
              style={isIndeterminate ? undefined : { width: `${percentage}%` }}
            />
          </div>
        </>
      )}
    </ProgressBar>
  );
}

interface ExportDialogLayoutProps {
  title: string;
  children: React.ReactNode;
  actions: React.ReactNode;
}

function ExportDialogLayout({ title, children, actions }: ExportDialogLayoutProps) {
  return (
    <>
      <Col className="gap-4 p-4">
        <Heading slot="title" className="font-semibold">
          {title}
        </Heading>
        {children}
      </Col>

      <Row className="justify-end bg-content-muted p-3">{actions}</Row>
    </>
  );
}

interface ExportOptionsProps {
  title: string;
  columnSurface: ColumnSurface;
  onCancel: () => void;
  onExport: (options: { separator: CsvSeparator; includeMetadata: boolean }) => void;
}

function ExportOptions({ title, columnSurface, onCancel, onExport }: ExportOptionsProps) {
  const [storedSeparator, setStoredSeparator] = useAtom(csvSeparatorAtom);
  const [includeMetadata, setIncludeMetadata] = React.useState(false);
  const metadataDescriptionId = React.useId();

  const separator = isCsvSeparator(storedSeparator) ? storedSeparator : DEFAULT_CSV_SEPARATOR;
  const isMetadataUnavailable = SURFACES_WITHOUT_METADATA.includes(columnSurface);

  const metadataCheckbox = (
    <Checkbox
      isSelected={includeMetadata && !isMetadataUnavailable}
      isDisabled={isMetadataUnavailable}
      onChange={setIncludeMetadata}
      aria-describedby={metadataDescriptionId}
    >
      Include metadata
    </Checkbox>
  );

  return (
    <ExportDialogLayout
      title={title}
      actions={
        <>
          <Button variant="outline" onPress={onCancel}>
            Cancel
          </Button>
          <Button
            variant="primary"
            onPress={() =>
              onExport({ separator, includeMetadata: includeMetadata && !isMetadataUnavailable })
            }
          >
            Export
          </Button>
        </>
      }
    >
      <RadioGroup
        value={separator}
        onChange={(value) => {
          if (isCsvSeparator(value)) setStoredSeparator(value);
        }}
        className="gap-2 text-sm"
      >
        <Label>Column separator</Label>
        <Radio value=",">Comma (,)</Radio>
        <Radio value=";">Semicolon (;)</Radio>
      </RadioGroup>

      <Col className="gap-1">
        {isMetadataUnavailable ? (
          <Tooltip
            message="Metadata is not available for IP prefixes and IP addresses."
            nonInteractiveTrigger
          >
            <div className="w-fit">{metadataCheckbox}</div>
          </Tooltip>
        ) : (
          metadataCheckbox
        )}
        <p id={metadataDescriptionId} className="pl-6 text-foreground-muted text-xs">
          Adds created_at, updated_at, created_by and updated_by columns.
        </p>
      </Col>
    </ExportDialogLayout>
  );
}

export interface ExportObjectsDialogProps {
  kind: string;
  fields: FieldSchema[];
  filters: Filter[];
  sort: Sort[] | null;
  ids?: string[];
  columnSurface: ColumnSurface;
  isOpen: boolean;
  onOpenChange: (isOpen: boolean) => void;
}

export function ExportObjectsDialog({
  kind,
  fields,
  filters,
  sort,
  ids,
  columnSurface,
  isOpen,
  onOpenChange,
}: ExportObjectsDialogProps) {
  const { state, start, cancel } = useExportObjects();
  const title = ids ? "Export selected nodes to CSV" : "Export to CSV";

  const handleOpenChange = (open: boolean) => {
    if (!open) cancel();
    onOpenChange(open);
  };
  const close = () => handleOpenChange(false);

  const handleExport = async (options: { separator: CsvSeparator; includeMetadata: boolean }) => {
    const isDownloaded = await start({ kind, fields, filters, sort, ids, ...options });
    if (isDownloaded) close();
  };

  const cancelButton = (
    <Button variant="outline" onPress={close}>
      Cancel
    </Button>
  );
  const closeButton = (
    <Button variant="outline" onPress={close}>
      Close
    </Button>
  );

  const renderContent = () => {
    switch (state.status) {
      case "options":
        return (
          <ExportOptions
            title={title}
            columnSurface={columnSurface}
            onCancel={close}
            onExport={handleExport}
          />
        );
      case "counting":
        return (
          <ExportDialogLayout title={title} actions={cancelButton}>
            <ExportProgress label="Counting nodes…" />
          </ExportDialogLayout>
        );
      case "reading":
        return (
          <ExportDialogLayout title={title} actions={cancelButton}>
            <ExportProgress
              label={`Read ${formatCount(state.read)} of ${formatCount(state.total)} nodes`}
              value={state.read}
              maxValue={state.total}
            />
          </ExportDialogLayout>
        );
      case "refused":
        return (
          <ExportDialogLayout title={title} actions={closeButton}>
            <p className="text-sm">
              {`${formatCount(state.count)} nodes match the filters, more than the limit of ${formatCount(state.limit)}. Add filters to export fewer nodes.`}
            </p>
          </ExportDialogLayout>
        );
      case "empty":
        return (
          <ExportDialogLayout title={title} actions={closeButton}>
            <p className="text-sm">No nodes match the filters.</p>
          </ExportDialogLayout>
        );
      case "failed":
        return (
          <ExportDialogLayout title={title} actions={closeButton}>
            <p className="text-sm">{`The export failed: ${state.message}`}</p>
          </ExportDialogLayout>
        );
    }
  };

  return (
    <Modal isOpen={isOpen} onOpenChange={handleOpenChange} className="w-md">
      {renderContent()}
    </Modal>
  );
}
