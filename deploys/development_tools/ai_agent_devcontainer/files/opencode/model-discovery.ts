import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";

type Request = {
  available: string[];
  kind: string;
  complex: boolean;
  deny?: string[];
  model?: string;
  provider?: string;
};

type Candidate = {
  model: string;
  n: number;
  distinct_issues: number;
  success_rate: number;
  wilson_lb: number;
  cost_tier: "free" | "paid";
};

type Cluster = Omit<Candidate, "model"> & {
  agent: string;
  kind: string;
  recommended: string;
  models: Candidate[];
};

export function readCache(
  env = process.env,
  run: (
    command: string,
    args: string[],
    options: {
      env: NodeJS.ProcessEnv;
      encoding: "utf8";
      timeout: number;
      stdio: "pipe";
    },
  ) => string = execFileSync,
) {
  const { BACLUC_AGENT_GITHUB_TOKEN, ...child } = env;
  if (BACLUC_AGENT_GITHUB_TOKEN) child.GH_TOKEN = BACLUC_AGENT_GITHUB_TOKEN;
  try {
    return run(
      "gh",
      [
        "api",
        "--hostname",
        "github.com",
        "repos/bacluc-agent/agent-todo/issues/559",
        "--jq",
        ".body",
      ],
      { env: child, encoding: "utf8", timeout: 10000, stdio: "pipe" },
    );
  } catch {
    return undefined;
  }
}

function modelId(id: string) {
  return (
    typeof id === "string" && /^[\w.-]+\/[\w.:+-]+(?:\/[\w.:+-]+)*$/.test(id)
  );
}

function validRow(row: Candidate) {
  return (
    row &&
    modelId(row.model) &&
    Number.isSafeInteger(row.n) &&
    Number.isSafeInteger(row.distinct_issues) &&
    row.distinct_issues > 0 &&
    row.distinct_issues <= row.n &&
    Number.isFinite(row.wilson_lb) &&
    Number.isFinite(row.success_rate) &&
    row.wilson_lb >= 0 &&
    row.wilson_lb <= row.success_rate &&
    row.success_rate <= 1 &&
    (row.cost_tier === "free" || row.cost_tier === "paid")
  );
}

function validCluster([key, c]: [string, Cluster]) {
  if (
    !c ||
    typeof c.agent !== "string" ||
    typeof c.kind !== "string" ||
    key !== `${c.agent}:${c.kind}` ||
    !/^(?:[\w-]+|\*):(?:[\w-]+|\*)$/.test(key) ||
    !Array.isArray(c.models) ||
    !c.models.every(validRow)
  )
    return false;
  const best = c.models.find((row) => row.model === c.recommended);
  return (
    best &&
    new Set(c.models.map((row) => row.model)).size === c.models.length &&
    best.n === c.n &&
    best.distinct_issues === c.distinct_issues &&
    best.success_rate === c.success_rate &&
    best.wilson_lb === c.wilson_lb &&
    best.cost_tier === c.cost_tier
  );
}

function parseCache(
  body: string | undefined,
  now: number,
): Record<string, Cluster> {
  if (!body) return {};
  try {
    const { version, generated_at, window_days, clusters } = JSON.parse(body);
    if (
      version !== 1 ||
      !Number.isSafeInteger(window_days) ||
      window_days <= 0 ||
      typeof generated_at !== "string" ||
      !clusters ||
      typeof clusters !== "object" ||
      Array.isArray(clusters) ||
      !Object.entries<Cluster>(clusters).every(validCluster)
    )
      return {};
    const generated = Date.parse(generated_at);
    if (
      !Number.isFinite(generated) ||
      new Date(generated).toISOString() !==
        generated_at.replace(/(\d\d:\d\d:\d\d)Z$/, "$1.000Z") ||
      generated > now ||
      now - generated > 30 * 86400000
    )
      return {};
    return clusters;
  } catch {
    return {};
  }
}

function free(model: string) {
  return /(?:\/big-pickle|[-:]free)$/i.test(model);
}

export function selectModel(request: Request, body?: string, now = Date.now()) {
  const clusters = parseCache(body, now);
  const knownFree = new Set(
    Object.values(clusters).flatMap((c) =>
      c.models
        .filter((row) => row.cost_tier === "free")
        .map((row) => row.model),
    ),
  );
  const allowed = request.available.filter(
    (id) =>
      modelId(id) &&
      !request.deny?.includes(id) &&
      (!request.complex ||
        (!knownFree.has(id) &&
          !free(id) &&
          !/\/(nemotron-|muse-spark-)/i.test(id))),
  );
  if (request.model && allowed.includes(request.model)) return request.model;
  const provider = allowed.filter(
    (id) => id.split("/")[0] === request.provider,
  );
  const pool = provider.length ? provider : allowed;
  for (const key of [`coordinator:${request.kind}`, "coordinator:*", "*:*"]) {
    const rows = clusters[key]?.models.filter(
      (row) =>
        pool.includes(row.model) &&
        row.n >= 5 &&
        row.distinct_issues >= 3 &&
        row.wilson_lb >= 0.5,
    );
    if (!rows?.length) continue;
    const first = rows[0];
    const bestFree = rows.find(
      (row) => knownFree.has(row.model) || free(row.model),
    );
    if (!bestFree || (first !== bestFree && !first.model.startsWith("openai/")))
      return first.model;
    const stronger = rows.find(
      (row) =>
        row.model.startsWith("openai/") &&
        !knownFree.has(row.model) &&
        !free(row.model) &&
        row.wilson_lb > bestFree.wilson_lb &&
        row.success_rate > bestFree.success_rate,
    );
    return (stronger ?? bestFree).model;
  }
  return pool[0];
}

if (import.meta.main) {
  const request = JSON.parse(readFileSync(0, "utf8"));
  const model = selectModel(request, readCache());
  if (model) console.log(`CARRIERS: coordinator: ${model}`);
  else process.exitCode = 1;
}
