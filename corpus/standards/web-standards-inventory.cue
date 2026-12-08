package standards

#WebScoutArtifact: {
	id:        string
	kind:      "working-draft" | "candidate-recommendation" | "published-rfc" | "internet-draft" | "merged-source" | "published-specification" | "final-pep" | "specification-source"
	dateLabel: string
	url:       string & =~"^https://"
	bytes:     int & >0
	sha256:    string & =~"^[a-f0-9]{64}$"
}

#WebScoutCandidate: {
	id: string
	artifacts: [#WebScoutArtifact, #WebScoutArtifact, ...#WebScoutArtifact]
	locators: [string & =~"^https://", ...string & =~"^https://"]
	reuseReference: string & =~"^https://"
	questions: [string, string]
}

// External metadata only. Date labels identify artifacts, not proven visibility cutoffs.
webStandardsScout: {
	status:      "metadata-only-not-a-replay-or-reuse-approval"
	inspectedOn: "2026-12-05"
	candidates: [...#WebScoutCandidate] & [
		{
			id: "css-cascade-layer-order"
			artifacts: [
				{id: "css-cascade-5-wd-20210119", kind: "working-draft", dateLabel: "19 January 2021", url: "https://www.w3.org/TR/2021/WD-css-cascade-5-20210119/", bytes: 241943, sha256: "e397aa958eea75ea4063b7af7e9e0edb198538a2cb33f6cbc189accf369b0d26"},
				{id: "css-cascade-5-cr-20220113", kind: "candidate-recommendation", dateLabel: "13 January 2022", url: "https://www.w3.org/TR/2022/CR-css-cascade-5-20220113/", bytes: 328235, sha256: "1fe27cdb69e4990a801bdad630d4bea755b4d472ff9aa23bf07f743056a3a2a1"},
			]
			locators: ["https://www.w3.org/TR/2022/CR-css-cascade-5-20220113/#cascade-layering", "https://github.com/w3c/csswg-drafts/issues/4971"]
			reuseReference: "https://www.w3.org/Consortium/Legal/2015/copyright-software-and-document"
			questions: [
				"For declarations in the same origin and context, which of two layers wins for normal declarations? Which wins if both are important? Did this change between the selected publications?",
				"Do the selected publications establish which deployed browser versions follow that layer ordering?",
			]
		},
		{
			id: "http-cache-must-understand"
			artifacts: [
				{id: "rfc7234", kind: "published-rfc", dateLabel: "June 2014", url: "https://www.rfc-editor.org/rfc/rfc7234.txt", bytes: 90647, sha256: "1d084238ae6692d1e3322fa0850dbb9596812332d92b76d9a815c5ed9b600dea"},
				{id: "draft-cache-13", kind: "internet-draft", dateLabel: "14 December 2020 (header)", url: "https://www.ietf.org/archive/id/draft-ietf-httpbis-cache-13.txt", bytes: 99331, sha256: "9f26db833689d94b437f3d93a6f58760837701e4207f766b4eff970b978d0ab8"},
				{id: "draft-cache-19", kind: "internet-draft", dateLabel: "10 September 2021 (header)", url: "https://www.ietf.org/archive/id/draft-ietf-httpbis-cache-19.txt", bytes: 108946, sha256: "2f1f8e6602d9b9c599325ba467f2a5cbefc81155c7b2316671d64c157cc3907d"},
				{id: "rfc9111", kind: "published-rfc", dateLabel: "June 2022", url: "https://www.rfc-editor.org/rfc/rfc9111.txt", bytes: 84477, sha256: "aeb52adb3279d5f23dae34f68af11bd5cef0a0aff7ffcd014c9ca93c5302cf3e"},
			]
			locators: ["https://www.rfc-editor.org/rfc/rfc9111.html#name-must-understand", "https://datatracker.ietf.org/doc/draft-ietf-httpbis-cache/history/"]
			reuseReference: "https://trustee.ietf.org/license-info"
			questions: [
				"What does RFC 9111 say about ignoring no-store when must-understand is also present, and is the same exception stated in the selected earlier draft?",
				"Do the selected standards establish that a particular deployed intermediary will apply the exception?",
			]
		},
		{
			id: "html-dialog-closedby"
			artifacts: [
				{id: "html-10737-merge", kind: "merged-source", dateLabel: "15 January 2025 (merge)", url: "https://raw.githubusercontent.com/whatwg/html/8029d4f2782f78fd23540484d960f8ba25798600/source", bytes: 7313709, sha256: "039d9b00da83bf6fc50d5232aed24b761def44587a5c0e3e88b2dc67e9e4e5c4"},
				{id: "html-11015-merge", kind: "merged-source", dateLabel: "27 February 2025 (merge)", url: "https://raw.githubusercontent.com/whatwg/html/ec17802cdff3122c9a0e20a393d134ab61c98763/source", bytes: 7335962, sha256: "643f27b655f9bb07c1bf270987f0a344b95bb8e0c41e88f788bea13d75058c68"},
				{id: "html-11326-merge", kind: "merged-source", dateLabel: "27 August 2025 (merge)", url: "https://raw.githubusercontent.com/whatwg/html/4e71f6ea6f042afec2f1be6408cba46d0fdfc2a4/source", bytes: 7423920, sha256: "019e8ce1c72f1b90b3bf994367047fb89ec89794ce1bab4c33bb1c9cbce5dd31"},
			]
			locators: ["https://github.com/whatwg/html/pull/10737", "https://github.com/whatwg/html/pull/11015", "https://github.com/whatwg/html/pull/11326"]
			reuseReference: "https://whatwg.org/ipr-policy"
			questions: [
				"What does the closedBy IDL getter return in the selected January and February source versions? Distinguish the getter from the attribute and the actual dismissal behavior.",
				"Do the merge snapshots establish when a named browser shipped the changed getter?",
			]
		},
		{
			id: "commonmark-textarea-block"
			artifacts: [
				{id: "commonmark-0.29", kind: "published-specification", dateLabel: "6 April 2019 (version label)", url: "https://spec.commonmark.org/0.29/", bytes: 514631, sha256: "e0a5fd9adb8886111b0208f7256cdccdb590fb5b081eb8b2bf621e55f60a771a"},
				{id: "commonmark-0.30", kind: "published-specification", dateLabel: "19 June 2021 (version label)", url: "https://spec.commonmark.org/0.30/", bytes: 515296, sha256: "ff53804c4e87e1a05efecfeebcf705e12c37b240515ec8ad845a1a6c16d63571"},
			]
			locators: ["https://spec.commonmark.org/0.29/#html-blocks", "https://spec.commonmark.org/0.30/#html-blocks", "https://spec.commonmark.org/0.30/#example-171"]
			reuseReference: "https://creativecommons.org/licenses/by-sa/4.0/"
			questions: [
				"For an unindented standalone textarea opening tag that is outside any existing HTML block, what ends the raw block in each edition, and can it start while a paragraph is open?",
				"Does the selected published spec or its example establish what a named deployed Markdown renderer does?",
			]
		},
		{
			id: "python-packaging-license"
			artifacts: [
				{id: "pep-621", kind: "final-pep", dateLabel: "6 December 2023 (source commit)", url: "https://raw.githubusercontent.com/python/peps/f8f3b5eec54b7e78031e01af0a9909e0d69c425e/peps/pep-0621.rst", bytes: 30167, sha256: "ebf02993fb35b92e8df2cb4fda32db4631fee968503ae9f796815e253d04cae2"},
				{id: "pep-639", kind: "final-pep", dateLabel: "24 January 2025 (source commit)", url: "https://raw.githubusercontent.com/python/peps/7c650b756dcb7c6541e02b99a9d187c089cd8497/peps/pep-0639.rst", bytes: 33887, sha256: "0143e14bdeb02b95d43484df7a29990e2d25376d81fdb119b9afef7433769f94"},
				{id: "pyproject-jan", kind: "specification-source", dateLabel: "7 January 2025 (source commit)", url: "https://raw.githubusercontent.com/pypa/packaging.python.org/b55403272c274eef06f6003992c35a9358c5da06/source/specifications/pyproject-toml.rst", bytes: 18596, sha256: "244d1e69a41b9f88162118242a7a710425ba0d177554c2c933dfb81b2bfa6397"},
				{id: "pyproject-before-1838", kind: "specification-source", dateLabel: "First parent of the 26 March 2025 merge", url: "https://raw.githubusercontent.com/python/packaging.python.org/99469d7350011480ce93413c96b8cca8adca2a49/source/specifications/pyproject-toml.rst", bytes: 18304, sha256: "91258223a1d51c9172111e65fef47e3ee4fca7c3c9972b4cb27c08a3edf52cf8"},
				{id: "pyproject-merge-1838", kind: "merged-source", dateLabel: "26 March 2025 (merge)", url: "https://raw.githubusercontent.com/python/packaging.python.org/29e2df4886cdd83a893115f6978a946789c0af15/source/specifications/pyproject-toml.rst", bytes: 18960, sha256: "da6ead78f286fa85b62d28a086e8e0a9c2b0b3fca0bfa305cb7785be135c986f"},
				{id: "pyproject-toml", kind: "specification-source", dateLabel: "18 November 2026 (source commit)", url: "https://raw.githubusercontent.com/pypa/packaging.python.org/4e564b4daf1cae8270b4c61138ae2bb3f4aa8ccf/source/specifications/pyproject-toml.rst", bytes: 26288, sha256: "d0119909fd8bc618ad37c6c5f5330da492ef0c4d7562792a6362368947c462d2"},
			]
			locators: ["https://peps.python.org/pep-0621/#license", "https://peps.python.org/pep-0639/#deprecate-license-key-table-subkeys", "https://packaging.python.org/en/latest/specifications/pyproject-toml/#license", "https://github.com/python/packaging.python.org/pull/1838", "https://github.com/python/packaging.python.org/pull/1838#discussion_r2014301107"]
			// PEP notice only; the PyPA source snapshots are link-only.
			reuseReference: "https://peps.python.org/pep-0639/#copyright"
			questions: [
				"Was the table form removed or deprecated? Does license-files = [] count as absent for the amendment's compatibility rule?",
				"Which source states the compatibility rule, and do the PyPA snapshots establish a repeal or tool support?",
			]
		},
	]
}
