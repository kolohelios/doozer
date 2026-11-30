package workbench

inboxReturns: {
	standard: "Put standard returns on the blue cart."
	oversize: "Oversized returns go on the side shelf, not on the blue cart."
	sources: {
		card: #InboxSource & {
			kind:   "document"
			anchor: "fixture://library/returns-card"
			scope:  "library returns sorting"
			text:   "\(standard) \(oversize)"
		}
	}
	claimRecords: [
		#Assertion & {id: "blue-cart", text: standard, scope: sources.card.scope, attribution: "expressed", evidence: [{source: "card", quote: standard}]},
		#Assertion & {id: "standard-returns", text: "The blue cart is the place for standard returns.", scope: sources.card.scope, attribution: "expressed", evidence: [{source: "card", quote: standard}]},
		#Assertion & {id: "oversized-returns", text: oversize, scope: sources.card.scope, attribution: "expressed", evidence: [{source: "card", quote: oversize}]},
	]
	seed: #Patch & {
		baseRevision: 0
		operations: [for claim in claimRecords {{op: "add", assertion: claim}}]
		accounting: card: {mode: "represented", claims: [for claim in claimRecords {claim.id}], reason: "Capture the sorting card."}
		rationale: "Seed the recorded returns guidance."
	}
}
