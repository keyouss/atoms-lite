import { useState } from "react";
import { apiRequest, errorMessage } from "./api";

async function check(path: "/api/health" | "/api/health/db"): Promise<string> {
  try {
    const response = await apiRequest<{ status: string }>(path, {
      signal: AbortSignal.timeout(15_000),
    });
    return response.status === "ok" ? "Connected" : "Unexpected response.";
  } catch (error) {
    return errorMessage(error);
  }
}

export function ConnectionChecks() {
  const [api, setApi] = useState("Unchecked");
  const [database, setDatabase] = useState("Unchecked");
  const [checking, setChecking] = useState(false);

  async function checkConnections() {
    setChecking(true);
    setApi("Checking…");
    setDatabase("Checking…");
    await Promise.all([
      check("/api/health").then(setApi),
      check("/api/health/db").then(setDatabase),
    ]);
    setChecking(false);
  }

  return (
    <details className="connection-checks">
      <summary>Diagnostics</summary>
      <button className="secondary-button" onClick={checkConnections} disabled={checking}>
        Check connections
      </button>
      <dl aria-live="polite">
        <dt>FastAPI</dt>
        <dd>{api}</dd>
        <dt>PostgreSQL</dt>
        <dd>{database}</dd>
      </dl>
    </details>
  );
}
