import { describe, it, expect } from "vitest";
import { formatValue, getAqiColor, getAqiLabel, getAqiSlug, getHeatClass } from "@/constants/aqi";

describe("AQI categories", () => {
  it.each([
    [0, "good"], [50, "good"], [51, "satisfactory"], [100, "satisfactory"], [101, "moderate"], [200, "moderate"],
    [201, "poor"], [300, "poor"], [301, "very-poor"], [400, "very-poor"], [401, "severe"], [500, "severe"],
  ])("AQI %i is %s", (aqi, slug) => expect(getAqiSlug(aqi)).toBe(slug));

  it("never presents a missing value as clean air", () => {
    for (const missing of [null, undefined, NaN]) {
      expect(getAqiLabel(missing)).toBe("No data");
      expect(getAqiColor(missing)).not.toBe(getAqiColor(0));
      expect(formatValue(missing)).toBe("–");
      expect(getHeatClass(missing, "pm25")).toBe("heat-empty");
    }
  });
});

describe("heat map", () => {
  it("uses concentration bands, not AQI numbers", () => {
    expect(getHeatClass(95, "pm25")).toBe("heat-poor");
    expect(getHeatClass(95, "no2")).toBe("heat-moderate");
    expect(getHeatClass(300, "pm25")).toBe("heat-severe");
  });
});
