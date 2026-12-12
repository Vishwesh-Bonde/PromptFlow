const { once } = require("node:events");
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const net = require("node:net");
const path = require("node:path");

const { AUTH_PORT, AUTH_TOKEN } = require("./auth-config");

const ROOT = path.resolve(__dirname, "..");
const TMP_ROOT = path.join(__dirname, ".tmp");
const PYTHON =
  process.env.E2E_PYTHON ||
  (process.platform === "win32"
    ? path.join(ROOT, ".venv", "Scripts", "python.exe")
    : path.join(ROOT, ".venv", "bin", "python"));
const PORT = Number(process.env.E2E_PORT || 8050);
const FAILURE_PORT = Number(process.env.E2E_FAILURE_PORT || 8051);
const HEALTH_TIMEOUT_MS = 60_000;
const SHUTDOWN_TIMEOUT_MS = 5_000;

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function isPortOpen(port) {
  return new Promise((resolve) => {
    const socket = net.connect({ host: "127.0.0.1", port });
    const finish = (open) => {
      socket.destroy();
      resolve(open);
    };
    socket.once("connect", () => finish(true));
    socket.once("error", () => finish(false));
    socket.setTimeout(1_000, () => finish(false));
  });
}

function startServer(name, port, extraArgs) {
  const dataDir = path.join(TMP_ROOT, name);
  fs.mkdirSync(dataDir, { recursive: true });
  const child = spawn(
    PYTHON,
    [
      path.join(ROOT, "e2e", "server.py"),
      "--port",
      String(port),
      "--data-dir",
      dataDir,
      ...extraArgs,
    ],
    {
      // Run from the temporary data directory so the module-level app import
      // cannot read a developer's project .env before the explicit Settings.
      cwd: dataDir,
      env: {
        ...process.env,
        AI_PROVIDER: "mock",
        PYTHONDONTWRITEBYTECODE: "1",
        PYTHONUNBUFFERED: "1",
      },
      stdio: ["ignore", "pipe", "pipe"],
      windowsHide: true,
    },
  );
  const logs = [];
  const server = { name, port, dataDir, child, logs, startError: null };
  child.stdout.on("data", (chunk) => logs.push(chunk.toString()));
  child.stderr.on("data", (chunk) => logs.push(chunk.toString()));
  child.once("error", (error) => {
    server.startError = error;
    logs.push(`Failed to start the ${name} server: ${error.message}\n`);
  });
  return server;
}

async function waitForHealth(server) {
  const deadline = Date.now() + HEALTH_TIMEOUT_MS;
  while (Date.now() < deadline) {
    if (server.startError) {
      throw server.startError;
    }
    if (server.child.exitCode !== null) {
      throw new Error(
        `${server.name} server exited with code ${server.child.exitCode}\n${server.logs.join("")}`,
      );
    }
    try {
      const response = await fetch(
        `http://127.0.0.1:${server.port}/api/health`,
        { signal: AbortSignal.timeout(1_000) },
      );
      if (response.ok) {
        return;
      }
    } catch {
      // The server is still starting.
    }
    await delay(100);
  }
  throw new Error(
    `${server.name} server did not become healthy within ${HEALTH_TIMEOUT_MS}ms\n${server.logs.join("")}`,
  );
}

async function stopServer(server) {
  if (server.child.exitCode !== null) {
    return;
  }
  try {
    server.child.kill();
  } catch {
    return;
  }
  await Promise.race([
    once(server.child, "exit").catch(() => {}),
    delay(SHUTDOWN_TIMEOUT_MS),
  ]);
  if (server.child.exitCode === null) {
    server.child.kill("SIGKILL");
    await Promise.race([
      once(server.child, "exit").catch(() => {}),
      delay(SHUTDOWN_TIMEOUT_MS),
    ]);
  }
}

function removeTemporaryData() {
  fs.rmSync(TMP_ROOT, {
    recursive: true,
    force: true,
    maxRetries: 5,
    retryDelay: 100,
  });
}

module.exports = async () => {
  const ports = [PORT, FAILURE_PORT, AUTH_PORT];
  if (new Set(ports).size !== ports.length) {
    throw new Error("E2E server ports must all be different.");
  }
  for (const port of ports) {
    if (await isPortOpen(port)) {
      throw new Error(
        `Port ${port} is already in use; stop the process before running browser tests.`,
      );
    }
  }

  removeTemporaryData();

  const servers = [
    startServer("normal", PORT, [
      "--stream-delay-ms",
      "70",
      "--chunk-chars",
      "10",
      "--initial-delay-ms",
      "150",
    ]),
    startServer("failure", FAILURE_PORT, [
      "--stream-delay-ms",
      "20",
      "--chunk-chars",
      "10",
      "--initial-delay-ms",
      "0",
      "--failure-after-chunks",
      "2",
      "--fail-first-turn",
    ]),
    startServer("auth", AUTH_PORT, [
      "--stream-delay-ms",
      "20",
      "--chunk-chars",
      "10",
      "--initial-delay-ms",
      "0",
      "--auth-token",
      AUTH_TOKEN,
    ]),
  ];

  const healthResults = await Promise.allSettled(
    servers.map(waitForHealth),
  );
  const failedHealthCheck = healthResults.find(
    (result) => result.status === "rejected",
  );
  if (failedHealthCheck) {
    await Promise.allSettled(servers.map(stopServer));
    removeTemporaryData();
    throw failedHealthCheck.reason;
  }

  return async () => {
    await Promise.allSettled(servers.map(stopServer));
    removeTemporaryData();
  };
};
