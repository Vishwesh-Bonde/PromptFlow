// Disposable test-only token for the isolated local E2E server. It is never
// used by the application or a real deployment.
const AUTH_PORT = Number(process.env.E2E_AUTH_PORT || 8052);
const AUTH_TOKEN =
  process.env.E2E_AUTH_TOKEN || "e2e-auth-token-0123456789abcdef";
const AUTH_BASE_URL = `http://127.0.0.1:${AUTH_PORT}`;

module.exports = { AUTH_PORT, AUTH_TOKEN, AUTH_BASE_URL };
