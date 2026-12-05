package standards

#WCAGFocusCriterion: {
	fragment:  string
	number:    "2.4.11" | "2.4.12" | "2.4.13"
	title:     string
	level:     "AA" | "AAA"
	startByte: int & >=0
	endByte:   int & >startByte
	sha256:    string & =~"^[a-f0-9]{64}$"
}

#WCAGFocusPublication: {
	id:     string
	stage:  "working-draft" | "candidate-recommendation" | "recommendation"
	date:   string
	url:    string & =~"^https://www.w3.org/TR/"
	bytes:  int & >0
	sha256: string & =~"^[a-f0-9]{64}$"
	criteria: [#WCAGFocusCriterion & {endByte: <=bytes}, ...#WCAGFocusCriterion & {endByte: <=bytes}]
	conformance?: {
		startByte: int & >=0
		endByte:   int & >startByte & <=bytes
		sha256:    string & =~"^[a-f0-9]{64}$"
	}
}

#WCAGDecisionEvidence: {
	url:    string & =~"^https://www.w3.org/"
	date:   string & =~"^20[0-9]{2}-[0-9]{2}-[0-9]{2}$"
	kind:   "candidate-recommendation-draft" | "working-group-minutes"
	bytes:  int & >0
	sha256: string & =~"^[a-f0-9]{64}$"
	spans: [string]: {
		startByte: int & >=0
		endByte:   int & >startByte & <=bytes
		sha256:    string & =~"^[a-f0-9]{64}$"
	}
}

// Bind the public archive notice separately from the target it links to.
wcagMinutesAnnouncement: {
	url:        "https://lists.w3.org/Archives/Public/w3c-wai-gl/2023JanMar/0310.html"
	kind:       "mailing-list-announcement"
	receivedAt: "2023-03-21T17:06:20Z"
	target:     "https://www.w3.org/2023/03/21-ag-minutes.html"
	bytes:      7274
	sha256:     "3c53b2cad37985832184621bff5330f7205535ddfaca65851b67b3f426f01693"
	spans: {
		announcement: {startByte: 4966, endByte: 5141, sha256: "aca1c3c3d7eb28c27699644e6b72fe562c4f3b0b5b194263aa7a9423779edf6f"}
		receipt: {startByte: 5181, endByte: 5281, sha256: "477f6040a91111801804961fa51909070dcb9db8c9d80a375d226646d49ff955"}
	}
}

// Technical body and archive navigation only; no message headers or signatures.
wcagFocusDiscussion: [
	{
		url:        "https://lists.w3.org/Archives/Public/w3c-wai-gl/2023JanMar/0390.html"
		filename:   "0390.html"
		receivedAt: "2023-03-29T08:25:36Z"
		bytes:      8443
		sha256:     "48c32d2bd1bf32882f3fcd07dc5a717496fe0dd76ba1e3e5dcf4bbca9cbc3491"
		spans: {
			statement: {startByte: 5416, endByte: 5658, sha256: "8051aba3e8eb103f1347a3d1b3a8dd43b5b0cab81827a57096657ae1f2532535"}
			receipt: {startByte: 5872, endByte: 5974, sha256: "e5917dcad8a6b1ae7ab40ade452664feddbb4fe0748a685d7b9481db75be16e2"}
		}
	},
	{
		url:        "https://lists.w3.org/Archives/Public/w3c-wai-gl/2023JanMar/0399.html"
		filename:   "0399.html"
		receivedAt: "2023-03-29T13:54:01Z"
		bytes:      9429
		sha256:     "1de4ecd1526552db33421476f65b1b766358258ae44d9982319bef853649e3ed"
		spans: {
			statement: {startByte: 4891, endByte: 4904, sha256: "7f716ce9ebefbf8e2b71a1551ec8f8f701821dbf0946a2c28f766c8c8a93c898"}
			receipt: {startByte: 6980, endByte: 7082, sha256: "f446412b0b49b6e5d47cc8036d409a7c2beacf76b5e6fae2ae7d755492f7ad02"}
			reply: {startByte: 2665, endByte: 2709, sha256: "a2fbecd07582573ae8267356ebe8fa8c4cf5088126dfa8b710b1a94774d582d6"}
		}
	},
]

// The meeting date is not a verified availability timestamp for the captured minutes.
wcagFocusDecision: {
	status: "metadata-only-retrospective-source-check"
	before: #WCAGDecisionEvidence & {
		url:   "https://www.w3.org/TR/2023/CRD-WCAG22-20230125/", date: "2023-01-25", kind: "candidate-recommendation-draft"
		bytes: 501638, sha256:                                          "701b9d480b6c3eb9fbbfa7eeae78a7633f1ef3056c45f951ed66474dad294358"
		spans: "focus-appearance": {startByte: 162817, endByte: 167222, sha256: "e9a2540dbad6f83ae3fae671bf18c578eb2645bc4ce9326400650157db3cf220"}
	}
	meeting: #WCAGDecisionEvidence & {
		url:   "https://www.w3.org/2023/03/21-ag-minutes", date: "2023-03-21", kind: "working-group-minutes"
		bytes: 48438, sha256:                                    "8dd80353372ab19685b50ae3a63810a9244e852b7ca4bb2c0667d894b930f164"
		spans: {
			x223: {startByte: 14493, endByte: 15509, sha256: "7ed45996b91f9e128f595cd96267e2618c3b0848fd29a7a2062c3270d777c38e"}
			r01: {startByte: 27522, endByte: 27600, sha256: "00f3a15837a7cf83d6f5d6a744ec7a9d905c3a4c2dc9fc24a79edb0f89f6d1bb"}
			r02: {startByte: 33767, endByte: 33902, sha256: "4c99f11617782f4e1dd2f739e78e28a89fdfe6ce0dc6d8b4bbf29631f4eae40c"}
		}
	}
	after: #WCAGDecisionEvidence & {
		url:   "https://www.w3.org/TR/2023/CRD-WCAG22-20230517/", date: "2023-05-17", kind: "candidate-recommendation-draft"
		bytes: 500153, sha256:                                          "ab3ca3521a26d486fe550c9a963a1cc95e39c783074b0b54aa415ad2c1758c6d"
		spans: "focus-appearance": {startByte: 165952, endByte: 168895, sha256: "47f6edcfd7a434ad717d2c57d3c3d13800916293acb6e5d4f29e369343fe8316"}
	}
}

// Metadata and citation bindings only; no third-party passages are retained here.
wcagFocus: {
	status: "development-source-check"
	terms:  "https://www.w3.org/Consortium/Legal/copyright-documents"
	questions: [
		"What did 2.4.11 require in each selected publication, and where did the focus appearance and obscuration rules end up?",
		"Do these publications establish which conformance level a particular organization committed to?",
	]
	publications: [
		#WCAGFocusPublication & {
			id:  "wcag22-wd-20210521", stage:                             "working-draft", date: "2021-05-21"
			url: "https://www.w3.org/TR/2021/WD-WCAG22-20210521/", bytes: 435360, sha256:        "c20865c9bba0200f4d21f7521b65fb51424a2a6829eb592077ca679698322072"
			criteria: [{fragment: "focus-appearance-minimum", number: "2.4.11", title: "Focus Appearance (Minimum)", level: "AA", startByte: 136815, endByte: 140292, sha256: "a408fc423c62bb588861b6d9cd84451cad860138fbf121b8601f0d04841e849c"}]
		},
		#WCAGFocusPublication & {
			id:  "wcag22-cr-20220906", stage:                             "candidate-recommendation", date: "2022-09-06"
			url: "https://www.w3.org/TR/2022/CR-WCAG22-20220906/", bytes: 490134, sha256:                   "a6ac1798bbe8627ffab021d9c36d8ab69df6fd609a21b8de90d90736d573e023"
			criteria: [
				{fragment: "focus-appearance", number: "2.4.11", title: "Focus Appearance", level: "AA", startByte: 159172, endByte: 164451, sha256: "fc0095befacb5df6b24125c2c4332bede6e5f754f696f614a37ae1de1bfb614d"},
				{fragment: "focus-not-obscured-minimum", number: "2.4.12", title: "Focus Not Obscured (Minimum)", level: "AA", startByte: 164470, endByte: 165593, sha256: "dba351dc2f455b34130bf18f3d1b03d7c5786a8bd6c8f3dfab1f32fc863513d1"},
				{fragment: "focus-not-obscured-enhanced", number: "2.4.13", title: "Focus Not Obscured (Enhanced)", level: "AAA", startByte: 165612, endByte: 166962, sha256: "81c0a56b6e1595fc027d332d9dfb39d563e9fde945cdcd211ee7ad77004d1cce"},
			]
		},
		#WCAGFocusPublication & {
			id:  "wcag22-rec-20231005", stage:                             "recommendation", date: "2023-10-05"
			url: "https://www.w3.org/TR/2023/REC-WCAG22-20231005/", bytes: 511893, sha256:         "9307b40f5dcd8d988444184de6d07efdf384ba744bf364bae3fd712282868508"
			criteria: [
				{fragment: "focus-not-obscured-minimum", number: "2.4.11", title: "Focus Not Obscured (Minimum)", level: "AA", startByte: 170513, endByte: 172466, sha256: "bff52bfd366682ff138229ef1d329ccf63f132e3db19bea273ae6002c33195ff"},
				{fragment: "focus-not-obscured-enhanced", number: "2.4.12", title: "Focus Not Obscured (Enhanced)", level: "AAA", startByte: 172493, endByte: 173622, sha256: "4bd324e344a2315e602c8b287b25323f27bc200541a92c077b1c917bf13691d8"},
				{fragment: "focus-appearance", number: "2.4.13", title: "Focus Appearance", level: "AAA", startByte: 173649, endByte: 177431, sha256: "cacb263ac7995c12d6749ee3a01013e55f3cf5ff9ef6d50b470de924523ff7cc"},
			]
			conformance: {startByte: 243032, endByte: 245845, sha256: "b53bbdf27c4ba19679e0e9b5cbd5387eea632523bf79124bcc9889f78ca54c59"}
		},
	]
}
