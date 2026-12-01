package workbench

inboxMaps: {
	label: "exhibit map returns"
	sources: {
		sign: #InboxSource & {
			kind: "document", anchor: "fixture://exhibit/map-sign", scope: label
			text: "Normally, return borrowed exhibit maps to the lobby basket."
		}
		card: #InboxSource & {
			kind: "document", anchor: "fixture://exhibit/map-card", scope: label
			text: "Return borrowed exhibit maps to the lobby basket unless the map has a large-print sleeve. Return maps with that sleeve to the information counter instead."
		}
	}
	claimRecords: [
		#Assertion & {id: "basket-default", text: sources.sign.text, scope: label, attribution: "expressed", evidence: [{source: "sign", quote: sources.sign.text}]},
		#Assertion & {id: "sleeve-exception", text: sources.card.text, scope: label, attribution: "expressed", evidence: [{source: "card", quote: sources.card.text}]},
	]
	seed: #Patch & {
		baseRevision: 0
		operations: [for claim in claimRecords {{op: "add", assertion: claim}}]
		accounting: {
			sign: {mode: "represented", claims: ["basket-default"], reason: "Record the return sign."}
			card: {mode: "represented", claims: ["sleeve-exception"], reason: "Record the return card."}
		}
		rationale: "Record both return instructions."
	}
}
