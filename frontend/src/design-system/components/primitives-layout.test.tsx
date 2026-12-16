import { cleanup, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { axe } from "vitest-axe";
import { PageHeader } from "../page";
import { getUiLayout } from "../layouts";
import { getUiStyle } from "../styles";
import {
  DataTable,
  EmptyStateWithNext,
  ErrorState,
  KpiCard,
  LoadingState,
  StatusPill,
} from "./index";
import { EntityName } from "./EntityName";
import { HelpPopover } from "./HelpPopover";
import {
  NEW_LAYOUTS,
  TEST_LAYOUTS,
  TEST_MODES,
  renderInLayout,
  resetLayoutStore,
} from "./layoutTestSupport";

afterEach(() => {
  cleanup();
  resetLayoutStore();
});

interface Row {
  readonly id: string;
  readonly name: string;
}

function Sample(): React.ReactElement {
  return (
    <main>
      <PageHeader
        title="Estate"
        summary="Every agent in the selected domain."
        help={<span>Counts include sandbox agents.</span>}
      />
      <KpiCard label="Agents" value="12" />
      <KpiCard label="Spend" state="loading" />
      <KpiCard label="Coverage" state="no-data" next={{ label: "Connect a source", to: "/c" }} />
      <KpiCard label="Violations" state="error" onRetry={() => undefined} />
      <DataTable<Row>
        label="Agents"
        columns={[{ key: "n", header: "Name", render: (r) => r.name }]}
        rows={[{ id: "a", name: "Billing assistant" }]}
        getRowId={(r) => r.id}
      />
      <EmptyStateWithNext title="No policies yet" next={{ label: "Add a policy", to: "/p" }} />
      <LoadingState variant="card" />
      <ErrorState title="Could not load" variant="inline" onRetry={() => undefined} />
      <StatusPill label="Waiting for approval" tone="pending" />
      <EntityName name="Billing assistant" id="commercial:acme:prod:agent:billing" kind="agent" />
      <HelpPopover label="About agents">Caveat</HelpPopover>
    </main>
  );
}

describe("primitives render in every layout and mode", () => {
  for (const layoutId of TEST_LAYOUTS) {
    for (const mode of TEST_MODES) {
      it(`${layoutId} / ${mode}: every primitive renders and axe finds nothing serious`, async () => {
        const { container } = renderInLayout(layoutId, mode, <Sample />);
        expect(container.querySelector("[data-ui-layout]")?.getAttribute("data-ui-layout")).toBe(
          layoutId,
        );
        expect(container.querySelectorAll('[data-slot="kpi-card"]')).toHaveLength(4);
        expect(container.querySelector('[data-slot="data-table"]')).not.toBeNull();
        expect(container.querySelector('[data-slot="empty-state"]')).not.toBeNull();
        expect(
          container.querySelector('[data-slot="status-pill"][data-tone="pending"]'),
        ).not.toBeNull();
        expect(container.querySelector('[data-slot="entity-id"]')).not.toBeNull();
        expect(screen.getByRole("button", { name: "About this page" })).toBeTruthy();
        const blocking = (await axe(container)).violations.filter(
          (v) => v.impact === "serious" || v.impact === "critical",
        );
        expect(blocking.map((v) => v.id)).toEqual([]);
      });
    }
  }
});

describe("variants come from the layout's data", () => {
  it("DataTable density follows the layout; classic defers to the UI style", () => {
    const rows = [{ id: "a", name: "x" }] as const;
    const columns = [{ key: "n", header: "Name", render: (r: Row) => r.name }];
    for (const layoutId of NEW_LAYOUTS) {
      const { container } = renderInLayout(
        layoutId,
        "light",
        <DataTable<Row> label="t" columns={columns} rows={rows} getRowId={(r) => r.id} />,
      );
      expect(
        container.querySelector('[data-slot="data-table"]')?.getAttribute("data-density"),
      ).toBe(getUiLayout(layoutId).density);
      cleanup();
      resetLayoutStore();
    }
    // Classic: the default style (enterprise-fluent) is comfortable; the layout adds nothing.
    const { container } = renderInLayout(
      "classic",
      "light",
      <DataTable<Row> label="t" columns={columns} rows={rows} getRowId={(r) => r.id} />,
    );
    expect(container.querySelector('[data-slot="data-table"]')?.getAttribute("data-density")).toBe(
      getUiStyle("enterprise-fluent").density,
    );
  });

  it("the page title uses the layout's display stack; classic sets none", () => {
    const { container } = renderInLayout("briefing", "light", <PageHeader title="Briefing" />);
    const h1 = container.querySelector("h1");
    expect(h1?.style.fontFamily).toContain("Charter");
    cleanup();
    resetLayoutStore();
    const classic = renderInLayout("classic", "light", <PageHeader title="Classic" />);
    expect(classic.container.querySelector("h1")?.getAttribute("style")).toBeNull();
  });
});

describe("pending status pill", () => {
  it("has its own tone and the label is the accessible text", () => {
    renderInLayout("classic", "light", <StatusPill label="Waiting for approval" tone="pending" />);
    const pill = screen.getByText("Waiting for approval");
    expect(pill.getAttribute("data-tone")).toBe("pending");
    expect(pill.textContent).toBe("Waiting for approval");
  });
});

describe("loading and error variants", () => {
  it("LoadingState inline is one short line and card adds a title line", () => {
    const inline = renderInLayout("classic", "light", <LoadingState variant="inline" />);
    expect(inline.container.querySelectorAll('[data-slot="loading-state"] > *')).toHaveLength(1);
    cleanup();
    resetLayoutStore();
    const card = renderInLayout("classic", "light", <LoadingState variant="card" rows={2} />);
    expect(card.container.querySelectorAll('[data-slot="loading-state"] > *')).toHaveLength(3);
  });

  it("default LoadingState and ErrorState are unchanged (no variant attribute)", () => {
    const { container } = renderInLayout(
      "classic",
      "light",
      <>
        <LoadingState />
        <ErrorState title="Boom" />
      </>,
    );
    expect(
      container.querySelector('[data-slot="loading-state"]')?.hasAttribute("data-variant"),
    ).toBe(false);
    expect(container.querySelector('[data-slot="error-state"]')?.hasAttribute("data-variant")).toBe(
      false,
    );
  });
});
