// W15 (parity A17): the link chips and the Link downloader's pin tool.
import { describe, expect, it } from "vitest";
import { linkSource } from "../src/transcribe";
import { inSums, newerYtdlp, ytdlpUrl } from "../scripts/lock-core.mjs";

describe("a link", () => {
  it("is named by its site, and only a web address counts", () => {
    expect(["https://drive.google.com/file/d/1/view", "https://youtu.be/a", "https://m.youtube.com/watch?v=a", "https://vimeo.com/1",
      "https://www.dropbox.com/s/x/a.mp3", "https://example.com/a.mp3"].map(linkSource)).toEqual(["drive", "youtube", "youtube", "vimeo", "dropbox", "direct"]);
    expect(["", "abc", "file:///C:/a.mp3", "javascript:alert(1)", "https://a b"].map(linkSource)).toEqual(["", "", "", "", ""]);
    expect(linkSource("https://notyoutube.com/x")).toBe("direct");
  });
});

describe("the Link downloader's pin", () => {
  it("moves only to a newer release whose checksum the release lists", () => {
    expect(newerYtdlp("2026.12.12", "2027.01.05")).toBe(true);
    expect(newerYtdlp("2026.12.12", "2026.12.12.1")).toBe(true);
    for (const v of ["2026.12.12", "2026.11.30", "latest", "../2027.01.01"]) expect(newerYtdlp("2026.12.12", v), v).toBe(false);
    const sha = "a".repeat(64);
    expect(inSums(`${"b".repeat(64)}  yt-dlp\n${sha}  yt-dlp.exe\n`, sha, "yt-dlp.exe")).toBe(true);
    expect(inSums(`${sha}  yt-dlp_x86.exe\n`, sha, "yt-dlp.exe")).toBe(false);
    expect(ytdlpUrl("2027.01.05")).toBe("https://github.com/yt-dlp/yt-dlp/releases/download/2027.01.05/yt-dlp.exe");
  });
});
