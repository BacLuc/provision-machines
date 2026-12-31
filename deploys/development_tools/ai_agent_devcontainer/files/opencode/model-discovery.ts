import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";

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

type Envelope = {
  generated_at: string;
  window_days: number;
  clusters: Record<string, Cluster>;
};

type EvidenceRow = Candidate & {
  available: boolean | null;
  denied: boolean | null;
  free: boolean;
};

type Evidence = {
  generated_at: string;
  age_days: number;
  window_days: number;
  clusters: Record<string, Omit<Cluster, "models"> & { models: EvidenceRow[] }>;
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
  args = process.argv.slice(2),
) {
  const { BACLUC_AGENT_GITHUB_TOKEN, ...child } = env;
  if (BACLUC_AGENT_GITHUB_TOKEN) child.GH_TOKEN = BACLUC_AGENT_GITHUB_TOKEN;
  const issue = issueNumber(args, env, run);
  try {
    return run(
      "gh",
      [
        "api",
        "--hostname",
        "github.com",
        `repos/bacluc-agent/agent-todo/issues/${issue}`,
        "--jq",
        ".body",
      ],
      { env: child, encoding: "utf8", timeout: 10000, stdio: "pipe" },
    );
  } catch {
    return undefined;
  }
}

function positiveIssue(value: unknown) {
  return typeof value === "string" && /^[1-9]\d*$/.test(value)
    ? value
    : undefined;
}

function issueNumber(
  args: string[],
  env: NodeJS.ProcessEnv,
  run: (
    command: string,
    args: string[],
    options: {
      env: NodeJS.ProcessEnv;
      encoding: "utf8";
      timeout: number;
      stdio: "pipe";
    },
  ) => string,
) {
  const flag = args.findIndex((arg) => arg === "--issue");
  const cli = flag >= 0 ? positiveIssue(args[flag + 1]) : undefined;
  if (cli) return cli;
  const configured = positiveIssue(env.MODEL_TASK_CLUSTERS_CACHE_ISSUE);
  if (configured) return configured;
  try {
    const found = run(
      "gh",
      [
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
      ],
      { env, encoding: "utf8", timeout: 10000, stdio: "pipe" },
    ).trim();
    return positiveIssue(found) || "559";
  } catch {
    return "559";
  }
}

function modelId(id: unknown) {
  return (
    typeof id === "string" && /^[\w.-]+\/[\w.:+~-]+(?:\/[\w.:+~-]+)*$/.test(id)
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
): Envelope | undefined {
  if (!body) return undefined;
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
      return undefined;
    const generated = Date.parse(generated_at);
    if (
      !Number.isFinite(generated) ||
      new Date(generated).toISOString() !==
        generated_at.replace(/(\d\d:\d\d:\d\d)Z$/, "$1.000Z") ||
      generated > now ||
      now - generated > 30 * 86400000
    )
      return undefined;
    return { generated_at, window_days, clusters };
  } catch {
    return undefined;
  }
}

function free(model: string) {
  return /(?:\/big-pickle|[-:]free)$/i.test(model);
}

function isFree(row: Candidate) {
  return row.cost_tier === "free" || free(row.model);
}

function readLines(path: string) {
  try {
    return readFileSync(path, "utf8").split("\n");
  } catch {
    return undefined;
  }
}

function matchesDeny(model: string, patterns?: string[]) {
  if (!patterns) return null;
  for (const pattern of patterns) {
    try {
      if (new RegExp(pattern).test(model)) return true;
    } catch {}
  }
  return false;
}

export function evidence(
  body: string | undefined,
  env: NodeJS.ProcessEnv = process.env,
  now = Date.now(),
): Evidence | undefined {
  const envelope = parseCache(body, now);
  if (!envelope) return undefined;
  const availableLines = readLines(`${env.RUNNER_TEMP}/available-models.txt`);
  const allow = availableLines && new Set(availableLines);
  const denyLines = readLines(
    `${env.RUNNER_TEMP}/agent-runner/scripts/model-deny-list.txt`,
  );
  const patterns = denyLines?.filter((line) => !/^\s*(#|$)/.test(line));
  return {
    generated_at: envelope.generated_at,
    age_days: Math.round((now - Date.parse(envelope.generated_at)) / 86400000),
    window_days: envelope.window_days,
    clusters: Object.fromEntries(
      Object.entries(envelope.clusters).map(([key, c]) => [
        key,
        {
          ...c,
          models: c.models.map((row) => ({
            ...row,
            available: allow ? allow.has(row.model) : null,
            denied: matchesDeny(row.model, patterns),
            free: isFree(row),
          })),
        },
      ]),
    ),
  };
}

if (import.meta.main) {
  let data;
  try {
    data = evidence(readCache());
  } catch {}
  if (data) console.log(JSON.stringify(data));
  else process.exitCode = 1;
}
