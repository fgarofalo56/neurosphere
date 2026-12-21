import type { PlaceHoldVars, SubmitRequestVars } from "./types";

/** The API's `Token` rule: lower-case, starts with a letter, up to 64 characters. */
const TOKEN = /^[a-z][a-z0-9_.-]{0,63}$/;

export function isToken(value: string): boolean {
  return TOKEN.test(value);
}

/** True when the form names a reason code and at least one valid selector. */
export function holdFormValid(form: PlaceHoldVars): boolean {
  if (!isToken(form.reasonCode)) return false;
  if (form.targetKind !== "" && !isToken(form.targetKind)) return false;
  if (form.dataClass !== "" && !isToken(form.dataClass)) return false;
  return (
    form.targetKind !== "" || form.recordId !== "" || form.subjectId !== "" || form.dataClass !== ""
  );
}

/** `needSubject` for an erase, `needTarget` otherwise, or null when the form is complete. */
export function requestFormProblem(form: SubmitRequestVars): "needSubject" | "needTarget" | null {
  if (form.action === "erase_subject") return form.subjectId.trim() === "" ? "needSubject" : null;
  const complete =
    isToken(form.targetKind) && form.container.trim() !== "" && form.recordId.trim() !== "";
  return complete ? null : "needTarget";
}

/** Short summary of the target a request names, without a subject id or a record id. */
export function targetSummary(form: SubmitRequestVars): string {
  if (form.action === "erase_subject") return "one data subject (the id is not shown again)";
  return `${form.targetKind || "?"} in ${form.container || "?"}`;
}
