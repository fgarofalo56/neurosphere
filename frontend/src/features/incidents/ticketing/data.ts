/**
 * Data hooks for the incident ticket panel (PRP-133). API (services/api/openapi.json):
 * - GET  /api/v1/incidents/{incident_id}/tickets?idempotency_key= (incident.manage)
 * - POST /api/v1/incidents/{incident_id}/tickets/draft (incident.manage + action.propose)
 * - POST /api/v1/incidents/{incident_id}/tickets/link  (incident.manage, If-Match)
 */
import { useMutation, useQueryClient, type UseMutationResult } from "@tanstack/react-query";
import { createQueryHook, useApiClient, type ApiError } from "../../../api/index.js";
import { INCIDENT_KEYS } from "../data";
import { incidentPath } from "../paths";
import type { IncidentView } from "../types";

export const TICKET_PANEL_KEY = "incident-tickets";

export interface TicketSystemView {
  readonly system: "github_issues" | "servicenow" | "jira";
  readonly display_name: string;
  readonly status: "built" | "not_built";
  readonly available: boolean;
  readonly reason: string | null;
  readonly verification_file: string;
}

export interface TicketPreview {
  readonly system: "github_issues";
  readonly host: string;
  readonly repository: string;
  readonly title: string;
  readonly body: string;
  readonly labels: readonly string[];
  readonly undo: string;
  readonly entities_hidden: number;
}

export interface TicketIntentView {
  readonly intent_id: string;
  readonly state: string;
  readonly created_at: string;
  readonly linked: boolean;
}

export interface TicketPanelView {
  readonly incident_id: string;
  readonly etag: string;
  readonly systems: readonly TicketSystemView[];
  readonly preview: TicketPreview | null;
  readonly preview_reason: string | null;
  readonly intents: readonly TicketIntentView[];
  readonly ticket_count: number;
}

export interface TicketDraftView {
  readonly intent: { readonly intent: { readonly intent_id: string } };
  readonly ticket: TicketPreview;
}

export function ticketsPath(incidentId: string): string {
  return `${incidentPath(incidentId)}/tickets`;
}

export const useTicketPanel = createQueryHook<
  { readonly incidentId: string; readonly key: string },
  TicketPanelView
>({
  key: TICKET_PANEL_KEY,
  fetcher: (client, p, signal) =>
    client.get<TicketPanelView>(ticketsPath(p.incidentId), { idempotency_key: p.key }, signal),
});

function useRefreshing<TVars, TData>(
  run: (vars: TVars) => Promise<TData>,
): UseMutationResult<TData, ApiError, TVars> {
  const queryClient = useQueryClient();
  return useMutation<TData, ApiError, TVars>({
    mutationFn: run,
    onSuccess: async () => {
      await Promise.all(
        [TICKET_PANEL_KEY, INCIDENT_KEYS.detail].map((key) =>
          queryClient.invalidateQueries({ queryKey: [key] }),
        ),
      );
    },
  });
}

export interface DraftVars {
  readonly incidentId: string;
  readonly key: string;
  readonly allowAdditional: boolean;
}

export function useDraftTicket(): UseMutationResult<TicketDraftView, ApiError, DraftVars> {
  const client = useApiClient();
  return useRefreshing((v: DraftVars) =>
    client.post<TicketDraftView>(`${ticketsPath(v.incidentId)}/draft`, {
      system: "github_issues",
      idempotency_key: v.key,
      allow_additional: v.allowAdditional,
      channel: "button",
    }),
  );
}

export interface LinkVars {
  readonly incidentId: string;
  readonly intentId: string;
  readonly etag: string;
}

export function useLinkTicket(): UseMutationResult<IncidentView, ApiError, LinkVars> {
  const client = useApiClient();
  return useRefreshing((v: LinkVars) =>
    client.request<IncidentView>({
      method: "POST",
      path: `${ticketsPath(v.incidentId)}/link`,
      body: { intent_id: v.intentId },
      ifMatch: v.etag,
    }),
  );
}

/** A fresh request key (the API accepts 16 to 128 of [A-Za-z0-9._:-]). */
export function newTicketKey(): string {
  const random =
    typeof crypto !== "undefined" && "randomUUID" in crypto
      ? crypto.randomUUID()
      : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
  return `ticket-${random}`.slice(0, 128);
}
