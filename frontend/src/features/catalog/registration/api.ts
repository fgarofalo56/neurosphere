import { useMutation, type UseMutationResult } from "@tanstack/react-query";
import { createContext, useContext, useMemo } from "react";
import {
  CORRELATION_HEADER,
  DependencyTransientError,
  UnexpectedResponseError,
  errorFromResponse,
  isApiError,
  useApiClient,
  type ApiClient,
  type ApiError,
} from "../../../api/index.js";
import { ConfigContext } from "../../../app/ConfigContext";
import { getToken } from "../../../auth/token";
import type { CatalogEntityView } from "../explorerTypes";
import { domainEntitiesPath, domainEntityPath } from "../paths";
import type { RegistrationExtras } from "./fields";

export const WARNING_HEADER = "X-NeuroSphere-Warning";
export const EDGE_ASSERTIONS_PATH = "/api/v1/catalog/edge-assertions";

export interface RegistrationTransport {
  readonly baseUrl: string;
  readonly getToken: () => Promise<string>;
  readonly fetchImpl?: typeof fetch;
}

/** Test seam: supplies the header-reading transport instead of deriving it from app config. */
export const RegistrationTransportContext = createContext<RegistrationTransport | null>(null);

/**
 * The shared ApiClient returns only the response body, but a successful write whose revision
 * could not be stored answers with a warning header, so the entity write reads the response
 * itself. Without a transport (no app config) the write falls back to the shared client and no
 * warning can be shown.
 */
function useRegistrationTransport(): RegistrationTransport | null {
  const explicit = useContext(RegistrationTransportContext);
  const config = useContext(ConfigContext);
  const baseUrl = config?.apiBaseUrl;
  return useMemo(() => {
    if (explicit !== null) return explicit;
    if (baseUrl === undefined) return null;
    return { baseUrl, getToken };
  }, [explicit, baseUrl]);
}

export interface SaveVars {
  readonly domain: string;
  readonly body: Readonly<Record<string, unknown>>;
  /** Present on edit. */
  readonly entityId?: string;
  readonly etag?: string;
}

export interface SaveResult {
  readonly entity: CatalogEntityView;
  /** Reason codes from the warning header (comma separated on the wire). */
  readonly warnings: readonly string[];
}

export function parseWarnings(value: string | null): readonly string[] {
  if (value === null) return [];
  return value
    .split(",")
    .map((part) => part.trim())
    .filter((part) => part !== "");
}

async function parseBody(response: Response): Promise<unknown> {
  const text = await response.text();
  if (text === "") return undefined;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return undefined;
  }
}

async function writeWithHeaders(
  transport: RegistrationTransport,
  vars: SaveVars,
): Promise<SaveResult> {
  const fetchImpl = transport.fetchImpl ?? ((...args: Parameters<typeof fetch>) => fetch(...args));
  const correlationId = crypto.randomUUID();
  const editing = vars.entityId !== undefined;
  const path =
    vars.entityId === undefined
      ? domainEntitiesPath(vars.domain)
      : domainEntityPath(vars.domain, vars.entityId);
  const headers: Record<string, string> = {
    Accept: "application/json, application/problem+json",
    Authorization: `Bearer ${await transport.getToken()}`,
    [CORRELATION_HEADER]: correlationId,
    "Content-Type": "application/json",
  };
  if (editing && vars.etag !== undefined) headers["If-Match"] = vars.etag;
  let response: Response;
  try {
    response = await fetchImpl(`${transport.baseUrl.replace(/\/+$/, "")}${path}`, {
      method: editing ? "PUT" : "POST",
      headers,
      body: JSON.stringify(vars.body),
    });
  } catch {
    throw new DependencyTransientError({
      status: 0,
      retryable: true,
      correlationId,
      message: "Network failure",
    });
  }
  const body = await parseBody(response);
  if (!response.ok) {
    throw errorFromResponse({
      status: response.status,
      body,
      retryAfterHeader: response.headers.get("Retry-After"),
      correlationId: response.headers.get(CORRELATION_HEADER) ?? correlationId,
    });
  }
  if (body === undefined) {
    throw new UnexpectedResponseError({
      status: response.status,
      retryable: false,
      correlationId,
      message: "Response body was empty or not valid JSON",
    });
  }
  return {
    entity: body as CatalogEntityView,
    warnings: parseWarnings(response.headers.get(WARNING_HEADER)),
  };
}

/** Create or update an entity; resolves with the saved entity and any service warnings. */
export function useSaveEntity(): UseMutationResult<SaveResult, ApiError, SaveVars> {
  const client = useApiClient();
  const transport = useRegistrationTransport();
  return useMutation<SaveResult, ApiError, SaveVars>({
    mutationFn: async (vars) => {
      if (transport !== null) return writeWithHeaders(transport, vars);
      const entity =
        vars.entityId === undefined
          ? await client.post<CatalogEntityView>(domainEntitiesPath(vars.domain), vars.body)
          : await client.put<CatalogEntityView>(
              domainEntityPath(vars.domain, vars.entityId),
              vars.body,
              vars.etag,
            );
      return { entity, warnings: [] };
    },
  });
}

export type EdgeRelation = "owned_by" | "reads" | "writes";
export type EdgeOutcome = "created" | "existed" | "failed";

export interface EdgeResult {
  readonly key: string;
  readonly relation: EdgeRelation;
  readonly targetId: string;
  readonly targetLabel: string;
  readonly outcome: EdgeOutcome;
  /** The server's reason code when the request failed. */
  readonly reason?: string;
}

interface EdgeAssertionResponse {
  readonly created: boolean;
}

export function reasonOf(error: unknown): string {
  if (isApiError(error)) {
    const reason = error.problem?.reason;
    if (typeof reason === "string" && reason !== "") return reason;
    return error.code;
  }
  return "unexpected_error";
}

interface EdgeRequest {
  readonly relation: EdgeRelation;
  readonly targetId: string;
  readonly targetLabel: string;
}

export function edgeRequests(extras: RegistrationExtras): readonly EdgeRequest[] {
  const out: EdgeRequest[] = [];
  if (extras.ownerId !== "") {
    out.push({ relation: "owned_by", targetId: extras.ownerId, targetLabel: extras.ownerLabel });
  }
  for (const scope of extras.scopes) {
    out.push({ relation: scope.relation, targetId: scope.targetId, targetLabel: scope.label });
  }
  return out;
}

/**
 * One edge-assert call per declared edge, in order. Each failure is recorded against its edge and
 * never stops the others or undoes the entity save.
 */
export async function assertEdges(
  client: ApiClient,
  sourceId: string,
  requests: readonly EdgeRequest[],
): Promise<readonly EdgeResult[]> {
  const results: EdgeResult[] = [];
  for (const request of requests) {
    const key = `${request.relation}:${request.targetId}`;
    try {
      const response = await client.post<EdgeAssertionResponse>(EDGE_ASSERTIONS_PATH, {
        relation_type: request.relation,
        source_id: sourceId,
        target_id: request.targetId,
      });
      results.push({ ...request, key, outcome: response.created ? "created" : "existed" });
    } catch (error) {
      results.push({ ...request, key, outcome: "failed", reason: reasonOf(error) });
    }
  }
  return results;
}
