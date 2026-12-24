import { describe, expect, test } from "vitest";

import {
  CONTACT_LINK,
  ENDED_MESSAGE,
  generateEndedEvaluation,
  generateLicenseInfo,
} from "../../../../../tests/fake/license";
import { readLicense } from "./read-license";

const NO_BANNER = { audience: "none", message: null, link: null };

describe("readLicense", () => {
  test.each([
    { case: "the license the Community edition returns", license: generateLicenseInfo() },
    { case: "an ended evaluation", license: generateEndedEvaluation() },
  ])("reads $case as it is", ({ license }) => {
    expect(readLicense(license)).toEqual(license);
  });

  test.each([
    { case: "a missing license", value: undefined },
    { case: "a null license", value: null },
    { case: "a text", value: "valid" },
    { case: "an object without a status", value: { label: "Evaluation" } },
    { case: "an object with a status that is not a text", value: { status: 1 } },
  ])("returns no license for $case", ({ value }) => {
    expect(readLicense(value)).toBeNull();
  });

  test("reads a status this build does not know as unknown", () => {
    expect(readLicense({ ...generateEndedEvaluation(), status: "suspended" })?.status).toBe(
      "unknown"
    );
  });

  test("reads the missing fields of an object with a status as absent", () => {
    expect(readLicense({ status: "valid" })).toEqual({
      status: "valid",
      kind: null,
      label: null,
      starts_at: null,
      ends_at: null,
      banner: NO_BANNER,
    });
  });

  test("reads fields that do not match the contract as absent", () => {
    // GIVEN
    const value = {
      status: "invalid",
      kind: 3,
      label: "  ",
      starts_at: "not a date",
      ends_at: 1_767_173_400_000,
      banner: { audience: "all_users", message: ["text"], link: "https://example.com" },
    };

    // WHEN
    const license = readLicense(value);

    // THEN
    expect(license).toEqual({
      status: "invalid",
      kind: null,
      label: null,
      starts_at: null,
      ends_at: null,
      banner: { audience: "all_users", message: null, link: null },
    });
  });

  test.each([
    { case: "a missing banner", banner: undefined },
    { case: "a banner that is not an object", banner: "all_users" },
    {
      case: "an audience this build does not know",
      banner: { audience: "administrators", message: ENDED_MESSAGE, link: CONTACT_LINK },
    },
  ])("asks for no banner for $case", ({ banner }) => {
    expect(readLicense({ ...generateEndedEvaluation(), banner })?.banner).toEqual(NO_BANNER);
  });

  test.each([
    { case: "a network path", link: { label: "Go", href: "//example.com" } },
    { case: "a backslash in the authority", link: { label: "Go", href: "/\\example.com" } },
    { case: "a tab hiding a network path", link: { label: "Go", href: "/\t/example.com" } },
    { case: "a missing link", link: undefined },
    { case: "a link without a label", link: { href: "https://example.com" } },
    { case: "a link without an address", link: { label: "Contact sales" } },
    {
      case: "a link to a script",
      link: { label: "Contact sales", href: "javascript:alert(1)" },
    },
  ])("keeps the message without a link for $case", ({ link }) => {
    // GIVEN
    const value = {
      ...generateEndedEvaluation(),
      banner: { audience: "all_users", message: ENDED_MESSAGE, link },
    };

    // WHEN
    const license = readLicense(value);

    // THEN
    expect(license?.banner).toEqual({ audience: "all_users", message: ENDED_MESSAGE, link: null });
  });

  test("keeps a mail link", () => {
    // GIVEN
    const link = { label: "sales@example.com", href: "mailto:sales@example.com" };
    const value = {
      ...generateEndedEvaluation(),
      banner: { audience: "all_users", message: ENDED_MESSAGE, link },
    };

    // WHEN
    const license = readLicense(value);

    // THEN
    expect(license?.banner.link).toEqual(link);
  });
});
