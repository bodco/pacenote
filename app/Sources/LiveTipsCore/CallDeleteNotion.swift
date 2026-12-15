import Foundation

// PB-6 "Delete a call everywhere", T7a: the Notion place (spec docs/specs/PB-6-delete-call-everywhere.md, 4.4 Notion).
// Pure logic over an injected transport, so the CoreChecks drive it with a fake; the app's adapter
// (LiveTips/CallDeleteNotionStep.swift) sends the requests through `NotionAPI.call`.
// - ownPage: GET /pages/{id}; in trash or archived is `alreadyGone`; a live page gets PATCH {"in_trash": true}.
// - sectionOnPMPage: the page is the PM's and is never written. Only Pacenote's recorded blocks are deleted
//   (GET /blocks/{id}, then DELETE /blocks/{id}) and its transcript sub-pages archived (GET, then PATCH in_trash), each
//   only while Notion says it is still on the call's page.
// - unconfirmed (or no kind): nothing is sent (owner decision D4: Open in Notion only).
// A 404 is never `alreadyGone`: an integration that lost access gets 404 too. It is `failed(noAccess)`, which the result
// sheet shows with the existing `callEdit.err.noAccess` text (T10a). Other answers are `failed` with Notion's text.

/// One answer of the Notion API as the step needs it.
public enum NotionReply {
    /// 2xx with the JSON body.
    case ok([String: Any])
    /// An HTTP error with Notion's message (`NotionAPI.call` throws it as an NSError of domain "Notion").
    case http(Int, String)
    /// No answer (offline, a timeout): the text of the error.
    case transport(String)
}

/// Sends one request to Notion and waits for the answer. Called on `DeleteStore.queue`, never on the main thread.
public protocol NotionDeleteTransport: AnyObject {
    func send(_ method: String, _ path: String, _ body: [String: Any]?) -> NotionReply
}

public enum CallDeleteNotion {
    /// The step's failure reasons. The result sheet maps `noAccess` to `callEdit.err.noAccess` (T10a).
    public static let noAccess = "no access to the Notion page"
    public static let notConnected = "Notion is not connected"
    public static let unconfirmed = "not confirmed as this call's page"
    public static let noIDs = "no Notion ids recorded for this call"
    public static let notOnPage = "not on the call's Notion page any more"
    public static let badAnswer = "unexpected answer from Notion"

    /// The Notion part of the journal (`DeleteIDs`), filled when the PM confirms. `blocksRecord` is the parsed
    /// `<stem>.notion-blocks.json` (`wrapup_notion.set_owned`): its `ids`, `footer` and `transcript_pages` are copied
    /// only for a section, and only when the record is of the same page. `legacy` ids are never copied: an older version
    /// left them and they cannot be told from the PM's own blocks.
    public static func journalIDs(_ ids: DeleteIDs, notionURL: String, kind: NotionKind, blocksRecord: [String: Any]?) -> DeleteIDs {
        var out = ids
        let page = CallDelete.notionID(notionURL)
        out.notionPageID = page; out.notionKind = kind; out.notionBlockIDs = []; out.notionSubpageIDs = []
        guard kind == .sectionOnPMPage, !page.isEmpty, let rec = blocksRecord,
              CallDelete.notionID(rec["page_id"] as? String ?? "") == page else { return out }
        func list(_ k: String) -> [String] {
            ((rec[k] as? [Any]) ?? []).compactMap { ($0 as? String).map(CallDelete.notionID) }.filter { !$0.isEmpty && $0 != page }
        }
        var blocks: [String] = []
        for id in list("ids") + list("footer") where !blocks.contains(id) { blocks.append(id) }
        out.notionBlockIDs = blocks
        out.notionSubpageIDs = list("transcript_pages").reduce(into: [String]()) { if !$0.contains($1) { $0.append($1) } }
        return out
    }

    /// The step itself. Nothing is sent for an unconfirmed page, a missing kind or a missing id.
    /// - deleted: something went to Notion's trash and nothing failed; alreadyGone: everything was in trash already;
    ///   failed: the first reason, the rest still ran (Retry runs the whole list again; what is gone reads as gone).
    public static func run(ids: DeleteIDs, transport t: NotionDeleteTransport) -> DeleteStepResult {
        guard let kind = ids.notionKind, kind != .unconfirmed else { return .failed(unconfirmed) }
        let page = CallDelete.notionID(ids.notionPageID)
        guard !page.isEmpty, page == ids.notionPageID.replacingOccurrences(of: "-", with: "").lowercased() else { return .failed(noIDs) }
        switch kind {
        case .ownPage:
            return item(t, get: "/pages/\(page)", write: ("PATCH", "/pages/\(page)", ["in_trash": true]), parent: nil)
        case .sectionOnPMPage:
            let blocks = ids.notionBlockIDs.map { ($0, true) }, subs = ids.notionSubpageIDs.map { ($0, false) }
            guard !(blocks + subs).isEmpty else { return .failed(noIDs) }
            var results: [DeleteStepResult] = []
            for (raw, isBlock) in blocks + subs {
                let id = CallDelete.notionID(raw)
                // a bad id, or the PM's page itself, is never sent: a section never writes the page
                guard !id.isEmpty, id != page else { results.append(.failed(id.isEmpty ? noIDs : notOnPage)); continue }
                results.append(isBlock
                    ? item(t, get: "/blocks/\(id)", write: ("DELETE", "/blocks/\(id)", nil), parent: page)
                    : item(t, get: "/pages/\(id)", write: ("PATCH", "/pages/\(id)", ["in_trash": true]), parent: page))
            }
            if let f = results.first(where: \.isFailed) { return f }
            return results.contains(.deleted) ? .deleted : .alreadyGone
        case .unconfirmed:
            return .failed(unconfirmed)
        }
    }

    /// One object: read it; in trash or archived is gone; with `parent`, it must still sit on that page; then the write.
    static func item(_ t: NotionDeleteTransport, get: String, write: (String, String, [String: Any]?), parent: String?) -> DeleteStepResult {
        let o: [String: Any]
        switch t.send("GET", get, nil) {
        case .ok(let body): o = body
        case let other: return failure(other)
        }
        guard let id = o["id"] as? String, !id.isEmpty else { return .failed(badAnswer) }
        if (o["in_trash"] as? Bool) == true || (o["archived"] as? Bool) == true { return .alreadyGone }
        if let parent {
            let p = (o["parent"] as? [String: Any])?["page_id"] as? String ?? ""
            guard CallDelete.notionID(p) == parent else { return .failed(notOnPage) }
        }
        let w = t.send(write.0, write.1, write.2)
        if case .ok = w { return .deleted }
        return failure(w)
    }

    static func failure(_ r: NotionReply) -> DeleteStepResult {
        switch r {
        case .ok: return .failed(badAnswer)
        case .http(404, _): return .failed(noAccess)
        case .http(let code, let msg): return .failed(msg.isEmpty ? "HTTP \(code)" : msg)
        case .transport(let msg): return .failed(msg.isEmpty ? badAnswer : msg)
        }
    }
}
