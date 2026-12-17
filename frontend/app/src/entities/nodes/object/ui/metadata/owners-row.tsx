import { pluralize } from "@/shared/utils/string";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import type { Ownership, OwnershipOrigin } from "@/entities/nodes/object/domain/model/ownership";
import {
  MetadataCardLine,
  MetadataRow,
  MetadataRowPanel,
  MetadataRowTrigger,
  MetadataRowValue,
} from "@/entities/nodes/object/ui/metadata/metadata-list";
import {
  MetadataNodeLink,
  MetadataNodeLinks,
  MetadataNodeName,
} from "@/entities/nodes/object/ui/metadata/metadata-node-link";
import {
  ProfileBadge,
  TemplateBadge,
} from "@/entities/nodes/object/ui/metadata/profile-template-badges";

export function OwnersRow({ ownership }: { ownership: Ownership }) {
  switch (ownership.status) {
    case "not-set":
      return (
        <MetadataRow label="Owner">
          <MetadataRowValue>-</MetadataRowValue>
        </MetadataRow>
      );
    case "no-owner":
      return (
        <MetadataRow label="Owner">
          <MetadataRowTrigger>No owner</MetadataRowTrigger>
          <MetadataRowPanel>
            <OriginLine origin={ownership.origin} />
          </MetadataRowPanel>
        </MetadataRow>
      );
    case "owners": {
      const { origin, owners } = ownership;
      const count = owners.nodes.length + owners.deletedCount;

      return (
        <MetadataRow label={count > 1 ? "Owners" : "Owner"}>
          <MetadataRowTrigger>
            <OwnersValue owners={owners.nodes} count={count} />
          </MetadataRowTrigger>
          <MetadataRowPanel>
            <OriginLine origin={origin} />
            <MetadataNodeLinks nodes={owners} deletedLabel="deleted owner" />
          </MetadataRowPanel>
        </MetadataRow>
      );
    }
  }
}

function OwnersValue({ owners, count }: { owners: NodeCore[]; count: number }) {
  const [owner] = owners;

  if (count > 1) return pluralize(count, "owner");

  if (owner) return <MetadataNodeName node={owner} />;

  return <span className="text-foreground-muted">Deleted owner</span>;
}

function OriginLine({ origin }: { origin: OwnershipOrigin }) {
  return (
    <MetadataCardLine className="text-foreground-muted">
      <Origin origin={origin} />
    </MetadataCardLine>
  );
}

function Origin({ origin }: { origin: OwnershipOrigin }) {
  if (origin.from === "self") return "Set on this object";
  if (!origin.node) return `Inherited from a deleted ${origin.from}`;

  switch (origin.from) {
    case "profile":
      return (
        <>
          Inherited from <ProfileBadge node={origin.node} />
        </>
      );
    case "template":
      return (
        <>
          Inherited from <TemplateBadge node={origin.node} />
        </>
      );
    case "parent":
      return (
        <>
          Inherited from parent <MetadataNodeLink node={origin.node} />
        </>
      );
  }
}
