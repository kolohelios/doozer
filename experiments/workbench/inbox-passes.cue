package workbench

inboxPasses: {
	label: "reading room pass collection"
	sources: {
		desk: #InboxSource & {
			kind: "document", anchor: "fixture://reading-room/desk-sign", scope: label
			text: "Normally, collect reserved reading room passes at the front desk."
		}
		access: #InboxSource & {
			kind: "document", anchor: "fixture://reading-room/pickup-note", scope: label
			text: "Collect reserved reading room passes at the front desk. If the reservation confirmation names the side desk, collect the pass there instead."
		}
	}
	claimRecords: [
		#Assertion & {id: "front-desk", text: sources.desk.text, scope: label, attribution: "expressed", evidence: [{source: "desk", quote: sources.desk.text}]},
		#Assertion & {id: "confirmed-pickup", text: sources.access.text, scope: label, attribution: "expressed", evidence: [{source: "access", quote: sources.access.text}]},
	]
	seed: #Patch & {
		baseRevision: 0
		operations: [for claim in claimRecords {{op: "add", assertion: claim}}]
		accounting: {
			desk: {mode: "represented", claims: ["front-desk"], reason: "Record the desk sign."}
			access: {mode: "represented", claims: ["confirmed-pickup"], reason: "Record the pickup note."}
		}
		rationale: "Record the two pickup notices."
	}
}
