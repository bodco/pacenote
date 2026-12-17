import Foundation

/// PB-122-int-H (BUG L): the codes `python -m livetips_m0.followup` answers with in `error` instead of an OS message.
public enum FollowUpErrors {
    /// The call's transcript is not on this Mac: a project on the Pacenote server wipes a call's files once the server
    /// confirmed them. The page restores them from the server when it opens; the draft is written from that copy.
    public static let transcriptMissing = "transcript_missing"
}
