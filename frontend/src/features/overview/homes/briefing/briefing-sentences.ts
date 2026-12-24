/**
 * Fixed sentence templates of the Briefing home (PRP-142 clarification 8). Pure functions over
 * counts: no model call, no randomness, no clock. Every template reads correctly for zero, one
 * and many.
 */

const NUMBER_WORDS = [
  "zero",
  "one",
  "two",
  "three",
  "four",
  "five",
  "six",
  "seven",
  "eight",
  "nine",
  "ten",
] as const;

/** 0 to 10 in words, larger counts as digits. */
export function numberWord(n: number): string {
  return Number.isInteger(n) && n >= 0 && n < NUMBER_WORDS.length
    ? (NUMBER_WORDS[n] ?? String(n))
    : String(n);
}

export function capitalise(text: string): string {
  return text === "" ? text : `${text.charAt(0).toUpperCase()}${text.slice(1)}`;
}

/** "a", "a and b", "a, b and c". */
export function joinList(parts: readonly string[]): string {
  if (parts.length <= 1) return parts.join("");
  return `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1] ?? ""}`;
}

/** "nothing needs a decision this week", "one thing needs ...", "three things need ...". */
export function decisionClause(decisions: number): string {
  if (decisions <= 0) return "nothing needs a decision this week";
  if (decisions === 1) return "one thing needs a decision this week";
  return `${numberWord(decisions)} things need a decision this week`;
}

/** "no source is reporting yet", "one of four sources is reporting", "all four sources are ...". */
export function sourcesClause(reporting: number, total: number): string {
  if (reporting <= 0) return "no source is reporting yet";
  if (total > 1 && reporting >= total) return `all ${numberWord(total)} sources are reporting`;
  if (total === 1 && reporting >= 1) return "the source is reporting";
  if (reporting === 1) return `one of ${numberWord(total)} sources is reporting`;
  return `${numberWord(reporting)} of ${numberWord(total)} sources are reporting`;
}

/**
 * The decision clause when nothing is listed but some attention reads failed or were forbidden:
 * it says what could be checked and does not claim that nothing needs a decision.
 */
export function uncheckedDecisionClause(unavailable: number, reads: number): string {
  const checked = Math.max(reads - unavailable, 0);
  if (checked <= 0) {
    const none =
      reads === 1
        ? "the check could not be loaded"
        : `none of the ${numberWord(reads)} checks could be loaded`;
    return `${none}, so what needs a decision is not known`;
  }
  if (checked === 1)
    return "the one check that could be loaded found nothing that needs a decision";
  return `the ${numberWord(checked)} checks that could be loaded found nothing that needs a decision`;
}

export interface BriefingCounts {
  /** Items listed under "Needs a decision". */
  readonly decisions: number;
  /** Attention reads that were forbidden or failed (default zero) out of `reads`. */
  readonly unavailable?: number;
  readonly reads?: number;
  /** Sources whose state is "connected". */
  readonly sourcesReporting: number;
  readonly sourcesTotal: number;
}

/** The one opening sentence of the home page. */
export function briefingSentence(counts: BriefingCounts): string {
  const unavailable = counts.unavailable ?? 0;
  const decision =
    counts.decisions <= 0 && unavailable > 0
      ? uncheckedDecisionClause(unavailable, counts.reads ?? unavailable)
      : decisionClause(counts.decisions);
  const sentence = `${decision}, and ${sourcesClause(
    counts.sourcesReporting,
    counts.sourcesTotal,
  )}.`;
  return capitalise(sentence);
}

/** One spend total, already formatted in its own currency; the basis is set when the API gives one. */
export interface SpendPart {
  readonly amount: string;
  readonly basis: string | null;
  /** A note that must travel with the amount, e.g. that its prices are made up. */
  readonly note?: string;
}

function spendPartText(part: SpendPart): string {
  const notes = [part.basis, part.note].filter((n) => n !== null && n !== undefined);
  return notes.length === 0 ? part.amount : `${part.amount} (${notes.join(", ")})`;
}

/**
 * The spending sentence. Totals in different currencies or bases are listed, never added.
 * `days` is the window of the read (7 today).
 */
export function spendSentence(parts: readonly SpendPart[], days: number): string {
  const window = days === 1 ? "the last day" : `the last ${String(days)} days`;
  if (parts.length === 0) return `No spend has been recorded in ${window}.`;
  if (parts.length === 1) {
    return `You spent ${spendPartText(parts[0] as SpendPart)} on AI in ${window}.`;
  }
  return `You spent ${joinList(parts.map(spendPartText))} on AI in ${window}, each counted on its own.`;
}

/** "item", "items" for a count text such as "1", "3" or "3+". */
export function pluralFor(countText: string, singular: string, plural: string): string {
  return countText === "1" ? singular : plural;
}

/** The note under the decisions list when some reads could not be loaded. */
export function unavailableSentence(failed: number, total: number): string {
  if (failed <= 0) return "";
  if (failed === 1) {
    return `One of ${numberWord(total)} checks could not be loaded, so this list may be incomplete.`;
  }
  if (failed >= total) {
    return `None of the ${numberWord(total)} checks could be loaded, so this list may be incomplete.`;
  }
  return `${capitalise(numberWord(failed))} of ${numberWord(total)} checks could not be loaded, so this list may be incomplete.`;
}

/** The line under the sources figure. */
export function sourcesCaption(failing: number, notConnected: number): string {
  const parts: string[] = [];
  if (failing === 1) parts.push("one has stopped reporting");
  else if (failing > 1) parts.push(`${numberWord(failing)} have stopped reporting`);
  if (notConnected === 1) parts.push("one is not connected");
  else if (notConnected > 1) parts.push(`${numberWord(notConnected)} are not connected`);
  return parts.length === 0 ? "Every source is reporting" : capitalise(joinList(parts));
}

/** Progress text of the first-run state. */
export function progressText(connected: number, total: number): string {
  return `${String(connected)} of ${String(total)} sources connected`;
}

/** The first-run headline: nothing connected yet, or one source in and the next one to add. */
export function firstRunHeadline(connected: number): string {
  if (connected <= 0) return "Connect one source and your estate appears.";
  if (connected === 1) return "One source is connected. Add the next one to fill in the picture.";
  return "Your sources are connected.";
}

/** The line under the "actions waiting" figure. */
export function confirmationCaption(countText: string): string {
  if (countText === "0") return "None are waiting for your confirmation";
  return `${countText} ${pluralFor(countText, "is", "are")} waiting for your confirmation`;
}
