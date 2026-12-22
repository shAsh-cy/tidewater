import { describe, expect, it } from "vitest";
import { addressOf, oldAddress, placeAt, type Place } from "./address";

describe("an address with the view after the #", () => {
  it("leads to the page of the view, with its parameters", () => {
    expect(oldAddress({ search: "", hash: "#/matrix" })).toBe("/explore/matrix/");
    expect(oldAddress({ search: "", hash: "#/teeth" })).toBe("/explore/bugs/");
    expect(oldAddress({ search: "?a=1", hash: "#/cost?b=2" })).toBe("/explore/cost/?a=1&b=2");
    expect(oldAddress({ search: "", hash: "#/nothing" })).toBe("/explore/");
  });

  it("is not a place on the landing page", () => {
    expect(oldAddress({ search: "", hash: "" })).toBeNull();
    expect(oldAddress({ search: "?fps", hash: "#findings" })).toBeNull();
  });
});

describe("the address of a place", () => {
  const run = { engine: "zamboni", scenario: "merge-pressure", tier: "engine" };
  const places: readonly (readonly [string, Place])[] = [
    ["/explore/", { view: "timelapse", scenario: null, cell: null }],
    ["/explore/?scenario=merge-pressure", { view: "timelapse", scenario: "merge-pressure", cell: null }],
    ["/explore/matrix/", { view: "matrix", scenario: null, cell: null }],
    ["/explore/matrix/?run=zamboni/merge-pressure/engine", { view: "matrix", scenario: null, cell: run }],
    ["/explore/bugs/", { view: "bugs", scenario: null, cell: null }],
  ];

  it.each(places)("is %s and leads back to it", (address, place) => {
    expect(addressOf(place)).toBe(address);
    const { pathname, search } = new URL(address, "http://localhost");
    expect(placeAt({ pathname, search })).toEqual(place);
  });

  it("says only what the view shows", () => {
    expect(addressOf({ view: "cost", scenario: "merge-pressure", cell: run })).toBe("/explore/cost/");
  });

  it("opens nothing for a run it cannot read", () => {
    expect(placeAt({ pathname: "/explore/matrix/", search: "?run=zamboni" }).cell).toBeNull();
  });
});
