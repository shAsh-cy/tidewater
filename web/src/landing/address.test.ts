import { describe, expect, it } from "vitest";
import { oldAddress } from "./address";

describe("an address from the time when the explorer was the only page", () => {
  it("leads to the same view, with everything that was in it", () => {
    expect(oldAddress({ search: "", hash: "#/matrix" })).toBe("/explore/#/matrix");
    expect(oldAddress({ search: "?a=1", hash: "#/cost?b=2" })).toBe("/explore/?a=1#/cost?b=2");
  });

  it("is not a place on the landing page", () => {
    expect(oldAddress({ search: "", hash: "" })).toBeNull();
    expect(oldAddress({ search: "?fps", hash: "#findings" })).toBeNull();
  });
});
