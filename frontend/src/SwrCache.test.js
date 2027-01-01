import { beforeEach, describe, expect, it } from "vitest";
import {
  clearSwrCache,
  getSwrData,
  invalidateSwrPath,
  makeSwrScope,
  prefetchSwr,
  setSwrData,
} from "./swrCache.js";

describe("swrCache multi-user isolation", () => {
  beforeEach(() => {
    clearSwrCache();
  });

  it("isolates cached entries strictly by user and session mode", () => {
    const aliceScope = makeSwrScope({ id: "alice" }, "cookie");
    const bobScope = makeSwrScope({ id: "bob" }, "cookie");
    const aliceTabScope = makeSwrScope({ id: "alice" }, "tab_header");

    setSwrData(aliceScope, "/api/dashboard/student", { owner: "alice" });
    expect(getSwrData(aliceScope, "/api/dashboard/student")).toEqual({ owner: "alice" });
    expect(getSwrData(bobScope, "/api/dashboard/student")).toBeNull();
    expect(getSwrData(aliceTabScope, "/api/dashboard/student")).toBeNull();
  });

  it("clears everything on logout/switch and blocks stale in-flight prefetch writes", async () => {
    const aliceScope = makeSwrScope({ id: "alice" }, "cookie");
    let resolveFetch;
    const inflight = prefetchSwr(
      aliceScope,
      "/api/submissions",
      () => new Promise((resolve) => { resolveFetch = resolve; })
    );
    await Promise.resolve();

    // User logs out or switches before the request finishes.
    clearSwrCache();
    resolveFetch({ items: ["alice-private-submission"] });
    await inflight;

    expect(getSwrData(aliceScope, "/api/submissions")).toBeNull();
  });

  it("invalidates matching path prefixes cleanly without affecting other entries", () => {
    const scope = makeSwrScope({ id: "admin" }, "cookie");
    setSwrData(scope, "/api/contests", { items: [1] });
    setSwrData(scope, "/api/leaderboard", { items: [2] });

    invalidateSwrPath(scope, "/api/contests");
    expect(getSwrData(scope, "/api/contests")).toBeNull();
    expect(getSwrData(scope, "/api/leaderboard")).toEqual({ items: [2] });
  });
});
