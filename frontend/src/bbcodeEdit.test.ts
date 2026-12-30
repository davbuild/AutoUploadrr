import { describe, expect, it } from "vitest";
import { TOOLS, link, list, replaceRange, sampleFill, wrap, youtube } from "./bbcodeEdit";
import { youtubeId } from "./youtube";

const tool = (id: string) => TOOLS.find((t) => t.id === id)!;

describe("youtubeId", () => {
  it("takes the id from every kind of address, or the bare id", () => {
    for (const text of ["SbP_OKg3rFs", "https://youtu.be/SbP_OKg3rFs", "https://www.youtube.com/watch?v=SbP_OKg3rFs", "https://www.youtube.com/watch?feature=x&v=SbP_OKg3rFs",
                        "https://www.youtube.com/embed/SbP_OKg3rFs", " SbP_OKg3rFs "]) expect(youtubeId(text), text).toBe("SbP_OKg3rFs");
  });
  it("says nothing for what is not a video", () => {
    expect(youtubeId("https://vimeo.com/123")).toBeNull();
    expect(youtubeId("hola mundo")).toBeNull();
    expect(youtubeId("")).toBeNull();
  });
});

describe("wrapping the selection", () => {
  it("wraps what is selected and keeps it selected", () => {
    const e = wrap("uno dos tres", 4, 7, "[b]", "[/b]", "texto");
    expect(e.value).toBe("uno [b]dos[/b] tres");
    expect(e.value.slice(e.start, e.end)).toBe("dos");
  });
  it("writes the example text, selected, when nothing is selected", () => {
    const e = tool("b").apply("ab", 1, 1);
    expect(e.value).toBe("a[b]texto[/b]b");
    expect(e.value.slice(e.start, e.end)).toBe("texto");
  });
  it("centres a block", () => {
    expect(tool("center").apply("{trailer}", 0, 9).value).toBe("[center]{trailer}[/center]");
  });
});

describe("links, videos and lists", () => {
  it("uses a selected address as the target of the link", () => {
    const e = link("ver https://example.org/a aquí", 4, 25);
    expect(e.value).toBe("ver [url=https://example.org/a]texto[/url] aquí");
    expect(e.value.slice(e.start, e.end)).toBe("texto");
  });
  it("uses a selected text as the link text and leaves the address to type", () => {
    const e = link("pulsa aquí", 6, 10);
    expect(e.value).toBe("pulsa [url=https://]aquí[/url]");
    expect(e.value.slice(e.start, e.end)).toBe("aquí");
  });
  it("turns a pasted YouTube address into the video id", () => {
    const e = youtube("https://youtu.be/SbP_OKg3rFs", 0, 28);
    expect(e.value).toBe("[youtube]SbP_OKg3rFs[/youtube]");
  });
  it("offers an id to replace when there is no selection", () => {
    const e = youtube("", 0, 0);
    expect(e.value).toBe("[youtube]ID_DEL_VIDEO[/youtube]");
    expect(e.value.slice(e.start, e.end)).toBe("ID_DEL_VIDEO");
  });
  it("makes one item per line", () => {
    expect(list("a\nb", 0, 3).value).toBe("[list]\n[*]a\n[*]b\n[/list]");
    expect(list("", 0, 0).value).toBe("[list]\n[*]elemento\n[/list]");
  });
});

describe("markers", () => {
  it("are inserted at the cursor, replacing the selection", () => {
    const e = replaceRange("[center][/center]", 8, 8, "{title}");
    expect(e.value).toBe("[center]{title}[/center]");
    expect(e.start).toBe(15);
  });
  it("are filled with examples for the preview, and unknown ones are left as typed", () => {
    expect(sampleFill("{title} ({year}) {nope}")).toBe("Título de ejemplo (2025) {nope}");
    expect(sampleFill("{trailer}")).toBe("[center][youtube]SbP_OKg3rFs[/youtube][/center]");
  });
});
