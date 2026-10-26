/** Native pi configuration and child-only organization egress settings. */
import { closeSync, constants, mkdirSync, openSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

const proxyNames = new Set(["HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"]);

export function safeDiagnostic(value: string, env: NodeJS.ProcessEnv = process.env): string {
  let result = value.replace(/(https?:\/\/)[^/\s@]+@/gi, "$1***@");
  for (const name of ["EYOT_PROVIDER_API_KEY", "EYOT_PROXY_TOKEN"]) {
    const secret = env[name];
    if (secret) result = result.split(secret).join("***");
  }
  const credentials = JSON.parse(env.EYOT_CAPABILITY_CREDENTIALS || '{}');
  for (const secret of Object.values(credentials)) {
    if (typeof secret === 'string' && secret) result = result.split(secret).join('***');
  }
  return result;
}

export function buildPiEnvironment(source: NodeJS.ProcessEnv): NodeJS.ProcessEnv {
  const environment = { ...source };
  for (const key of Object.keys(environment)) {
    const upper = key.toUpperCase();
    if (proxyNames.has(upper) || upper === "EYOT_API_TOKEN" || upper === "NODE_USE_ENV_PROXY" || upper === "NODE_TLS_REJECT_UNAUTHORIZED"
        || upper === "NODE_OPTIONS" || upper === "NODE_EXTRA_CA_CERTS"
        || (/(?:API_KEY|AUTH_TOKEN|ACCESS_TOKEN|SECRET|PASSWORD)$/.test(upper)
            && key !== "EYOT_PROVIDER_API_KEY")) {
      delete environment[key];
    }
    if (["OPENAI_BASE_URL", "ANTHROPIC_BASE_URL", "PI_BASE_URL"].includes(upper)) delete environment[key];
  }
  const proxies = JSON.parse(source.EYOT_PI_PROXY_JSON || "{}") as Record<string, unknown>;
  for (const name of proxyNames) {
    const value = proxies[name];
    if (typeof value !== "string") {
      environment[name] = "";
      continue;
    }
    if (name !== "NO_PROXY" && value) {
      const url = new URL(value);
      if (!["http:", "https:"].includes(url.protocol)) throw new Error("proxy_protocol_invalid");
    }
    environment[name] = value;
  }
  environment.HTTP_PROXY ||= environment.ALL_PROXY || "";
  environment.HTTPS_PROXY ||= environment.ALL_PROXY || "";
  // Also prevents a persisted pi setting from filling in an ambient proxy.
  environment.NODE_USE_ENV_PROXY = "1";
  if (source.EYOT_PI_VERIFY_SSL === "false") environment.NODE_TLS_REJECT_UNAUTHORIZED = "0";
  return environment;
}

export function sanitizeEvent(value: unknown, environment: NodeJS.ProcessEnv): unknown {
  if (typeof value === "string") return safeDiagnostic(value, environment);
  if (Array.isArray(value)) return value.map(item => sanitizeEvent(item, environment));
  if (value && typeof value === "object") {
    return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, sanitizeEvent(item, environment)]));
  }
  return value;
}

export function materializeProvider(environment: NodeJS.ProcessEnv): void {
  if (!environment.EYOT_PI_MODELS_JSON || !environment.EYOT_PROVIDER_API_KEY) {
    throw new Error("organization_provider_unconfigured");
  }
  const configuration = JSON.parse(environment.EYOT_PI_MODELS_JSON) as {
    providers?: Record<string, { apiKey?: string; models?: Array<{ id: string }> }>;
  };
  const provider = configuration.providers?.[environment.PI_PROVIDER || ""];
  if (!provider || provider.apiKey !== "$EYOT_PROVIDER_API_KEY"
      || !provider.models?.some(model => model.id === environment.PI_MODEL)) {
    throw new Error("organization_provider_configuration_invalid");
  }
  const directory = environment.PI_CODING_AGENT_DIR || join(environment.HOME || homedir(), ".pi", "agent");
  mkdirSync(directory, { recursive: true, mode: 0o700 });
  const descriptor = openSync(join(directory, "models.json"),
    constants.O_WRONLY | constants.O_CREAT | constants.O_TRUNC | constants.O_NOFOLLOW, 0o600);
  try {
    writeFileSync(descriptor, JSON.stringify(configuration));
  } finally {
    closeSync(descriptor);
  }
}
