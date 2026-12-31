import {
  evidence,
  readCache,
} from "../deploys/development_tools/ai_agent_devcontainer/files/opencode/model-discovery.ts";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, mkdirSync, writeFileSync, chmodSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";

const helper =
  "deploys/development_tools/ai_agent_devcontainer/files/opencode/model-discovery.ts";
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

test("reads the configured issue with child-scoped authentication", () => {
  for (const env of [
    {},
    { GH_TOKEN: "existing" },
    { GH_TOKEN: "existing", BACLUC_AGENT_GITHUB_TOKEN: "scoped" },
  ]) {
    const before = { ...env };
    let invocation;
    const body = readCache(env, (command, args, options) => {
      assert.equal(options.env.BACLUC_AGENT_GITHUB_TOKEN, undefined);
      assert.equal(options.stdio, "pipe");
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

test("resolves cache issue from CLI, environment, title lookup, or default", () => {
  const calls: string[][] = [];
  const run = (_command: string, args: string[]) => {
    calls.push(args);
    return args[0] === "issue" ? "612\n" : cache();
  };
  assert.equal(
    readCache({ MODEL_TASK_CLUSTERS_CACHE_ISSUE: "611" }, run, [
      "--issue",
      "610",
    ]),
    cache(),
  );
  assert.match(calls[0].join(" "), /issues\/610/);
  calls.length = 0;
  readCache({ MODEL_TASK_CLUSTERS_CACHE_ISSUE: "611" }, run, []);
  assert.match(calls[0].join(" "), /issues\/611/);
  calls.length = 0;
  readCache({}, run, []);
  assert.deepEqual(calls[0], [
    "issue",
    "list",
    "-R",
    "bacluc-agent/agent-todo",
    "--state",
    "open",
    "--search",
    'in:title "model-task-clusters cache"',
    "--json",
    "number",
    "--jq",
    ".[0].number",
  ]);
  assert.match(calls[1].join(" "), /issues\/612/);
  calls.length = 0;
  readCache(
    {},
    (_command, args) => {
      calls.push(args);
      if (args[0] === "issue") throw Error("lookup unavailable");
      return cache();
    },
    [],
  );
  assert.match(calls[1].join(" "), /issues\/559/);
});

test("cache accepts catalog IDs with tildes and multiple path segments", () => {
  const row = { ...paid, model: "openrouter/~moonshotai/kimi-pro-latest:tee" };
  const data = evidence(cache(cluster("coordinator:infra", row)), {}, now);
  assert.deepEqual(data?.clusters["coordinator:infra"].models, [
    { ...row, available: null, denied: null, free: false },
  ]);
});

test("API errors, missing, malformed and incompatible data yield no evidence", () => {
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
    assert.equal(evidence(body, {}, now), undefined);
  }
});

test("strict UTC dates, 30 days inclusive, no future dates", () => {
  const at = (age: number) =>
    evidence(
      cache(undefined, { generated_at: new Date(now - age).toISOString() }),
      {},
      now,
    );
  assert.notEqual(at(30 * 86400000), undefined);
  assert.equal(at(30 * 86400000 + 1), undefined);
  assert.equal(at(-1), undefined);
  for (const generated_at of [
    "2026-05-31",
    "2026-05-31T24:00:00Z",
    "bad",
    null,
  ])
    assert.equal(
      evidence(cache(undefined, { generated_at }), {}, now),
      undefined,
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
    { model: "openrouter//model" },
    { model: "openrouter/model\nother/model" },
    { model: free.model },
  ]) {
    const body = cache(
      cluster("coordinator:infra", free, {
        ...paid,
        ...invalid,
      } as typeof paid),
    );
    assert.equal(evidence(body, {}, now), undefined);
  }
});

test("emits every cluster verbatim with facts-only enrichment", () => {
  assert.deepEqual(
    evidence(
      cache({
        ...cluster("coordinator:infra", free, paid),
        ...cluster("*:*", paid),
      }),
      {},
      now,
    ),
    {
      generated_at: new Date(now).toISOString(),
      age_days: 0,
      window_days: 90,
      clusters: {
        "coordinator:infra": {
          agent: "coordinator",
          kind: "infra",
          recommended: free.model,
          n: 5,
          distinct_issues: 3,
          success_rate: 0.8,
          wilson_lb: 0.5,
          cost_tier: "free",
          models: [
            { ...free, available: null, denied: null, free: true },
            { ...paid, available: null, denied: null, free: false },
          ],
        },
        "*:*": {
          agent: "*",
          kind: "*",
          recommended: paid.model,
          n: 5,
          distinct_issues: 3,
          success_rate: 1,
          wilson_lb: 0.55,
          cost_tier: "paid",
          models: [{ ...paid, available: null, denied: null, free: false }],
        },
      },
    },
  );
});

function fixture(body: string) {
  const dir = mkdtempSync(join(tmpdir(), "model-discovery-"));
  mkdirSync(join(dir, "bin"));
  writeFileSync(join(dir, "body.json"), body);
  writeFileSync(join(dir, "bin", "gh"), `#!/bin/sh\ncat '${dir}/body.json'\n`);
  chmodSync(join(dir, "bin", "gh"), 0o755);
  return dir;
}

function cli(dir: string, extraEnv: NodeJS.ProcessEnv = {}) {
  return spawnSync(process.execPath, [helper], {
    encoding: "utf8",
    env: {
      PATH: `${join(dir, "bin")}:/usr/bin:/bin`,
      ...extraEnv,
    },
  });
}

test("CLI enriches evidence from RUNNER_TEMP and skips deny-list comments", () => {
  const generated_at = new Date(Date.now() - 2 * 86400000).toISOString();
  const dir = fixture(cache(undefined, { generated_at }));
  mkdirSync(join(dir, "agent-runner", "scripts"), { recursive: true });
  writeFileSync(join(dir, "available-models.txt"), `${free.model}\n`);
  writeFileSync(
    join(dir, "agent-runner", "scripts", "model-deny-list.txt"),
    `# stale header\n\ngpt-5\\.5\n#?${free.model}\n(\n`,
  );
  const result = cli(dir, { RUNNER_TEMP: dir });
  assert.equal(result.status, 0);
  assert.equal(result.stderr, "");
  assert.deepEqual(JSON.parse(result.stdout), {
    generated_at,
    age_days: 2,
    window_days: 90,
    clusters: {
      "coordinator:infra": {
        agent: "coordinator",
        kind: "infra",
        recommended: free.model,
        n: 5,
        distinct_issues: 3,
        success_rate: 0.8,
        wilson_lb: 0.5,
        cost_tier: "free",
        models: [
          { ...free, available: true, denied: false, free: true },
          { ...paid, available: false, denied: true, free: false },
        ],
      },
    },
  });
});

test("CLI reports null availability and denial without RUNNER_TEMP sources", () => {
  const generated_at = new Date(Date.now() - 86400000).toISOString();
  const result = cli(fixture(cache(undefined, { generated_at })));
  assert.equal(result.status, 0);
  assert.equal(result.stderr, "");
  const data = JSON.parse(result.stdout);
  assert.equal(data.generated_at, generated_at);
  assert.equal(data.age_days, 1);
  assert.deepEqual(
    data.clusters["coordinator:infra"].models,
    [free, paid].map((row) => ({
      ...row,
      available: null,
      denied: null,
      free: row === free,
    })),
  );
});

test("CLI fails silently without gh", () => {
  const result = spawnSync(process.execPath, [helper], {
    encoding: "utf8",
    env: { PATH: "" },
  });
  assert.equal(result.status, 1);
  assert.equal(result.stdout, "");
  assert.equal(result.stderr, "");
});

test("CLI fails silently when gh prints a rejected body", () => {
  const result = cli(fixture("{"));
  assert.equal(result.status, 1);
  assert.equal(result.stdout, "");
  assert.equal(result.stderr, "");
});
