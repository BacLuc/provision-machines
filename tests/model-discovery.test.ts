import {
  selectModel,
  readCache,
} from "../deploys/development_tools/ai_agent_devcontainer/files/opencode/model-discovery.ts";
import assert from "node:assert/strict";
import { test } from "node:test";

const now = Date.parse("2026-06-01T00:00:00Z");
const free = {
  model: "opencode/big-pickle",
  n: 5,
  distinct_issues: 3,
  success_rate: 0.8,
  wilson_lb: 0.5,
  cost_tier: "free",
};
const paid = {
  ...free,
  model: "openai/gpt-5.5",
  success_rate: 1,
  wilson_lb: 0.55,
  cost_tier: "paid",
};
const fallback = "other/default";
const request = {
  available: [fallback, free.model, paid.model],
  kind: "infra",
  complex: false,
};

function cluster(key: string, ...models: (typeof free)[]) {
  const [agent, kind] = key.split(":");
  const { model, ...metrics } = models[0];
  return { [key]: { agent, kind, recommended: model, ...metrics, models } };
}

function cache(
  clusters = cluster("coordinator:infra", free, paid),
  fields = {},
) {
  return JSON.stringify({
    version: 1,
    generated_at: new Date(now).toISOString(),
    window_days: 90,
    clusters,
    ...fields,
  });
}

test("reads only #559 with child-scoped authentication or existing gh credentials", () => {
  for (const env of [
    {},
    { GH_TOKEN: "existing" },
    { GH_TOKEN: "existing", BACLUC_AGENT_GITHUB_TOKEN: "scoped" },
  ]) {
    const before = { ...env };
    let invocation;
    const body = readCache(env, (command, args, options) => {
      invocation = [command, args, options.env.GH_TOKEN];
      return cache();
    });
    assert.deepEqual(invocation, [
      "gh",
      [
        "api",
        "--hostname",
        "github.com",
        "repos/bacluc-agent/agent-todo/issues/559",
        "--jq",
        ".body",
      ],
      env.BACLUC_AGENT_GITHUB_TOKEN || env.GH_TOKEN,
    ]);
    assert.equal(body, cache());
    assert.deepEqual(env, before);
  }
});

test("API errors, missing, malformed and incompatible data preserve policy order", () => {
  const failed = readCache({}, () => {
    throw Error("private diagnostics");
  });
  for (const body of [
    failed,
    undefined,
    "",
    "null",
    "{",
    "```json\n" + cache() + "\n```",
    cache(undefined, { version: "1" }),
    cache(undefined, { window_days: 0 }),
    cache(undefined, { clusters: [] }),
    cache({
      "coordinator:infra": {
        ...cluster("coordinator:test", free)["coordinator:test"],
      },
    }),
  ]) {
    assert.equal(selectModel(request, body, now), fallback);
  }
});

test("strict UTC dates, 30 days inclusive, no future dates", () => {
  const at = (age: number) =>
    selectModel(
      request,
      cache(undefined, { generated_at: new Date(now - age).toISOString() }),
      now,
    );
  assert.equal(at(30 * 86400000), paid.model);
  assert.equal(at(30 * 86400000 + 1), fallback);
  assert.equal(at(-1), fallback);
  for (const generated_at of [
    "2026-05-31",
    "2026-05-31T24:00:00Z",
    "bad",
    null,
  ])
    assert.equal(
      selectModel(request, cache(undefined, { generated_at }), now),
      fallback,
    );
});

test("rejects malformed evidence even after a valid row", () => {
  for (const invalid of [
    { n: "5" },
    { n: 5.5 },
    { distinct_issues: 6 },
    { success_rate: 1.1 },
    { wilson_lb: -1 },
    { cost_tier: "unknown" },
    { model: "bad" },
    { model: free.model },
  ]) {
    const body = cache(
      cluster("coordinator:infra", free, {
        ...paid,
        ...invalid,
      } as typeof paid),
    );
    assert.equal(selectModel(request, body, now), fallback);
  }
});

test("exact, agent wildcard then global; skip ineligible and unrelated clusters", () => {
  const clusters = {
    ...cluster("*:*", paid),
    ...cluster("coordinator:*", free),
    ...cluster("coordinator:infra", paid),
  };
  assert.equal(selectModel(request, cache(clusters), now), paid.model);
  assert.equal(
    selectModel({ ...request, kind: "test" }, cache(clusters), now),
    free.model,
  );
  for (const field of [
    { n: 4 },
    { distinct_issues: 2 },
    { wilson_lb: 0.499 },
  ]) {
    const body = cache({
      ...clusters,
      ...cluster("coordinator:*", { ...free, ...field }),
    });
    assert.equal(
      selectModel({ ...request, kind: "test" }, body, now),
      paid.model,
    );
  }
  assert.equal(
    selectModel(request, cache(cluster("builder:infra", paid)), now),
    fallback,
  );
});

test("only strict dual improvement promotes OpenAI over free, independent of row order", () => {
  for (const candidate of [
    paid,
    { ...paid, success_rate: free.success_rate },
    { ...paid, wilson_lb: free.wilson_lb },
    { ...paid, success_rate: 0.7 },
  ]) {
    for (const rows of [
      [candidate, free],
      [free, candidate],
    ])
      assert.equal(
        selectModel(request, cache(cluster("coordinator:infra", ...rows)), now),
        candidate === paid ? paid.model : free.model,
      );
  }
  const other = { ...paid, model: fallback };
  assert.equal(
    selectModel(request, cache(cluster("coordinator:infra", other, paid)), now),
    fallback,
  );
});

test("exact and provider overrides respect availability, deny and complexity", () => {
  const choose = (changes: Partial<Parameters<typeof selectModel>[0]>) =>
    selectModel({ ...request, ...changes }, cache(), now);
  assert.equal(choose({ model: free.model, provider: "openai" }), free.model);
  assert.equal(choose({ provider: "opencode" }), free.model);
  assert.equal(
    choose({ model: "missing/model", provider: "missing" }),
    paid.model,
  );
  assert.equal(choose({ deny: [paid.model], model: paid.model }), free.model);
  assert.equal(choose({ available: [fallback, free.model] }), free.model);
  assert.equal(choose({ complex: true, model: free.model }), paid.model);
  assert.equal(
    choose({
      complex: true,
      available: [
        "x/nemotron-a",
        "x/muse-spark-b",
        "x/mimo-v2.5-free",
        "x/ling-3.0-flash-fin-free",
        "x/foo:free",
        free.model,
      ],
    }),
    undefined,
  );
  assert.equal(choose({ available: [] }), undefined);
});
