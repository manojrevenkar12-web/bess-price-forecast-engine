import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import fixture from "../test/report.fixture.json";

afterEach(() => vi.restoreAllMocks());

function serve(body: unknown, ok = true) {
  vi.spyOn(globalThis, "fetch").mockResolvedValue({ ok, status: ok ? 200 : 404, json: async () => body } as Response);
}

describe("console", () => {
  it("shows a loading state, then the headline and a day", async () => {
    serve(fixture);
    render(<App />);
    expect(screen.getByRole("status")).toBeInTheDocument();
    expect(await screen.findByText(/held-out delivery days/)).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /the plan earned/ })).toBeInTheDocument();
  });

  it("explains a missing results file and retries", async () => {
    serve({}, false);
    render(<App />);
    expect(await screen.findByRole("alert")).toHaveTextContent("bpfe report");
    serve(fixture);
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/held-out delivery days/)).toBeInTheDocument();
  });

  it("switches sample days and reads a quarter-hour", async () => {
    serve(fixture);
    render(<App />);
    await screen.findByText(/held-out delivery days/);
    const days = screen.getAllByRole("radio").filter((r) => r.closest("[aria-label='Sample day']"));
    expect(days.length).toBeGreaterThan(1);
    await userEvent.click(days[1]!);
    expect(days[1]).toHaveAttribute("aria-checked", "true");
    const chart = screen.getByRole("img", { name: /the plan earned/ });
    chart.getBoundingClientRect = () => ({ left: 0, top: 0, width: 960, height: 400, right: 960, bottom: 400, x: 0, y: 0, toJSON: () => ({}) });
    fireEvent.pointerMove(chart, { clientX: 500, clientY: 100 });
    expect(screen.getByText(/80% band/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show the numbers" }));
    expect(within(screen.getAllByRole("table")[0]!).getAllByRole("row").length).toBeGreaterThan(90);
  });

  it("shows an empty state when the report has no sample days", async () => {
    serve({ ...fixture, days: [] });
    render(<App />);
    expect(await screen.findByText("No sample days in this report.")).toBeInTheDocument();
  });

  it("switches plans and tabs", async () => {
    serve(fixture);
    render(<App />);
    await screen.findByText(/held-out delivery days/);
    await userEvent.click(screen.getByRole("radio", { name: /Hedged plan/ }));
    expect(screen.getByRole("list", { name: /hedged plan/ })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "Drift" }));
    expect(await screen.findByText(/Prices are not stationary/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "Broken inputs" }));
    expect(await screen.findByText(/When an input feed breaks/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "Contract and data" }));
    expect(await screen.findByText("Eval contract")).toBeInTheDocument();
  });
});
