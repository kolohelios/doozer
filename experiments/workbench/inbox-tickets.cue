package workbench

inboxTickets: {
	sources: {
		card: #InboxSource & {
			kind:   "document"
			anchor: "fixture://museum/ticket-sorting"
			scope:  "museum ticket sorting"
			text:   "Before noon, put punched tickets in the front tray. From noon onward, put punched tickets in the archive tray."
		}
	}
	claimRecords: [
		#Assertion & {id: "morning-tray", text: "Before noon, put punched tickets in the front tray.", scope: "museum ticket sorting before noon", attribution: "expressed", evidence: [{source: "card", quote: sources.card.text}]},
		#Assertion & {id: "later-tray", text: "From noon onward, put punched tickets in the archive tray.", scope: "museum ticket sorting from noon onward", attribution: "expressed", evidence: [{source: "card", quote: sources.card.text}]},
	]
	seed: #Patch & {
		baseRevision: 0
		operations: [for claim in claimRecords {{op: "add", assertion: claim}}]
		accounting: card: {mode: "represented", claims: [for claim in claimRecords {claim.id}], reason: "Capture the sorting card."}
		rationale: "Record the ticket-sorting instructions."
	}
}
