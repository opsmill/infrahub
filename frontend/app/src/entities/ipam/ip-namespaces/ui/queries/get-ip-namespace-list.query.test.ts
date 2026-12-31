import { hashKey } from "@tanstack/react-query";
import { describe, expect, test } from "vitest";

import { getIpAddressListInfiniteQueryOptions } from "@/entities/ipam/ip-addresses/ui/queries/get-ip-address-list.query";
import { IP_NAMESPACE_GENERIC } from "@/entities/ipam/ip-namespaces/domain/model/ip-namespace";
import { getIpNamespaceListInfiniteQueryOptions } from "@/entities/ipam/ip-namespaces/ui/queries/get-ip-namespace-list.query";
import { getIpPrefixListInfiniteQueryOptions } from "@/entities/ipam/ip-prefixes/ui/queries/get-ip-prefix-list.query";
import { getObjectsInfiniteQueryOptions } from "@/entities/nodes/object/ui/queries/get-objects.query";

import { generateNodeSchema } from "../../../../../../tests/fake/schema";

const list = { branchName: "main", atDate: null, filters: [], sort: null };

const objectListKey = (kind: string) =>
  getObjectsInfiniteQueryOptions({ ...list, schema: generateNodeSchema({ kind }) }).queryKey;

describe("an IPAM list does not reuse the rows of the object list of the same kind", () => {
  test.each([
    {
      name: "namespaces",
      ipamListKey: getIpNamespaceListInfiniteQueryOptions(list).queryKey,
      kind: IP_NAMESPACE_GENERIC,
    },
    {
      name: "addresses",
      ipamListKey: getIpAddressListInfiniteQueryOptions({
        ...list,
        schema: generateNodeSchema({ kind: "IpamIPAddress" }),
      }).queryKey,
      kind: "IpamIPAddress",
    },
    {
      name: "prefixes",
      ipamListKey: getIpPrefixListInfiniteQueryOptions({
        ...list,
        schema: generateNodeSchema({ kind: "IpamIPPrefix" }),
      }).queryKey,
      kind: "IpamIPPrefix",
    },
  ])("$name", ({ ipamListKey, kind }) => {
    expect(hashKey(ipamListKey)).not.toBe(hashKey(objectListKey(kind)));
  });
});
