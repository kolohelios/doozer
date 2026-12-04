package workbench

let bookingScope = "unpaid room booking changes"
let guideText = "To change an unpaid room booking, use the booking portal only if the session starts in more than 30 minutes."
let noticeEarly = "If more than 30 minutes remain before the session begins, change your unpaid room booking in the booking portal."
let noticeLate = "With 30 minutes or less before the session begins, ask the front desk to change an unpaid room booking. Do not change it in the booking portal."
let fromGuide = #Assertion & {
	id:          "portal-guide"
	text:        guideText
	scope:       bookingScope
	attribution: "expressed"
	evidence: [{source: "guide", quote: guideText}]
}
let fromNotice = #Assertion & {
	id:          "portal-notice"
	text:        noticeEarly
	scope:       bookingScope
	attribution: "expressed"
	evidence: [{source: "notice", quote: noticeEarly}]
}
let atCutoff = #Assertion & {
	id:          "desk-cutoff"
	text:        noticeLate
	scope:       bookingScope
	attribution: "expressed"
	evidence: [{source: "notice", quote: noticeLate}]
}

#BookingView: {
	claimRecords: [#Assertion, #Assertion, ...#Assertion]
	sources: {
		guide: #InboxSource & {
			kind:   "document"
			anchor: "fixture://room-booking/change-guide"
			scope:  bookingScope
			text:   guideText
		}
		notice: #InboxSource & {
			kind:   "document"
			anchor: "fixture://room-booking/desk-notice"
			scope:  bookingScope
			text:   "\(noticeEarly) \(noticeLate)"
		}
	}
	seed: #Patch & {
		baseRevision: 0
		operations: [for claim in claimRecords {{op: "add", assertion: claim}}]
		accounting: {
			for key, _ in sources {
				"\(key)": {
					mode: "represented"
					claims: [for claim in claimRecords for citation in claim.evidence if citation.source == key {claim.id}]
					reason: "Capture the booking change instructions."
				}
			}
		}
		rationale: "Seed the room booking guidance."
	}
}

inboxBookingA: #BookingView & {claimRecords: [atCutoff, fromGuide, fromNotice]}
inboxBookingB: #BookingView & {claimRecords: [atCutoff, fromGuide]}
