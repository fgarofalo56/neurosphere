import type { ReactElement } from "react";
import { PageTemplate } from "../../../design-system";
import { BudgetsPanel } from "./BudgetsPanel";
import { BudgetStatusPanel } from "./BudgetStatusPanel";
import { PriceSheetsPanel } from "./PriceSheetsPanel";

export const PRICING_STRINGS = {
  title: "Pricing and budgets",
  description: "Upload versioned price sheets and set spend budgets per domain.",
  descriptionHelp:
    "Upload versioned price sheets and set spend budgets per domain. Amounts are decimal strings; an unknown price is shown as unknown, never as zero.",
} as const;

export function PricingPage(): ReactElement {
  return (
    <PageTemplate
      title={PRICING_STRINGS.title}
      summary={PRICING_STRINGS.description}
      help={PRICING_STRINGS.descriptionHelp}
    >
      <PriceSheetsPanel />
      <BudgetStatusPanel />
      <BudgetsPanel />
    </PageTemplate>
  );
}
