package workbench

inboxKits: {
	label: "workshop kit checkout"
	sources: {
		desk: #InboxSource & {
			kind: "document", anchor: "fixture://workshop/desk-card", scope: label
			text: "Normally, return workshop kits to the checkout desk by closing."
		}
		loan: #InboxSource & {
			kind: "document", anchor: "fixture://workshop/loan-card", scope: label
			text: "Return workshop kits to the checkout desk by closing, unless a signed extension names a later return date."
		}
	}
	claimRecords: [
		#Assertion & {id: "desk-return", text: sources.desk.text, scope: label, attribution: "expressed", evidence: [{source: "desk", quote: sources.desk.text}]},
		#Assertion & {id: "signed-extension", text: sources.loan.text, scope: label, attribution: "expressed", evidence: [{source: "loan", quote: sources.loan.text}]},
	]
	seed: #Patch & {
		baseRevision: 0
		operations: [for claim in claimRecords {{op: "add", assertion: claim}}]
		accounting: {
			desk: {mode: "represented", claims: ["desk-return"], reason: "Record the desk card."}
			loan: {mode: "represented", claims: ["signed-extension"], reason: "Record the loan card."}
		}
		rationale: "Record the two cards as received."
	}
}
