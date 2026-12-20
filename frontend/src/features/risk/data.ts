import { useMutation, useQueryClient, type UseMutationResult } from "@tanstack/react-query";
import { createQueryHook, useApiClient, type ApiClient, type ApiError } from "../../api/index.js";
import {
  assessmentVersionPath,
  assessmentsPath,
  determinationsPath,
  questionnairePath,
  systemPath,
  systemsPath,
} from "./paths";
import type {
  AssessmentList,
  AssessmentView,
  DeterminationBody,
  DeterminationList,
  DeterminationView,
  QuestionnaireView,
  SectionBody,
  SubmitView,
  SystemBody,
  SystemDetailView,
  SystemList,
  SystemView,
} from "./types";

export const RISK_KEYS = {
  systems: "risk-systems",
  system: "risk-system",
  determinations: "risk-determinations",
  assessments: "risk-assessments",
  questionnaire: "risk-questionnaire",
} as const;

const ALL_KEYS = Object.values(RISK_KEYS);

export interface DomainParams {
  readonly domainId: string;
}

export interface SystemParams extends DomainParams {
  readonly systemId: string;
}

export const useSystems = createQueryHook<DomainParams, SystemList>({
  key: RISK_KEYS.systems,
  fetcher: (client, p, signal) =>
    client.get<SystemList>(systemsPath(p.domainId), { limit: 200 }, signal),
});

export const useSystem = createQueryHook<SystemParams, SystemDetailView>({
  key: RISK_KEYS.system,
  fetcher: (client, p, signal) =>
    client.get<SystemDetailView>(systemPath(p.domainId, p.systemId), undefined, signal),
});

export const useDeterminations = createQueryHook<SystemParams, DeterminationList>({
  key: RISK_KEYS.determinations,
  fetcher: (client, p, signal) =>
    client.get<DeterminationList>(determinationsPath(p.domainId, p.systemId), undefined, signal),
});

export const useAssessments = createQueryHook<SystemParams, AssessmentList>({
  key: RISK_KEYS.assessments,
  fetcher: (client, p, signal) =>
    client.get<AssessmentList>(assessmentsPath(p.domainId, p.systemId), undefined, signal),
});

export const useQuestionnaire = createQueryHook<{ readonly templateId: string }, QuestionnaireView>(
  {
    key: RISK_KEYS.questionnaire,
    fetcher: (client, p, signal) =>
      client.get<QuestionnaireView>(questionnairePath(p.templateId), undefined, signal),
  },
);

function useInvalidating<TVars, TData>(
  mutate: (client: ApiClient, vars: TVars) => Promise<TData>,
): UseMutationResult<TData, ApiError, TVars> {
  const client = useApiClient();
  const queryClient = useQueryClient();
  return useMutation<TData, ApiError, TVars>({
    mutationFn: (vars) => mutate(client, vars),
    onSuccess: async () => {
      await Promise.all(ALL_KEYS.map((key) => queryClient.invalidateQueries({ queryKey: [key] })));
    },
  });
}

export interface CreateSystemVars extends DomainParams {
  readonly body: SystemBody;
}

export interface SystemActionVars extends SystemParams {
  readonly etag: string;
}

export interface DeterminationVars extends SystemActionVars {
  readonly body: DeterminationBody;
}

export interface CreateAssessmentVars extends SystemParams {
  readonly sections: readonly SectionBody[];
}

export interface VersionVars extends SystemParams {
  readonly assessmentId: string;
  readonly version: number;
  readonly etag: string;
}

export interface SaveDraftVars extends VersionVars {
  readonly sections: readonly SectionBody[];
}

export function useCreateSystem(): UseMutationResult<SystemView, ApiError, CreateSystemVars> {
  return useInvalidating((client, v: CreateSystemVars) =>
    client.post<SystemView>(systemsPath(v.domainId), v.body),
  );
}

export function useSystemAction(
  action: "register" | "retire",
): UseMutationResult<SystemView, ApiError, SystemActionVars> {
  return useInvalidating((client, v: SystemActionVars) =>
    client.request<SystemView>({
      method: "POST",
      path: `${systemPath(v.domainId, v.systemId)}/${action}`,
      body: {},
      ifMatch: v.etag,
    }),
  );
}

export function useRecordDetermination(): UseMutationResult<
  DeterminationView,
  ApiError,
  DeterminationVars
> {
  return useInvalidating((client, v: DeterminationVars) =>
    client.request<DeterminationView>({
      method: "POST",
      path: determinationsPath(v.domainId, v.systemId),
      body: v.body,
      ifMatch: v.etag,
    }),
  );
}

export function useCreateAssessment(): UseMutationResult<
  AssessmentView,
  ApiError,
  CreateAssessmentVars
> {
  return useInvalidating((client, v: CreateAssessmentVars) =>
    client.post<AssessmentView>(assessmentsPath(v.domainId, v.systemId), {
      sections: v.sections,
    }),
  );
}

export function useSaveAssessmentDraft(): UseMutationResult<
  AssessmentView,
  ApiError,
  SaveDraftVars
> {
  return useInvalidating((client, v: SaveDraftVars) =>
    client.put<AssessmentView>(
      assessmentVersionPath(v.domainId, v.systemId, v.assessmentId, v.version),
      { sections: v.sections },
      v.etag,
    ),
  );
}

export function useSubmitAssessment(): UseMutationResult<SubmitView, ApiError, VersionVars> {
  return useInvalidating((client, v: VersionVars) =>
    client.request<SubmitView>({
      method: "POST",
      path: `${assessmentVersionPath(v.domainId, v.systemId, v.assessmentId, v.version)}/submit`,
      body: {},
      ifMatch: v.etag,
    }),
  );
}
