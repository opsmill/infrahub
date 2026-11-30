import { describe, expect, it } from "vitest";

import { buildCsvFile } from "./build-csv-file";

describe("buildCsvFile", () => {
  it("starts the file with a byte-order mark", () => {
    // GIVEN
    const header = ["id", "name"];

    // WHEN
    const file = buildCsvFile({ header, rows: [], separator: "," });

    // THEN
    expect(file.startsWith("\uFEFF")).toBe(true);
  });

  it("ends every line, the last one included, with a carriage return and a line feed", () => {
    // GIVEN
    const header = ["id", "name"];
    const rows = [
      ["1", "ams1-core1"],
      ["2", "ams1-edge1"],
    ];

    // WHEN
    const file = buildCsvFile({ header, rows, separator: "," });

    // THEN
    expect(file).toBe("\uFEFFid,name\r\n1,ams1-core1\r\n2,ams1-edge1\r\n");
  });

  it("joins the cells with the given separator", () => {
    // GIVEN
    const header = ["id", "name"];
    const rows = [["1", "ams1-core1"]];

    // WHEN
    const file = buildCsvFile({ header, rows, separator: ";" });

    // THEN
    expect(file).toBe("\uFEFFid;name\r\n1;ams1-core1\r\n");
  });

  it.each([
    ["ams1-core1", ",", "ams1-core1"],
    ["ams1-core1", ";", "ams1-core1"],
    ["=1+1", ",", "'=1+1"],
    ["=1+1", ";", "'=1+1"],
    ["-5", ",", "-5"],
    ["-5", ";", "-5"],
    ["+3.2", ",", "+3.2"],
    ["+3.2", ";", "+3.2"],
    ["- spare uplink", ",", "'- spare uplink"],
    ["- spare uplink", ";", "'- spare uplink"],
    ["+ spare uplink", ",", "'+ spare uplink"],
    ["@SUM(A1:A2)", ",", "'@SUM(A1:A2)"],
    ["\tindented", ",", "'\tindented"],
    ["\rreturned", ",", '"\'\rreturned"'],
    ["ams1, rack 4", ",", '"ams1, rack 4"'],
    ["ams1, rack 4", ";", "ams1, rack 4"],
    ["ams1; rack 4", ";", '"ams1; rack 4"'],
    ["ams1; rack 4", ",", "ams1; rack 4"],
    ['say "hi"', ",", '"say ""hi"""'],
    ['say "hi"', ";", '"say ""hi"""'],
    ["line 1\nline 2", ",", '"line 1\nline 2"'],
    ["line 1\r\nline 2", ";", '"line 1\r\nline 2"'],
  ] as const)("writes %j with separator %j as %j", (value, separator, expected) => {
    // GIVEN
    const rows = [[value]];

    // WHEN
    const file = buildCsvFile({ header: ["value"], rows, separator });

    // THEN
    expect(file).toBe(`\uFEFFvalue\r\n${expected}\r\n`);
  });

  it("applies the formula guard before quoting", () => {
    // GIVEN
    const rows = [["=a,b"]];

    // WHEN
    const file = buildCsvFile({ header: ["value"], rows, separator: "," });

    // THEN
    expect(file).toBe('\uFEFFvalue\r\n"\'=a,b"\r\n');
  });

  it("escapes the header cells like any other cell", () => {
    // GIVEN
    const header = ["id", "name, full"];

    // WHEN
    const file = buildCsvFile({ header, rows: [], separator: "," });

    // THEN
    expect(file).toBe('\uFEFFid,"name, full"\r\n');
  });
});
