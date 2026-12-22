import { describe, expect, it } from "vitest";
import { addressOf, oldAddress, placeAt, reportAt, type Place } from "./address";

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
    ["/explore/", { view: "timelapse", scenario: null, cell: null, report: null }],
    [
      "/explore/?scenario=merge-pressure",
      { view: "timelapse", scenario: "merge-pressure", cell: null, report: null },
    ],
    ["/explore/matrix/", { view: "matrix", scenario: null, cell: null, report: null }],
    [
      "/explore/matrix/?run=zamboni/merge-pressure/engine",
      { view: "matrix", scenario: null, cell: run, report: null },
    ],
    [
      "/explore/cost/?report=/live/report.json&at=2026-12-22T19%3A36%3A00Z&commit=70f8735",
      {
        view: "cost",
        scenario: null,
        cell: null,
        report: "report=/live/report.json&at=2026-12-22T19%3A36%3A00Z&commit=70f8735",
      },
    ],
    ["/explore/bugs/", { view: "bugs", scenario: null, cell: null, report: null }],
  ];

  it.each(places)("is %s and leads back to it", (address, place) => {
    expect(addressOf(place)).toBe(address);
    const { pathname, search } = new URL(address, "http://localhost");
    expect(placeAt({ pathname, search })).toEqual(place);
  });

  it("says only what the view shows", () => {
    expect(addressOf({ view: "cost", scenario: "merge-pressure", cell: run, report: null })).toBe(
      "/explore/cost/",
    );
  });

  it("is the same when it names the file of the page", () => {
    expect(placeAt({ pathname: "/explore/matrix/index.html", search: "" }).view).toBe("matrix");
  });

  it("opens nothing for a run it cannot read", () => {
    expect(placeAt({ pathname: "/explore/matrix/", search: "?run=zamboni" }).cell).toBeNull();
  });
});

describe("a report that an address names", () => {
  const at = (query: string, origin = "http://127.0.0.1:4000") =>
    reportAt(new URL(`${origin}/explore/?${query}`));

  it("is on this site, with its time and commit", () => {
    expect(at("report=/live/report.json&at=2026-12-22T20:36:00%2B01:00&commit=70f8735")).toMatchObject({
      path: "/live/report.json",
      live: true,
      at: "2026-12-22 19:36 UTC",
      commit: "70f8735",
    });
    expect(at("scenario=merge-pressure")).toBeNull();
  });

  it("is never fetched from another site", () => {
    for (const other of [
      "https://example.org/r.json",
      "//example.org/r.json",
      "/.//example.org/r.json",
      "/\\example.org/r.json",
      "http://127.0.0.1:4000//example.org/r.json",
      "data:application/json,{}",
    ])
      expect(at(`report=${encodeURIComponent(other)}`)?.path, other).toBeNull();
  });

  it("is a live run only on a page that this machine serves", () => {
    expect(at("report=/r.json", "https://example.org")?.live).toBe(false);
    expect(at("report=/r.json", "http://localhost:4000")?.live).toBe(true);
  });

  it("is no live run when it is the published evidence", () => {
    for (const path of [
      "/evidence/matrix.json",
      "/live/../evidence/matrix.json",
      "/%65vidence/matrix.json",
      "/%",
    ])
      expect(at(`report=${encodeURIComponent(path)}`), path).toMatchObject({ live: false });
  });

  it("states only a whole ISO time", () => {
    for (const time of ["5", "2026", "2026-12-22", "2026-12-22T19:36:00", "2026-13-40T19:36:00Z"])
      expect(at(`report=/r.json&at=${time}`)?.at, time).toBeNull();
    expect(at("report=/r.json&at=2026-12-22T19:36:00.123Z")?.at).toBe("2026-12-22 19:36 UTC");
  });

  it("states no time and no commit that cannot be one", () => {
    expect(at("report=/r.json&at=soon&commit=the-published-one")).toMatchObject({ at: null, commit: null });
  });
});
