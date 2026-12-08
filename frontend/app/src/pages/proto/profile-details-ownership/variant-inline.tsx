import React from "react";
import { useSearchParams } from "react-router";

import { ExtraFieldIndicator } from "@/entities/nodes/object/ui/object-details/object-data-display/extra-field-indicator";
import { ObjectDataRow } from "@/entities/nodes/object/ui/object-details/object-data-display/object-data-row";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import {
  type FoldProps,
  type ObjectLabelStyle,
  ObjectLabelStyleContext,
  type StateStyle,
  StateStyleContext,
  TrayFold,
} from "./cards";
import { DEVICE_CASES, givesSomething, PROFILE_KIND } from "./data";
import {
  DetailsCard,
  FieldPopover,
  FieldValue,
  isManyRelationship,
  NodePopover,
  ProfilePage,
  type ProfileRow,
  useProfileRows,
} from "./page";

type Fold = (props: FoldProps) => React.ReactNode;

export function useDeviceCase() {
  const [searchParams] = useSearchParams();
  const key = searchParams.get("case");
  return DEVICE_CASES.find((deviceCase) => deviceCase.key === key) ?? DEVICE_CASES[0]!;
}

/** The real row: value and metadata button sit directly in the row, the fold goes under them. */
function InlineRow({ row, Fold }: { row: ProfileRow; Fold: Fold }) {
  const { given } = row.mock;
  const isMany = isManyRelationship(row);
  const isExtra = row.schema.display === "extra";
  const value = (
    <>
      <FieldValue row={row} />
      {!isMany && <FieldPopover row={row} />}
      {isExtra && <ExtraFieldIndicator className="ml-auto" />}
    </>
  );

  return (
    <ObjectDataRow
      className={isMany ? undefined : "group/metadata"}
      fieldSchema={row.schema}
      objectKind={PROFILE_KIND}
      value={
        givesSomething(given) ? (
          <div className="flex min-w-0 flex-1 flex-col">
            <div className="flex min-h-8 items-center gap-2">{value}</div>
            <div className="pb-1">
              <Fold given={given} level="field" />
            </div>
          </div>
        ) : (
          value
        )
      }
    />
  );
}

function FoldPage({ Fold }: { Fold: Fold }) {
  const { schema } = useSchema(PROFILE_KIND);
  const [showExtra, setShowExtra] = React.useState(false);
  const rows = useProfileRows(schema!, showExtra);
  const deviceCase = useDeviceCase();

  return (
    <ProfilePage nodePopover={<NodePopover />}>
      <DetailsCard showExtra={showExtra} onToggleExtra={() => setShowExtra((prev) => !prev)}>
        <div className="border-b px-3 py-2.5">
          {/* A new key closes the fold when the case changes. */}
          <Fold key={deviceCase.key} given={deviceCase.given} level="object" />
        </div>
        <div className="divide-y">
          {rows.map((row) => (
            <InlineRow key={row.schema.name} row={row} Fold={Fold} />
          ))}
        </div>
      </DetailsCard>
    </ProfilePage>
  );
}

function ObjectLabelVersion({ style }: { style: ObjectLabelStyle }) {
  return (
    <ObjectLabelStyleContext value={style}>
      <FoldPage Fold={TrayFold} />
    </ObjectLabelStyleContext>
  );
}

export const VariantCurrent = () => <ObjectLabelVersion style="current" />;
export const VariantTitle = () => <ObjectLabelVersion style="title" />;
export const VariantColon = () => <ObjectLabelVersion style="colon" />;
export const VariantLine = () => <ObjectLabelVersion style="line" />;
export const VariantStacked = () => <ObjectLabelVersion style="stacked" />;

function StateVersion({ style }: { style: StateStyle }) {
  return (
    <StateStyleContext value={style}>
      <FoldPage Fold={TrayFold} />
    </StateStyleContext>
  );
}

export const VariantStateWords = () => <StateVersion style="words" />;
