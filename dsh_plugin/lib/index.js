/**
 * Host companion for the self-contained OpenOntology Builder DSH plugin.
 *
 * Cross-platform (Windows / macOS / Linux), zero third-party npm dependencies:
 * 1. Registers the bundled `ontology-builder` skill via `ctx.skills`.
 * 2. Supervises the bundled Python `open-ontology-builder` MCP + Console engine
 *    using `uv` (preferred), Python >= 3.11 venv, or git checkout dev mode.
 */

import { spawn, spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const name = "openontology-builder";

const DEFAULT_HOST = "127.0.0.1";
const DEFAULT_PORT = 8765;
const STARTUP_TIMEOUT_MS = 90_000;
const HEALTH_POLL_INTERVAL_MS = 300;
const PIP_INSTALL_TIMEOUT_MS = 180_000;

/**
 * Parse SKILL.md YAML frontmatter and Markdown body (CRLF & LF safe).
 * @param {string} rawText
 */
export function parseSkillMarkdown(rawText) {
  const normalized = String(rawText ?? "").replace(/^\uFEFF/, "").replace(/\r\n/g, "\n");
  const fmMatch = /^---\n([\s\S]*?)\n---\n?([\s\S]*)$/.exec(normalized);
  if (!fmMatch) {
    return {
      name: "ontology-builder",
      description: "OpenOntology conversational domain modeling assistant.",
      whenToUse: "",
      userInvocable: true,
      body: normalized.trim(),
    };
  }
  const frontmatter = fmMatch[1];
  const body = fmMatch[2].trim();
  const meta = {};
  for (const line of frontmatter.split("\n")) {
    const clean = line.trim();
    if (!clean || clean.startsWith("#")) continue;
    const colonIdx = clean.indexOf(":");
    if (colonIdx <= 0) continue;
    const key = clean.slice(0, colonIdx).trim();
    let val = clean.slice(colonIdx + 1).trim();
    if (
      val.length >= 2 &&
      ((val.startsWith('"') && val.endsWith('"')) || (val.startsWith("'") && val.endsWith("'")))
    ) {
      val = val.slice(1, -1);
    }
    meta[key] = val;
  }
  const uiRaw = String(meta["user-invocable"] ?? "true").trim().toLowerCase();
  return {
    name: String(meta.name || "ontology-builder").trim(),
    description: String(meta.description || "OpenOntology conversational domain modeling assistant.").trim(),
    whenToUse: String(meta.whenToUse || meta.when_to_use || "").trim(),
    userInvocable: uiRaw !== "false" && uiRaw !== "0" && uiRaw !== "no",
    body,
  };
}

/**
 * Resolve bundled plugin paths (with git checkout dev-link fallbacks).
 * @param {string} [moduleUrl]
 */
export function resolveBundledPaths(moduleUrl = import.meta.url) {
  const here = path.dirname(fileURLToPath(moduleUrl));
  const pkgRoot = path.resolve(here, "..");
  const repoRoot = path.resolve(pkgRoot, "..");

  const bundledSkill = path.join(pkgRoot, "skills", "ontology-builder", "SKILL.md");
  const devSkill = path.join(repoRoot, "skills", "ontology-builder", "SKILL.md");
  const skillFile = fs.existsSync(bundledSkill) ? bundledSkill : fs.existsSync(devSkill) ? devSkill : null;

  const wheelsDir = path.join(pkgRoot, "wheels");
  let wheelFile = null;
  if (fs.existsSync(wheelsDir)) {
    const wheels = fs
      .readdirSync(wheelsDir)
      .filter((f) => f.endsWith(".whl") && f.startsWith("open_ontology"))
      .sort();
    if (wheels.length > 0) {
      wheelFile = path.join(wheelsDir, wheels[wheels.length - 1]);
    }
  }

  const bundledTemplates = path.join(pkgRoot, "templates");
  const templatesDir = fs.existsSync(bundledTemplates) ? bundledTemplates : null;

  const devServerPy = path.join(repoRoot, "open_ontology_builder", "server.py");
  const devRepoRoot = fs.existsSync(devServerPy) ? repoRoot : null;

  return {
    pkgRoot,
    skillFile,
    wheelFile,
    templatesDir,
    devRepoRoot,
  };
}

/**
 * Build an augmented child environment with Windows & macOS/Linux user tool paths.
 * @param {Record<string, string | undefined>} baseEnv
 * @param {string} [platform]
 * @param {string} [homeDir]
 */
export function buildAugmentedPath(
  baseEnv = process.env,
  platform = process.platform,
  homeDir = os.homedir()
) {
  const sep = platform === "win32" ? ";" : ":";
  const pathKey = Object.keys(baseEnv || {}).find((k) => k.toUpperCase() === "PATH") || "PATH";
  const currentRaw = String((baseEnv && baseEnv[pathKey]) || "");
  const existing = currentRaw ? currentRaw.split(sep).filter(Boolean) : [];

  const pathLib = platform === "win32" ? path.win32 : path.posix;
  const extraDirs =
    platform === "win32"
      ? (() => {
          const localAppData =
            (baseEnv && (baseEnv.LOCALAPPDATA || baseEnv.LocalAppData)) ||
            pathLib.join(homeDir, "AppData", "Local");
          return [
            pathLib.join(homeDir, ".local", "bin"),
            pathLib.join(homeDir, ".cargo", "bin"),
            pathLib.join(localAppData, "uv"),
            pathLib.join(localAppData, "Programs", "uv"),
            pathLib.join(localAppData, "Programs", "Python", "Python313"),
            pathLib.join(localAppData, "Programs", "Python", "Python313", "Scripts"),
            pathLib.join(localAppData, "Programs", "Python", "Python312"),
            pathLib.join(localAppData, "Programs", "Python", "Python312", "Scripts"),
            pathLib.join(localAppData, "Programs", "Python", "Python311"),
            pathLib.join(localAppData, "Programs", "Python", "Python311", "Scripts"),
            pathLib.join(homeDir, "miniforge3"),
            pathLib.join(homeDir, "miniforge3", "Scripts"),
            pathLib.join(homeDir, "miniconda3"),
            pathLib.join(homeDir, "miniconda3", "Scripts"),
          ];
        })()
      : [
          pathLib.join(homeDir, ".local", "bin"),
          pathLib.join(homeDir, ".cargo", "bin"),
          "/opt/homebrew/bin",
          "/usr/local/bin",
          pathLib.join(homeDir, "miniforge3", "bin"),
          pathLib.join(homeDir, "miniconda3", "bin"),
        ];

  const deduped = [];
  const seen = new Set();
  for (const dir of [...extraDirs, ...existing]) {
    if (!dir) continue;
    const norm = platform === "win32" ? dir.toLowerCase() : dir;
    if (seen.has(norm)) continue;
    seen.add(norm);
    deduped.push(dir);
  }
  return deduped.join(sep);
}

/**
 * Return the Python executable path inside a virtualenv across Windows and POSIX.
 * @param {string} venvDir
 * @param {string} [platform]
 */
export function venvPythonPath(venvDir, platform = process.platform) {
  const pathLib = platform === "win32" ? path.win32 : path.posix;
  return platform === "win32"
    ? pathLib.join(venvDir, "Scripts", "python.exe")
    : pathLib.join(venvDir, "bin", "python");
}

function makeChildEnv(baseEnv = process.env, extraEnv = {}) {
  const cleanEnv = {};
  for (const [k, v] of Object.entries(baseEnv || {})) {
    if (v === undefined) continue;
    if (process.platform === "win32" && k.toUpperCase() === "PATH") continue;
    cleanEnv[k] = v;
  }
  cleanEnv.PATH = buildAugmentedPath(baseEnv, process.platform, os.homedir());
  cleanEnv.PYTHONUTF8 = "1";
  cleanEnv.PYTHONIOENCODING = "utf-8";
  return { ...cleanEnv, ...extraEnv };
}

function expandHome(rawPath) {
  const s = String(rawPath || "").trim();
  if (!s) return "";
  if (s === "~") return os.homedir();
  if (s.startsWith("~/") || s.startsWith("~\\")) {
    return path.join(os.homedir(), s.slice(2));
  }
  return s;
}

function splitCommandArgs(raw) {
  const tokens = [];
  let current = "";
  let quote = "";
  for (let i = 0; i < raw.length; i += 1) {
    const ch = raw[i];
    if (quote) {
      if (ch === quote) {
        quote = "";
      } else {
        current += ch;
      }
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
    } else if (/\s/.test(ch)) {
      if (current) {
        tokens.push(current);
        current = "";
      }
    } else {
      current += ch;
    }
  }
  if (current) tokens.push(current);
  return tokens;
}

function probePythonCandidate(cmd, prefixArgs, env) {
  try {
    const res = spawnSync(
      cmd,
      [...prefixArgs, "-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)"],
      {
        env,
        stdio: "ignore",
        windowsHide: true,
        timeout: 6000,
      }
    );
    return res.status === 0;
  } catch {
    return false;
  }
}

function findPython311(env, explicitCommand = "") {
  const candidates = [];
  if (explicitCommand) {
    const parts = splitCommandArgs(expandHome(explicitCommand));
    if (parts.length > 0) {
      candidates.push([parts[0], parts.slice(1)]);
    }
  }
  if (process.platform === "win32") {
    candidates.push(["py", ["-3.13"]], ["py", ["-3.12"]], ["py", ["-3.11"]], ["py", ["-3"]]);
    const localAppData = env.LOCALAPPDATA || path.join(os.homedir(), "AppData", "Local");
    for (const ver of ["Python313", "Python312", "Python311"]) {
      const pyExe = path.join(localAppData, "Programs", "Python", ver, "python.exe");
      if (fs.existsSync(pyExe)) candidates.push([pyExe, []]);
    }
    candidates.push(["python", []], ["python3", []]);
  } else {
    candidates.push(["python3", []], ["python3.13", []], ["python3.12", []], ["python3.11", []], ["python", []]);
  }
  for (const [cmd, args] of candidates) {
    if (probePythonCandidate(cmd, args, env)) {
      return { cmd, args };
    }
  }
  return null;
}

function findUvBinary(env) {
  const uvCmd = process.platform === "win32" ? "uv.exe" : "uv";
  const probes = [uvCmd];
  if (process.platform === "win32") probes.push("uv");
  for (const bin of probes) {
    try {
      const res = spawnSync(bin, ["--version"], {
        env,
        stdio: "ignore",
        windowsHide: true,
        timeout: 5000,
      });
      if (res.status === 0) return bin;
    } catch {
      // try next
    }
  }
  return null;
}

function sha256File(filePath) {
  const hash = createHash("sha256");
  hash.update(fs.readFileSync(filePath));
  return hash.digest("hex");
}

function appendLog(logPath, text) {
  try {
    fs.mkdirSync(path.dirname(logPath), { recursive: true });
    fs.appendFileSync(logPath, `${text}\n`, "utf8");
  } catch {
    // ignore log write errors
  }
}

function readLogTail(logPath, maxLines = 20) {
  try {
    const raw = fs.readFileSync(logPath, "utf8").trim();
    if (!raw) return "";
    return raw.split(/\r?\n/).slice(-maxLines).join("\n");
  } catch {
    return "";
  }
}

/**
 * Probe engine HTTP readiness.
 * @param {string} url
 * @param {number} [timeoutMs]
 */
export async function checkEngineHealthy(url, timeoutMs = 800) {
  try {
    const resp = await fetch(url, { signal: AbortSignal.timeout(timeoutMs) });
    return Boolean(resp && resp.ok);
  } catch {
    return false;
  }
}

function terminateChildProcess(child) {
  if (!child || child.exitCode !== null || !child.pid) return;
  try {
    if (process.platform === "win32") {
      spawn("taskkill", ["/PID", String(child.pid), "/T", "/F"], {
        windowsHide: true,
        stdio: "ignore",
      });
      child.kill();
      return;
    }
    child.kill("SIGTERM");
    setTimeout(() => {
      if (child.exitCode === null) {
        try {
          child.kill("SIGKILL");
        } catch {
          // already exited
        }
      }
    }, 3000).unref();
  } catch {
    // ignore teardown error
  }
}

function registerBundledSkill(ctx, paths, logger) {
  if (!paths.skillFile || typeof ctx?.inject !== "function") return;
  try {
    const raw = fs.readFileSync(paths.skillFile, "utf8");
    const parsed = parseSkillMarkdown(raw);
    const skillDir = path.dirname(paths.skillFile);
    ctx.inject(["skills"], (skillCtx) => {
      if (!skillCtx?.skills || typeof skillCtx.skills.register !== "function") return;
      skillCtx.skills.register({
        name: parsed.name,
        description: parsed.description,
        ...(parsed.whenToUse ? { whenToUse: parsed.whenToUse } : {}),
        content: parsed.body,
        source: "plugin:dsh-openontology-builder",
        provider: "dsh-openontology-builder",
        resourceBase: { kind: "directory", path: skillDir },
        invocation: {
          modelInvocable: true,
          userInvocable: parsed.userInvocable,
        },
      });
    });
  } catch (err) {
    logger?.warn?.(`openontology-builder: failed to register bundled skill: ${String(err)}`);
  }
}

/**
 * Host Cordis plugin entrypoint.
 * @param {any} ctx
 * @param {Record<string, any>} [rawConfig]
 */
export async function apply(ctx, rawConfig = {}) {
  const logger = ctx?.logger;
  const paths = resolveBundledPaths(import.meta.url);

  // 1. Always expose bundled ontology-builder skill to DSH Agent
  registerBundledSkill(ctx, paths, logger);

  // 2. Supervise Python Builder Engine
  const mode = String(rawConfig.mode || "managed").trim().toLowerCase();
  const host = String(rawConfig.host || DEFAULT_HOST).trim() || DEFAULT_HOST;
  const port = Number(rawConfig.port || DEFAULT_PORT) || DEFAULT_PORT;
  const ontologiesDir = expandHome(rawConfig.ontologiesDir) || path.join(os.homedir(), ".openontology", "ontologies");
  const pythonCommand = String(rawConfig.pythonCommand || "").trim();
  const seedTemplates = rawConfig.seedTemplates !== false;

  const healthUrl = `http://${host}:${port}/api/builder/blueprint-view`;
  if (await checkEngineHealthy(healthUrl, 800)) {
    logger?.info?.(`openontology-builder: reusing running engine at http://${host}:${port}`);
    return;
  }

  if (mode === "external") {
    logger?.info?.(`openontology-builder: mode=external, expecting engine at http://${host}:${port}`);
    return;
  }

  const homeStateDir = path.join(os.homedir(), ".openontology");
  const logPath = path.join(homeStateDir, "builder-engine.log");
  fs.mkdirSync(homeStateDir, { recursive: true });
  fs.mkdirSync(ontologiesDir, { recursive: true });
  try {
    fs.writeFileSync(logPath, "", "utf8");
  } catch {
    // ignore truncate issue
  }

  const childEnv = makeChildEnv(process.env);
  const serverArgs = [
    "--host",
    host,
    "--port",
    String(port),
    "--ontologies-dir",
    ontologiesDir,
    ...(seedTemplates && paths.templatesDir ? ["--templates-dir", paths.templatesDir] : ["--no-seed-templates"]),
  ];

  let launchSpec = null;

  // Strategy A: Explicit user-configured Python command (if wheel deps available or dev mode)
  if (pythonCommand) {
    const explicitPy = findPython311(childEnv, pythonCommand);
    if (explicitPy) {
      const checkImport = spawnSync(
        explicitPy.cmd,
        [...explicitPy.args, "-c", "import open_ontology_builder, fastapi, uvicorn"],
        { env: childEnv, stdio: "ignore", windowsHide: true, timeout: 6000 }
      );
      if (checkImport.status === 0) {
        launchSpec = {
          cmd: explicitPy.cmd,
          args: [...explicitPy.args, "-m", "open_ontology_builder.server", ...serverArgs],
          env: paths.devRepoRoot
            ? {
                ...childEnv,
                PYTHONPATH: [paths.devRepoRoot, childEnv.PYTHONPATH].filter(Boolean).join(path.delimiter),
              }
            : childEnv,
        };
      }
    }
  }

  // Strategy B: Bundled wheel + `uv run` (zero setup on fresh Windows / macOS)
  if (!launchSpec && paths.wheelFile) {
    const uvBin = findUvBinary(childEnv);
    if (uvBin) {
      launchSpec = {
        cmd: uvBin,
        args: [
          "run",
          "--no-project",
          "--python",
          ">=3.11",
          "--with",
          `${paths.wheelFile}[builder]`,
          "open-ontology-builder",
          ...serverArgs,
        ],
        env: childEnv,
      };
    }
  }

  // Strategy C: Bundled wheel + System Python >= 3.11 managed venv
  if (!launchSpec && paths.wheelFile) {
    const sysPy = findPython311(childEnv, pythonCommand);
    if (sysPy) {
      const venvDir = path.join(homeStateDir, "venv");
      const vPy = venvPythonPath(venvDir, process.platform);
      const stampPath = path.join(venvDir, ".open_ontology_wheel_sha256");
      const targetSha = sha256File(paths.wheelFile);

      if (!fs.existsSync(vPy)) {
        appendLog(logPath, `[bootstrap] creating venv at ${venvDir} ...`);
        const venvRes = spawnSync(sysPy.cmd, [...sysPy.args, "-m", "venv", venvDir], {
          env: childEnv,
          encoding: "utf8",
          windowsHide: true,
          timeout: 60_000,
        });
        if (venvRes.status !== 0) {
          appendLog(logPath, `${venvRes.stdout || ""}\n${venvRes.stderr || ""}`);
        }
      }

      if (fs.existsSync(vPy)) {
        let currentSha = "";
        try {
          currentSha = fs.readFileSync(stampPath, "utf8").trim();
        } catch {
          currentSha = "";
        }
        if (currentSha !== targetSha) {
          appendLog(logPath, `[bootstrap] installing ${path.basename(paths.wheelFile)} into ${venvDir} ...`);
          const pipRes = spawnSync(vPy, ["-m", "pip", "install", "--upgrade", `${paths.wheelFile}[builder]`], {
            env: childEnv,
            encoding: "utf8",
            windowsHide: true,
            timeout: PIP_INSTALL_TIMEOUT_MS,
          });
          appendLog(logPath, `${pipRes.stdout || ""}\n${pipRes.stderr || ""}`);
          if (pipRes.status === 0) {
            fs.writeFileSync(stampPath, `${targetSha}\n`, "utf8");
          }
        }
        launchSpec = {
          cmd: vPy,
          args: ["-m", "open_ontology_builder.server", ...serverArgs],
          env: childEnv,
        };
      }
    }
  }

  // Strategy D: Dev symlink inside repo checkout (no bundled wheel directory)
  if (!launchSpec && !paths.wheelFile && paths.devRepoRoot) {
    const sysPy = findPython311(childEnv, pythonCommand);
    if (sysPy) {
      launchSpec = {
        cmd: sysPy.cmd,
        args: [...sysPy.args, "-m", "open_ontology_builder.server", ...serverArgs],
        env: {
          ...childEnv,
          PYTHONPATH: [paths.devRepoRoot, childEnv.PYTHONPATH].filter(Boolean).join(path.delimiter),
        },
      };
    }
  }

  if (!launchSpec) {
    const installHint =
      process.platform === "win32"
        ? 'Run in PowerShell: powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"'
        : 'Run: curl -LsSf https://astral.sh/uv/install.sh | sh';
    logger?.warn?.(
      `openontology-builder: requires uv or Python >= 3.11 with fastapi/uvicorn. ${installHint}`
    );
    return;
  }

  let logFd = null;
  try {
    logFd = fs.openSync(logPath, "a");
  } catch {
    logFd = null;
  }

  let child = null;
  try {
    child = spawn(launchSpec.cmd, launchSpec.args, {
      env: launchSpec.env,
      cwd: ontologiesDir,
      windowsHide: true,
      stdio: logFd !== null ? ["ignore", logFd, logFd] : "ignore",
    });
  } catch (err) {
    if (logFd !== null) {
      try {
        fs.closeSync(logFd);
      } catch {}
    }
    logger?.warn?.(`openontology-builder: failed to spawn Python engine: ${String(err)}`);
    return;
  }

  if (logFd !== null) {
    try {
      fs.closeSync(logFd);
    } catch {}
  }

  let exitedEarly = false;
  let exitCode = null;
  child.once("exit", (code) => {
    exitedEarly = true;
    exitCode = code;
  });

  if (typeof ctx?.effect === "function") {
    ctx.effect(() => () => terminateChildProcess(child), "openontology-builder:engine");
  }

  const deadline = Date.now() + STARTUP_TIMEOUT_MS;
  while (Date.now() < deadline) {
    if (await checkEngineHealthy(healthUrl, 1000)) {
      logger?.info?.(`openontology-builder: engine ready at http://${host}:${port} (ontologies=${ontologiesDir})`);
      return;
    }
    if (exitedEarly) {
      const tail = readLogTail(logPath, 20);
      logger?.warn?.(
        `openontology-builder: engine exited prematurely (code=${String(exitCode)}). See ${logPath}\n${tail}`
      );
      return;
    }
    await new Promise((resolve) => setTimeout(resolve, HEALTH_POLL_INTERVAL_MS));
  }

  logger?.warn?.(
    `openontology-builder: timed out waiting for http://${host}:${port}. Check ${logPath}`
  );
}
