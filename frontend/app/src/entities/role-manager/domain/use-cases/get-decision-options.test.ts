import { describe, expect, it } from "vitest";

import {
  globalPermissionDecisions,
  objectPermissionDecisions,
} from "@/entities/role-manager/domain/model/decision";
import { getDecisionOptions } from "@/entities/role-manager/domain/use-cases/get-decision-options";

describe("getDecisionOptions", () => {
  it("returns objectPermissionDecisions for CoreObjectPermission decision", () => {
    // GIVEN
    const schemaKind = "CoreObjectPermission";
    const attributeName = "decision";

    // WHEN
    const result = getDecisionOptions(schemaKind, attributeName);

    // THEN
    expect(result).toBe(objectPermissionDecisions);
  });

  it("returns globalPermissionDecisions for CoreGlobalPermission decision", () => {
    // GIVEN
    const schemaKind = "CoreGlobalPermission";
    const attributeName = "decision";

    // WHEN
    const result = getDecisionOptions(schemaKind, attributeName);

    // THEN
    expect(result).toBe(globalPermissionDecisions);
  });

  it("returns null when attributeName is not 'decision'", () => {
    // GIVEN
    const schemaKind = "CoreObjectPermission";
    const attributeName = "action";

    // WHEN
    const result = getDecisionOptions(schemaKind, attributeName);

    // THEN
    expect(result).toBeNull();
  });

  it("returns null for a non-permission schema kind", () => {
    // GIVEN
    const schemaKind = "CoreAccount";
    const attributeName = "decision";

    // WHEN
    const result = getDecisionOptions(schemaKind, attributeName);

    // THEN
    expect(result).toBeNull();
  });

  it("returns null when schemaKind is undefined", () => {
    // GIVEN / WHEN
    const result = getDecisionOptions(undefined, "decision");

    // THEN
    expect(result).toBeNull();
  });
});
