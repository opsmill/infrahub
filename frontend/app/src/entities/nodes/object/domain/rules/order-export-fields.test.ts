import { describe, expect, it } from "vitest";

import {
  generateAttributeSchema,
  generateRelationshipSchema,
} from "../../../../../../tests/fake/schema";
import { orderExportFields } from "./order-export-fields";

const description = generateAttributeSchema({ name: "description", kind: "Text" });
const memberType = generateAttributeSchema({ name: "member_type", kind: "Dropdown" });
const status = generateAttributeSchema({ name: "status", kind: "Dropdown" });
const parent = generateRelationshipSchema({ name: "parent", cardinality: "one" });

const fieldNames = (fields: Array<{ name: string }>) => fields.map((field) => field.name);

describe("orderExportFields", () => {
  it("keeps the fields in their order when no column order is given", () => {
    // GIVEN
    const fields = [description, memberType, parent];

    // WHEN
    const ordered = orderExportFields(fields, []);

    // THEN
    expect(fieldNames(ordered)).toEqual(["description", "member_type", "parent"]);
  });

  it("puts the named fields first, in the column order", () => {
    // GIVEN
    const fields = [description, status, memberType, parent];
    const columnOrder = ["member_type", "parent", "description"];

    // WHEN
    const ordered = orderExportFields(fields, columnOrder);

    // THEN
    expect(fieldNames(ordered)).toEqual(["member_type", "parent", "description", "status"]);
  });

  it("ignores names in the column order that are not fields", () => {
    // GIVEN
    const fields = [description, memberType];
    const columnOrder = ["id", "objectKind", "member_type", "utilization"];

    // WHEN
    const ordered = orderExportFields(fields, columnOrder);

    // THEN
    expect(fieldNames(ordered)).toEqual(["member_type", "description"]);
  });

  it("keeps a field the user hid out of the result", () => {
    // GIVEN
    const fields = [description];
    const columnOrder = ["member_type", "description"];

    // WHEN
    const ordered = orderExportFields(fields, columnOrder);

    // THEN
    expect(fieldNames(ordered)).toEqual(["description"]);
  });
});
