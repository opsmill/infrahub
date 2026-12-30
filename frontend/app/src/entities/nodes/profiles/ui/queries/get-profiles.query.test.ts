import { hashKey } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, test } from "vitest";

import { store } from "@/shared/stores";

import { getProfilesQueryOptions } from "@/entities/nodes/profiles/ui/queries/get-profiles.query";
import type { NodeSchema } from "@/entities/schema/domain/model/schema";
import {
  genericSchemasAtom,
  nodeSchemasAtom,
  profileSchemasAtom,
} from "@/entities/schema/stores/schema.atom";

import {
  generateGenericSchema,
  generateNodeSchema,
  generateProfileSchema,
} from "../../../../../../tests/fake/schema";

const deviceSchema = generateNodeSchema({
  kind: "InfraDevice",
  generate_profile: true,
  inherit_from: [],
});
const deviceProfile = generateProfileSchema({ kind: "ProfileInfraDevice", hash: "device" });
const taggableProfile = generateProfileSchema({ kind: "ProfileInfraTaggable", hash: "taggable" });

const keyOfProfiles = (schema: NodeSchema = deviceSchema) =>
  hashKey(getProfilesQueryOptions({ schema, branchName: "main", atDate: null }).queryKey);

describe("getProfilesQueryOptions", () => {
  beforeEach(() => {
    store.set(nodeSchemasAtom, [deviceSchema]);
    store.set(genericSchemasAtom, [
      generateGenericSchema({ kind: "InfraTaggable", generate_profile: true }),
    ]);
    store.set(profileSchemasAtom, [deviceProfile, taggableProfile]);
  });

  afterEach(() => {
    store.set(nodeSchemasAtom, []);
    store.set(genericSchemasAtom, []);
    store.set(profileSchemasAtom, []);
  });

  test("requests the profiles again when the kind inherits from another generic", () => {
    expect(keyOfProfiles({ ...deviceSchema, inherit_from: ["InfraTaggable"] })).not.toBe(
      keyOfProfiles()
    );
  });

  test("requests the profiles again when the fields of a profile change", () => {
    // GIVEN
    const before = keyOfProfiles();

    // WHEN
    store.set(profileSchemasAtom, [{ ...deviceProfile, hash: "changed" }, taggableProfile]);

    // THEN
    expect(keyOfProfiles()).not.toBe(before);
  });

  test("shares the profiles while the schemas stay the same", () => {
    expect(keyOfProfiles({ ...deviceSchema })).toBe(keyOfProfiles());
  });
});
