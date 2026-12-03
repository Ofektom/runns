import { describe, expect, it } from "vitest";

import { loadAllowlist, normalise, runsOffenders } from "../scripts/check-copy.mjs";

const allow: Set<string> = loadAllowlist();
const hits = (src: string) => (runsOffenders(src, "x.tsx", allow) as Array<{ text: string }>).map((h) => h.text);

describe("check:copy runs rule", () => {
  it("allows the slang headline, also with <Slang> and a line break", () => {
    expect(hits(`const a = <h1>Your market <Slang>runs</Slang>,<br />done for you</h1>;`)).toEqual([]);
    expect(hits(`const t = "Your market runs, done for you.";`)).toEqual([]);
    expect(hits(`const a = <h2>Send market <Slang>runs</Slang> to family in Uyo</h2>;`)).toEqual([]);
  });

  it("flags run/runs anywhere else, in text, strings and templates", () => {
    expect(hits(`const a = <p>Your runs, wallet and profile</p>;`)).toHaveLength(1);
    expect(hits(`const s = "212 runs";`)).toEqual(["212 runs"]);
    expect(hits("const s = `Start my market run ${x}`;")).toHaveLength(1);
    expect(hits(`const a = <button aria-label="Run it">x</button>;`)).toHaveLength(1);
  });

  it("ignores identifiers, comments, class names, query keys and the brand", () => {
    expect(hits(`// one run per order\nconst runType = order.run_type; const k = { queryKey: ["run"] };`)).toEqual([]);
    expect(hits(`const a = <div className="run">Runns</div>;`)).toEqual([]);
  });

  it("normalises entities, spaces and end punctuation", () => {
    expect(normalise("  Your market&nbsp;runs,   done for you. ")).toBe("your market runs, done for you");
  });
});
