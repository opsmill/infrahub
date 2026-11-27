// PROTOTYPE design-jam artifact-check-retry
// Baseline: today's Checks view, fed with the prototype data, so every direction is compared with what ships now.

import { Button, Tooltip } from "@infrahub/ui";
import { useState } from "react";

import { Retry } from "@/shared/components/buttons/retry";
import Accordion from "@/shared/components/display/accordion";
import { Icon } from "@/shared/components/display/icon";
import { PieChart } from "@/shared/components/display/pie-chart";
import { CodeViewer } from "@/shared/components/editor/code/code-viewer";
import NoDataFound from "@/shared/components/errors/no-data-found";
import { Badge } from "@/shared/components/ui/badge";
import { classNames } from "@/shared/utils/common";

import type { DatasetName, ProtoCheck, ProtoValidator, ValidatorKind } from "../fixtures-v1";
import { KIND_LABELS } from "../fixtures-v1";
import { PageFrame } from "../page-frame-v1";
import { type Outcome, useSimulatedChecks } from "../use-simulated-checks-v1";

const PAGE_SIZE = 10;

const stats = (validators: ProtoValidator[]) => {
  const count = (fn: (v: ProtoValidator) => boolean) => validators.filter(fn).length;
  const success = count((v) => v.state === "completed" && v.conclusion === "success");
  const inProgress = count((v) => v.state === "in_progress" || v.state === "queued");
  const failure = count((v) => v.state === "completed" && v.conclusion === "failure");
  if (!success && !inProgress && !failure) return [{ name: "Empty", value: 1 }];
  return [
    success && { name: "Success", value: success, className: "text-success-strong" },
    inProgress && { name: "In progress", value: inProgress, className: "text-warning-strong" },
    failure && { name: "Failure", value: failure, className: "text-danger-strong" },
  ].filter(Boolean);
};

const stateIcon = (v: ProtoValidator) => {
  if (v.state !== "completed") {
    return <Icon icon="mdi:clock-time-four-outline" className="text-yellow-500" />;
  }
  return v.conclusion === "success" ? (
    <Icon icon="mdi:check-circle-outline" className="text-green-500" />
  ) : (
    <Icon icon="mdi:warning" className="text-red-500" />
  );
};

const borderFor = (check: ProtoCheck) =>
  check.conclusion === "success"
    ? "border-green-400"
    : check.conclusion === null
      ? "border-yellow-400"
      : "border-red-400";

function CheckCard({ check }: { check: ProtoCheck }) {
  return (
    <div
      className={classNames(
        "flex min-w-0 flex-col rounded-md border border-l-4 bg-content-muted p-2",
        borderFor(check)
      )}
    >
      <div className="flex items-center">
        <Icon
          icon={
            check.conclusion === "success"
              ? "mdi:check-circle-outline"
              : check.conclusion === null
                ? "mdi:warning-circle-outline"
                : "mdi:warning"
          }
          className={classNames(
            "mr-2",
            check.conclusion === "success"
              ? "text-green-500"
              : check.conclusion === null
                ? "text-yellow-500"
                : "text-red-500"
          )}
        />
        <span className="min-w-0 break-all">{check.name}</span>
      </div>
      {check.message && (
        <div className="mt-2 min-w-0">
          <Accordion title="Message" className="min-w-0">
            <CodeViewer>{check.message}</CodeViewer>
          </Accordion>
        </div>
      )}
    </div>
  );
}

function ValidatorRow({ validator }: { validator: ProtoValidator }) {
  const [page, setPage] = useState(0);
  const pages = Math.max(1, Math.ceil(validator.checks.length / PAGE_SIZE));
  const visible = validator.checks.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  return (
    <Accordion
      className="rounded-md bg-content p-2"
      title={
        <div className="flex items-center gap-2">
          {stateIcon(validator)}
          <span className="break-all">{validator.label}</span>
          {validator.definition && (
            <Icon icon="mdi:open-in-new" className="shrink-0 text-subtle-muted" />
          )}
        </div>
      }
    >
      <div className="grid min-w-0 grid-cols-1 gap-4 p-2 2xl:grid-cols-2">
        {visible.map((check) => (
          <CheckCard key={check.id} check={check} />
        ))}
      </div>
      {pages > 1 && (
        <div className="flex items-center justify-end gap-2 p-2 text-xs">
          <Button
            size="xs"
            variant="ghost"
            isDisabled={page === 0}
            onPress={() => setPage(page - 1)}
          >
            Previous
          </Button>
          <span className="tabular-nums">
            {page * PAGE_SIZE + 1}-{Math.min((page + 1) * PAGE_SIZE, validator.checks.length)} of{" "}
            {validator.checks.length}
          </span>
          <Button
            size="xs"
            variant="ghost"
            isDisabled={page >= pages - 1}
            onPress={() => setPage(page + 1)}
          >
            Next
          </Button>
        </div>
      )}
    </Accordion>
  );
}

export function TodayRev01({ dataset, outcome }: { dataset: DatasetName; outcome: Outcome }) {
  const sim = useSimulatedChecks(dataset, outcome);
  const kinds = [...new Set(sim.validators.map((v) => v.kind))] as ValidatorKind[];
  const busy = sim.validators.some((v) => v.state !== "completed");

  return (
    <PageFrame
      checksBadge={
        <Badge className="rounded-full font-medium text-foreground-muted tabular-nums">
          {sim.validators.length}
        </Badge>
      }
    >
      <div className="grow bg-background text-sm">
        <div className="m-4 flex justify-center">
          <div className="relative flex flex-col-reverse items-center">
            <div className="flex items-center justify-between p-2 lg:absolute lg:top-1/2 lg:-left-28 lg:-translate-y-1/2">
              <Button
                onPress={sim.runAll}
                isDisabled={!sim.isAuthenticated}
                variant="ghost"
                className="gap-1 data-hovered:bg-highlight"
              >
                Retry all
                <Retry isLoading={busy} isDisabled={busy} />
              </Button>
            </div>
            <div className="flex">
              {kinds.map((kind) => {
                const data = stats(sim.validators.filter((v) => v.kind === kind));
                return (
                  <div key={kind} className="group relative flex flex-col items-center p-2">
                    <PieChart data={data} />
                    <div className="flex h-6 items-center justify-center">
                      <span className="absolute text-xs group-hover:invisible">
                        {KIND_LABELS[kind]}
                      </span>
                      <div className="invisible absolute group-hover:visible">
                        <Tooltip message={`Retry ${KIND_LABELS[kind]}`}>
                          <span>
                            <Retry onClick={() => sim.runAll()} />
                          </span>
                        </Tooltip>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
        {sim.validators.length === 0 ? (
          <NoDataFound message="No checks for this proposed change." />
        ) : (
          <div className="space-y-2 p-4 pt-0">
            {sim.validators.map((v) => (
              <ValidatorRow key={v.id} validator={v} />
            ))}
          </div>
        )}
      </div>
    </PageFrame>
  );
}
