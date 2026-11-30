import { describe, expect, it } from "vitest";

import { getExportFileName } from "./get-export-file-name";

describe("getExportFileName", () => {
  const atDate = new Date("2026-11-30T14:05:00Z");

  it("names the file after the kind, the branch and the export's moment", () => {
    // GIVEN
    const kind = "InfraDevice";

    // WHEN
    const fileName = getExportFileName(kind, "main", atDate);

    // THEN
    expect(fileName).toBe("InfraDevice_main_2026-11-30T14-05-00Z.csv");
  });

  it("replaces the slash in a branch name with a hyphen", () => {
    // GIVEN
    const branchName = "feature/x";

    // WHEN
    const fileName = getExportFileName("BuiltinIPPrefix", branchName, atDate);

    // THEN
    expect(fileName).toBe("BuiltinIPPrefix_feature-x_2026-11-30T14-05-00Z.csv");
  });

  it.each(["/", "\\", ":", "*", "?", '"', "<", ">", "|", "\u0001", "\t"])(
    "replaces %j, which file names cannot contain, with a hyphen",
    (character) => {
      // GIVEN
      const branchName = `a${character}b`;

      // WHEN
      const fileName = getExportFileName("InfraDevice", branchName, atDate);

      // THEN
      expect(fileName).toBe("InfraDevice_a-b_2026-11-30T14-05-00Z.csv");
    }
  );

  it("writes the timestamp in UTC when the moment is given with another offset", () => {
    // GIVEN
    const lateEvening = new Date("2026-11-30T23:30:45-05:00");

    // WHEN
    const fileName = getExportFileName("InfraDevice", "main", lateEvening);

    // THEN
    expect(fileName).toBe("InfraDevice_main_2026-12-01T04-30-45Z.csv");
  });
});
