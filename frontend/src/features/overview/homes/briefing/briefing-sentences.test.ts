import { describe, expect, it } from "vitest";
import {
  briefingSentence,
  confirmationCaption,
  decisionClause,
  firstRunHeadline,
  joinList,
  numberWord,
  pluralFor,
  progressText,
  sourcesCaption,
  sourcesClause,
  spendSentence,
  unavailableSentence,
} from "./briefing-sentences";

/** Every template is pure and reads correctly for zero, one and many. */

describe("numberWord and joinList", () => {
  it("writes small counts in words and large ones as digits", () => {
    expect([0, 1, 3, 10, 11, 40].map(numberWord)).toEqual([
      "zero",
      "one",
      "three",
      "ten",
      "11",
      "40",
    ]);
  });

  it("joins zero, one, two and three parts", () => {
    expect(joinList([])).toBe("");
    expect(joinList(["a"])).toBe("a");
    expect(joinList(["a", "b"])).toBe("a and b");
    expect(joinList(["a", "b", "c"])).toBe("a, b and c");
  });
});

describe("decisionClause", () => {
  it("zero", () => expect(decisionClause(0)).toBe("nothing needs a decision this week"));
  it("one", () => expect(decisionClause(1)).toBe("one thing needs a decision this week"));
  it("many", () => {
    expect(decisionClause(3)).toBe("three things need a decision this week");
    expect(decisionClause(14)).toBe("14 things need a decision this week");
  });
});

describe("sourcesClause", () => {
  it("zero", () => expect(sourcesClause(0, 4)).toBe("no source is reporting yet"));
  it("one", () => expect(sourcesClause(1, 4)).toBe("one of four sources is reporting"));
  it("many", () => expect(sourcesClause(3, 4)).toBe("three of four sources are reporting"));
  it("all", () => expect(sourcesClause(4, 4)).toBe("all four sources are reporting"));
});

describe("briefingSentence with unavailable reads", () => {
  const base = { sourcesReporting: 3, sourcesTotal: 4 };

  it("zero listed, none unavailable keeps the plain clause", () => {
    expect(briefingSentence({ ...base, decisions: 0, unavailable: 0, reads: 4 })).toBe(
      "Nothing needs a decision this week, and three of four sources are reporting.",
    );
  });

  it("zero listed, one unavailable says what could be checked, not that nothing needs a decision", () => {
    const text = briefingSentence({ ...base, decisions: 0, unavailable: 1, reads: 4 });
    expect(text).toBe(
      "The three checks that could be loaded found nothing that needs a decision, and three of four sources are reporting.",
    );
    expect(text).not.toContain("Nothing needs a decision");
  });

  it("zero listed, one check could be loaded", () => {
    expect(briefingSentence({ ...base, decisions: 0, unavailable: 3, reads: 4 })).toBe(
      "The one check that could be loaded found nothing that needs a decision, and three of four sources are reporting.",
    );
  });

  it("zero listed, many unavailable (all of them)", () => {
    const text = briefingSentence({ ...base, decisions: 0, unavailable: 4, reads: 4 });
    expect(text).toBe(
      "None of the four checks could be loaded, so what needs a decision is not known, and three of four sources are reporting.",
    );
    expect(text.match(/\./g)).toHaveLength(1);
  });

  it("a single read that failed", () => {
    expect(briefingSentence({ ...base, decisions: 0, unavailable: 1, reads: 1 })).toBe(
      "The check could not be loaded, so what needs a decision is not known, and three of four sources are reporting.",
    );
  });

  it("listed decisions win over unavailable reads", () => {
    expect(briefingSentence({ ...base, decisions: 2, unavailable: 1, reads: 4 })).toBe(
      "Two things need a decision this week, and three of four sources are reporting.",
    );
  });
});

describe("briefingSentence", () => {
  it("is one sentence for every combination of zero, one and many", () => {
    const cases: [number, number, string][] = [
      [0, 0, "Nothing needs a decision this week, and no source is reporting yet."],
      [0, 1, "Nothing needs a decision this week, and one of four sources is reporting."],
      [1, 3, "One thing needs a decision this week, and three of four sources are reporting."],
      [3, 4, "Three things need a decision this week, and all four sources are reporting."],
    ];
    for (const [decisions, reporting, expected] of cases) {
      const text = briefingSentence({ decisions, sourcesReporting: reporting, sourcesTotal: 4 });
      expect(text).toBe(expected);
      expect(text.match(/\./g)).toHaveLength(1);
    }
  });
});

describe("spendSentence", () => {
  it("zero totals", () => {
    expect(spendSentence([], 7)).toBe("No spend has been recorded in the last 7 days.");
  });
  it("one total, with and without a basis", () => {
    expect(spendSentence([{ amount: "$12.50", basis: null }], 7)).toBe(
      "You spent $12.50 on AI in the last 7 days.",
    );
    expect(spendSentence([{ amount: "$12.50", basis: "estimated" }], 7)).toBe(
      "You spent $12.50 (estimated) on AI in the last 7 days.",
    );
  });
  it("many totals are listed, not added", () => {
    expect(
      spendSentence(
        [
          { amount: "$12.50", basis: "estimated" },
          { amount: "$9.25", basis: "invoiced" },
          { amount: "EUR 100", basis: null },
        ],
        7,
      ),
    ).toBe(
      "You spent $12.50 (estimated), $9.25 (invoiced) and EUR 100 on AI in the last 7 days, each counted on its own.",
    );
  });
  it("a window of one day reads correctly", () => {
    expect(spendSentence([], 1)).toBe("No spend has been recorded in the last day.");
  });
});

describe("unavailableSentence", () => {
  it("zero says nothing", () => expect(unavailableSentence(0, 4)).toBe(""));
  it("one", () => {
    expect(unavailableSentence(1, 4)).toBe(
      "One of four checks could not be loaded, so this list may be incomplete.",
    );
  });
  it("many", () => {
    expect(unavailableSentence(2, 4)).toBe(
      "Two of four checks could not be loaded, so this list may be incomplete.",
    );
    expect(unavailableSentence(4, 4)).toBe(
      "None of the four checks could be loaded, so this list may be incomplete.",
    );
  });
});

describe("sourcesCaption", () => {
  it("zero problems", () => expect(sourcesCaption(0, 0)).toBe("Every source is reporting"));
  it("one", () => {
    expect(sourcesCaption(1, 0)).toBe("One has stopped reporting");
    expect(sourcesCaption(0, 1)).toBe("One is not connected");
    expect(sourcesCaption(1, 1)).toBe("One has stopped reporting and one is not connected");
  });
  it("many", () => {
    expect(sourcesCaption(2, 0)).toBe("Two have stopped reporting");
    expect(sourcesCaption(0, 3)).toBe("Three are not connected");
  });
});

describe("first run and small templates", () => {
  it("progress text", () => {
    expect(progressText(0, 4)).toBe("0 of 4 sources connected");
    expect(progressText(1, 4)).toBe("1 of 4 sources connected");
    expect(progressText(3, 4)).toBe("3 of 4 sources connected");
  });
  it("first-run headline for zero, one and many", () => {
    expect(firstRunHeadline(0)).toBe("Connect one source and your estate appears.");
    expect(firstRunHeadline(1)).toBe(
      "One source is connected. Add the next one to fill in the picture.",
    );
    expect(firstRunHeadline(3)).toBe("Your sources are connected.");
  });
  it("plural words follow the count text, including the 'N+' form", () => {
    expect(pluralFor("0", "item", "items")).toBe("items");
    expect(pluralFor("1", "item", "items")).toBe("item");
    expect(pluralFor("3", "item", "items")).toBe("items");
    expect(pluralFor("3+", "item", "items")).toBe("items");
  });
  it("confirmation caption for zero, one and many", () => {
    expect(confirmationCaption("0")).toBe("None are waiting for your confirmation");
    expect(confirmationCaption("1")).toBe("1 is waiting for your confirmation");
    expect(confirmationCaption("4")).toBe("4 are waiting for your confirmation");
  });
});
