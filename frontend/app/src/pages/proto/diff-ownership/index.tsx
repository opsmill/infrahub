import { Button, ScrollArea } from "@infrahub/ui";
import { parseAsString, useQueryState } from "nuqs";
import { toast } from "react-toastify";

import { Row } from "@/shared/components/container";
import { DateDisplay } from "@/shared/components/display/date-display";
import { Icon } from "@/shared/components/display/icon";
import Content from "@/shared/components/layout/content";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Badge } from "@/shared/components/ui/badge";
import { QSP } from "@/shared/config/qsp";

import DiffTree from "@/entities/diff/ui/diff-tree";
import { DIFF_STATUS, type DiffNode, type DiffStatus } from "@/entities/diff/ui/node-diff/types";
import { ObjectHelpButton } from "@/entities/nodes/object/ui/object-help-button";
import { PROPOSED_CHANGE_OBJECT } from "@/entities/proposed-changes/domain/model/proposed-change";
import {
  DiffSummaryTag,
  DiffSummaryTagGroup,
} from "@/entities/proposed-changes/ui/diff-summary/diff-summary-tag-group";
import { ProposedChangeTab } from "@/entities/proposed-changes/ui/tabs/proposed-change-tab";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import { GROUPS, NODES } from "./data";
import { NodeRows } from "./rows";
import { BASE_BRANCH, DIFF_BRANCH, NodeCard } from "./shared";

const PATH = "/proto/diff-ownership";
const OTHER_TABS = ["Files", "Artifacts", "Schema", "Checks", "Tasks"];

const prototypeOnly = (action: string) =>
  toast(
    <Alert type={ALERT_TYPES.INFO} message={`Prototype only: ${action} does nothing here.`} />,
    {
      toastId: "proto-diff-ownership",
    }
  );

function DiffHeader() {
  const [status, setStatus] = useQueryState(
    QSP.STATUS,
    parseAsString.withOptions({ shallow: false })
  );
  const count = (value: DiffStatus) => NODES.filter((node) => node.status === value).length;
  const toggle = (value: DiffStatus) => setStatus(value === status ? null : value);

  return (
    <header className="flex items-center gap-2 border-b px-4 py-2">
      <DiffSummaryTagGroup selectionMode="single">
        {(["ADDED", "REMOVED", "UPDATED"] as const).map((value) => (
          <DiffSummaryTag
            key={value}
            variant={value === "ADDED" ? "added" : value === "REMOVED" ? "removed" : "updated"}
            count={count(value)}
            isMuted={!!status && status !== value}
            isClosable={status === value}
            onPress={() => toggle(value)}
          />
        ))}
        <DiffSummaryTag
          variant="conflicts"
          count={NODES.filter((node) => node.contains_conflict).length}
          isMuted={!!status && status !== DIFF_STATUS.CONFLICT}
          isClosable={status === DIFF_STATUS.CONFLICT}
          onPress={() => toggle(DIFF_STATUS.CONFLICT)}
        />
      </DiffSummaryTagGroup>
      <span className="ml-auto inline-flex gap-1 text-xs">
        Updated <DateDisplay date="2026-11-30T09:41:00+00:00" />
      </span>
      <Button size="sm" variant="primary" onPress={() => prototypeOnly("Refresh diff")}>
        <Icon icon="mdi:reload" />
        Refresh diff
      </Button>
      <Button size="sm" variant="primary-outline" onPress={() => prototypeOnly("Rebase")}>
        Rebase
      </Button>
    </header>
  );
}

function DiffOwnershipProto() {
  const { schema } = useSchema(PROPOSED_CHANGE_OBJECT);
  const [status] = useQueryState(QSP.STATUS);

  const isShown = (node: DiffNode) => {
    if (!status) return true;
    if (status === DIFF_STATUS.CONFLICT) return node.contains_conflict;
    return node.status === status;
  };
  const groups = GROUPS.map((group) => ({
    ...group,
    cases: group.cases.filter(({ node }) => isShown(node)),
  })).filter((group) => group.cases.length > 0);

  return (
    <Content.Card>
      <Content.CardTitle
        title="Atlanta edge rollout"
        description={
          <div className="inline-flex items-center gap-1 text-xs">
            <span className="font-semibold text-custom-blue-green">Alice Martin</span>
            wants to merge
            <Badge variant="blue">
              <Icon icon="mdi:layers-triple" className="mr-1" />
              {DIFF_BRANCH}
            </Badge>
            into
            <Badge variant="green" className="items-center">
              <Icon icon="mdi:layers-triple" className="mr-1" />
              {BASE_BRANCH}
            </Badge>
          </div>
        }
        reload={() => prototypeOnly("Reload")}
        end={
          <ObjectHelpButton
            documentationUrl={schema?.documentation}
            kind={PROPOSED_CHANGE_OBJECT}
            className="ml-auto"
          />
        }
      />

      <ScrollArea scrollX scrollY={false} scrollBarClassName="hidden" className="shrink-0 border-b">
        <nav aria-label="Tabs">
          <Row className="items-end gap-4 px-4">
            <ProposedChangeTab to="/proposed-changes" label="Overview" />
            <ProposedChangeTab to={PATH} label="Data" count={NODES.length} />
            {OTHER_TABS.map((label) => (
              <ProposedChangeTab key={label} to="/proposed-changes" label={label} />
            ))}
          </Row>
        </nav>
      </ScrollArea>

      <div className="flex h-page-body-tabs flex-col overflow-hidden">
        <DiffHeader />
        <div className="grid grow grid-cols-4 overflow-hidden">
          <nav className="col-span-1 overflow-auto border-r p-4">
            <DiffTree nodes={NODES.filter(isShown)} className="w-full" />
          </nav>
          <main className="col-start-2 col-end-5 space-y-8 overflow-auto bg-background p-4">
            {groups.map((group) => (
              <section key={group.title} aria-label={group.title} className="flex flex-col gap-4">
                <h2 className="font-semibold text-sm">{group.title}</h2>
                {group.cases.map(({ title, node }) => {
                  return (
                    <article key={node.uuid} aria-label={title} className="flex flex-col gap-1.5">
                      <h3 className="text-foreground-muted text-xs tabular-nums">
                        {NODES.indexOf(node) + 1}. {title}
                      </h3>
                      <NodeCard node={node}>
                        <NodeRows node={node} />
                      </NodeCard>
                    </article>
                  );
                })}
              </section>
            ))}
          </main>
        </div>
      </div>
    </Content.Card>
  );
}

export const Component = DiffOwnershipProto;
