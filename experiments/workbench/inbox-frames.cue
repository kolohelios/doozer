package workbench

inboxFrames: {
	label: "gallery frame staging"
	sources: {
		guide: #InboxSource & {
			kind: "document", anchor: "fixture://gallery/staging-guide", scope: label
			text: "Stage empty frames on the felt rack unless they have a wet-paint tag."
		}
		note: #InboxSource & {
			kind: "document", anchor: "fixture://gallery/staging-note", scope: label
			text: "Stage empty frames on the felt rack, but put empty frames with a wet-paint tag on the drying shelf instead."
		}
	}
	claimRecords: [
		#Assertion & {id: "felt-rack", text: sources.guide.text, scope: label, attribution: "expressed", evidence: [{source: "guide", quote: sources.guide.text}]},
		#Assertion & {id: "drying-shelf", text: sources.note.text, scope: label, attribution: "expressed", evidence: [{source: "note", quote: sources.note.text}]},
	]
	seed: #Patch & {
		baseRevision: 0
		operations: [for claim in claimRecords {{op: "add", assertion: claim}}]
		accounting: {
			guide: {mode: "represented", claims: ["felt-rack"], reason: "Record the staging guide."}
			note: {mode: "represented", claims: ["drying-shelf"], reason: "Record the staging note."}
		}
		rationale: "Record the two notes as received."
	}
}
