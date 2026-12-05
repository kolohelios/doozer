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
