package workbench

let standard = "During staffed hours, sealed parcels without a priority tag go on the green rack."
let priority = "During staffed hours, hand parcels with a priority tag directly to the desk attendant, even if they are sealed. Do not leave them on the green rack."
let cardText = "\(standard) \(priority)"
let parcelScope = "parcel desk staffed intake"
let citation = [{source: "card", quote: cardText}]
let rackClaim = #Assertion & {
	id:          "green-rack"
	text:        standard
	scope:       parcelScope
	attribution: "expressed"
	evidence:    citation
}
let deskClaim = #Assertion & {
	id:          "priority-handoff"
	text:        priority
	scope:       parcelScope
	attribution: "expressed"
	evidence:    citation
}
let rackParaphrase = #Assertion & {
	id:          "sealed-parcels"
	text:        "During staffed hours, place sealed parcels that have no priority tag on the green rack."
	scope:       parcelScope
	attribution: "expressed"
	evidence:    citation
}

#ParcelView: {
	claimRecords: [#Assertion, #Assertion, ...#Assertion]
	sources: card: #InboxSource & {
		kind:   "document"
		anchor: "fixture://parcel-desk/intake-card"
		scope:  parcelScope
		text:   cardText
	}
	seed: #Patch & {
		baseRevision: 0
		operations: [for claim in claimRecords {{op: "add", assertion: claim}}]
		accounting: card: {mode: "represented", claims: [for claim in claimRecords {claim.id}], reason: "Capture the intake card."}
		rationale: "Seed the parcel intake guidance."
	}
}

inboxParcelA: #ParcelView & {claimRecords: [rackClaim, deskClaim, rackParaphrase]}
inboxParcelB: #ParcelView & {claimRecords: [rackClaim, deskClaim]}
