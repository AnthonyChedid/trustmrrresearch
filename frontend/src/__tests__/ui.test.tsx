import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { fmtNum, fmtUsd } from "../api";
import { RecommendationBadge, SeverityBadge, StatTile } from "../components/ui";
import { toCsv } from "../lib/csv";

describe("formatters", () => {
  it("formats USD and never shows missing as zero", () => {
    expect(fmtUsd(26000)).toBe("$26,000");
    expect(fmtUsd(null)).toBe("—");
    expect(fmtUsd(undefined)).toBe("—");
    expect(fmtNum(null)).toBe("—");
  });
});

describe("csv export", () => {
  it("keeps stable column order and escapes commas/quotes", () => {
    const csv = toCsv(
      [{ a: 'x"y', b: "1,2", c: null as unknown as string }],
      ["a", "b", "c"],
    );
    expect(csv.split("\n")[0]).toBe("a,b,c");
    expect(csv.split("\n")[1]).toBe('"x""y","1,2",');
  });
});

describe("badges", () => {
  it("renders recommendation with icon + label (never color alone)", () => {
    render(<RecommendationBadge value="buy" />);
    expect(screen.getByText("Buy")).toBeInTheDocument();
    render(<RecommendationBadge value={null} />);
    expect(screen.getByText("—")).toBeInTheDocument();
  });

  it("renders severity text", () => {
    render(<SeverityBadge value="critical" />);
    expect(screen.getByText(/critical/)).toBeInTheDocument();
  });
});

describe("stat tile", () => {
  it("shows label, value, hint", () => {
    render(<StatTile label="MRR" value="$5,600" hint="platform-verified" />);
    expect(screen.getByText("MRR")).toBeInTheDocument();
    expect(screen.getByText("$5,600")).toBeInTheDocument();
    expect(screen.getByText("platform-verified")).toBeInTheDocument();
  });
});
