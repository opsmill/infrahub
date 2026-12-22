import { describe, expect, it } from "vitest";

import {
  generateNodeSchema,
  generateRelationshipSchema,
} from "../../../../../../tests/fake/schema";
import { isRequiredParentOfPeer } from "./is-required-parent-of-peer";

const deviceSchema = generateNodeSchema({
  kind: "InfraDevice",
  inherit_from: ["DcimGenericDevice"],
});

const interfacesRelationship = generateRelationshipSchema({
  name: "interfaces",
  kind: "Component",
  peer: "InfraInterface",
});

const interfaceSchema = (parent: Parameters<typeof generateRelationshipSchema>[0]) =>
  generateNodeSchema({
    kind: "InfraInterface",
    relationships: [generateRelationshipSchema({ name: "device", kind: "Parent", ...parent })],
  });

describe("isRequiredParentOfPeer", () => {
  it("is the required parent of a component peer that needs the object as its parent", () => {
    expect(
      isRequiredParentOfPeer({
        objectSchema: deviceSchema,
        relationshipSchema: interfacesRelationship,
        peerSchema: interfaceSchema({ peer: "InfraDevice", optional: false }),
      })
    ).toBe(true);
  });

  it("is the required parent when the parent of the peer is a generic of the object", () => {
    expect(
      isRequiredParentOfPeer({
        objectSchema: deviceSchema,
        relationshipSchema: interfacesRelationship,
        peerSchema: interfaceSchema({ peer: "DcimGenericDevice", optional: false }),
      })
    ).toBe(true);
  });

  it("is not the required parent when the parent of the peer is optional", () => {
    expect(
      isRequiredParentOfPeer({
        objectSchema: deviceSchema,
        relationshipSchema: interfacesRelationship,
        peerSchema: interfaceSchema({ peer: "InfraDevice", optional: true }),
      })
    ).toBe(false);
  });

  it("is not the required parent when the parent of the peer is another kind", () => {
    expect(
      isRequiredParentOfPeer({
        objectSchema: deviceSchema,
        relationshipSchema: interfacesRelationship,
        peerSchema: interfaceSchema({ peer: "LocationSite", optional: false }),
      })
    ).toBe(false);
  });

  it("is not the required parent of a peer in a relationship that is not a component", () => {
    expect(
      isRequiredParentOfPeer({
        objectSchema: deviceSchema,
        relationshipSchema: { ...interfacesRelationship, kind: "Generic" },
        peerSchema: interfaceSchema({ peer: "InfraDevice", optional: false }),
      })
    ).toBe(false);
  });

  it("is not the required parent when the schema of the peer is not loaded", () => {
    expect(
      isRequiredParentOfPeer({
        objectSchema: deviceSchema,
        relationshipSchema: interfacesRelationship,
        peerSchema: null,
      })
    ).toBe(false);
  });
});
