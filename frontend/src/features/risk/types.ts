/**
 * Response shapes of the risk register API (services/api/neurosphere_api/risk/models.py). Every
 * record is the customer's own statement: a tier is shown as recorded by a person on a date.
 */
export type SystemState = "draft" | "registered" | "retired";
export type AssessmentStatus = "draft" | "in_review" | "approved" | "rejected" | "superseded";
export type Answer = "yes" | "no" | "unknown" | "not_applicable";

export interface AnswerView {
  readonly question_id: string;
  readonly answer: string;
  readonly note: string;
}

export interface DeterminationView {
  readonly determination_id: string;
  readonly ai_system_id: string;
  readonly framework: string;
  readonly tier: string;
  readonly questionnaire_id: string;
  readonly questionnaire_version: string;
  readonly answers: readonly AnswerView[];
  readonly determined_by: string;
  readonly determined_at: string;
}

export interface SystemView {
  readonly ai_system_id: string;
  readonly version: number;
  readonly domain_id: string;
  readonly display_name: string;
  readonly member_ids: readonly string[];
  readonly owner_ids: readonly string[];
  readonly intended_use: string;
  readonly state: SystemState;
  readonly current_determination_id: string | null;
  readonly created_at: string;
  readonly updated_at: string;
  readonly etag: string;
}

export interface SystemDetailView extends SystemView {
  readonly current_determination: DeterminationView | null;
}

export interface SystemList {
  readonly available: boolean;
  readonly unavailable_reason: string | null;
  readonly items: readonly SystemDetailView[];
  readonly truncated: boolean;
}

export interface DeterminationList {
  readonly items: readonly DeterminationView[];
  readonly truncated: boolean;
}

export interface SectionView {
  readonly section_id: string;
  readonly title: string;
  readonly narrative: string;
  readonly control_ids: readonly string[];
}

export interface AssessmentView {
  readonly assessment_id: string;
  readonly ai_system_id: string;
  readonly version: number;
  readonly status: AssessmentStatus;
  readonly template_id: string;
  readonly sections: readonly SectionView[];
  readonly review_item_id: string | null;
  readonly approved_at: string | null;
  readonly authored_by: string;
  readonly decided_by: string | null;
  readonly review_reason: string | null;
  readonly created_at: string;
  readonly updated_at: string;
  readonly etag: string;
}

export interface AssessmentList {
  readonly items: readonly AssessmentView[];
  readonly truncated: boolean;
}

export interface SubmitView {
  readonly assessment: AssessmentView;
  readonly review_item_id: string;
}

export interface QuestionView {
  readonly question_id: string;
  readonly topic: string;
  readonly text: string;
  readonly required: boolean;
}

export interface QuestionnaireView {
  readonly template_id: string;
  readonly version: string;
  readonly framework: string;
  readonly title: string;
  readonly questions: readonly QuestionView[];
  readonly tiers: readonly string[];
}

export interface SystemBody {
  readonly ai_system_id: string;
  readonly display_name: string;
  readonly member_ids: readonly string[];
  readonly intended_use: string;
}

export interface DeterminationBody {
  readonly tier: string;
  readonly answers: readonly { question_id: string; answer: Answer }[];
  readonly questionnaire_id: string;
  readonly questionnaire_version: string;
}

export interface SectionBody {
  readonly section_id: string;
  readonly narrative: string;
  readonly control_ids: readonly string[];
}
