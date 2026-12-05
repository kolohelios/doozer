package standards

#CacheHistorySpan: {
	startByte: int & >=0
	endByte:   int & >startByte
	sha256:    string & =~"^[a-f0-9]{64}$"
}

#CacheHistoryRevision: {
	revision:  int & >=13 & <=19
	uploadDay: string & =~"^20[0-9]{2}-[0-9]{2}-[0-9]{2}$"
	bytes:     int & >0
	sha256:    string & =~"^[a-f0-9]{64}$"
	mustUnderstand: #CacheHistorySpan & {endByte: <=bytes}
	exceptionStated: bool
	changeLog?: #CacheHistorySpan & {endByte: <=bytes}
}

// Metadata only. Upload days are reported dates, not exact visibility times.
httpCacheHistory: {
	status:        "checked-draft-window-and-linked-edit"
	archivePrefix: "https://www.ietf.org/archive/id/draft-ietf-httpbis-cache-"
	draftHistory:  "https://datatracker.ietf.org/doc/draft-ietf-httpbis-cache/history/"
	terms:         "https://trustee.ietf.org/license-info"
	firstInWindow: 14
	revisions: [
		#CacheHistoryRevision & {revision: 13, uploadDay: "2020-12-14", bytes: 99331, sha256: "9f26db833689d94b437f3d93a6f58760837701e4207f766b4eff970b978d0ab8", exceptionStated: false, mustUnderstand: {startByte: 62279, endByte: 62621, sha256: "96cfbf13e8802bb9e92351aa0d95872203a09a93230771a06c92a9df08777c1f"}},
		#CacheHistoryRevision & {revision: 14, uploadDay: "2021-01-12", bytes: 99951, sha256: "42b5993e745a279f86f16c68e822195324ee7e15d51e13afb24558def565a9bd", exceptionStated: true, mustUnderstand: {startByte: 61740, endByte: 62411, sha256: "0680a1e2d1c6a8792b931c25a076c06d8c50d3ae7f4aee3c1691cb8468022946"}, changeLog: {startByte: 98962, endByte: 99130, sha256: "9f8224a1b1f4404406610d1f59b250285ee4b6ad070f4d9cc036aa9932c460e9"}},
		#CacheHistoryRevision & {revision: 15, uploadDay: "2021-03-30", bytes: 102008, sha256: "2d4f39221d22403dac5daa98d0c4517241d2840610d0fd3c4a2d10850f85e4ac", exceptionStated: true, mustUnderstand: {startByte: 62458, endByte: 62977, sha256: "4a3b20f6308c35dde8c1bc5cda88dedaf5b105a81cda65106fef6c9ef48acc7b"}},
		#CacheHistoryRevision & {revision: 16, uploadDay: "2021-05-27", bytes: 106575, sha256: "05dfc6aefed858590eec791442f5fcc68c2d7131010ca7d53c866bafb60c4db4", exceptionStated: true, mustUnderstand: {startByte: 64076, endByte: 64595, sha256: "4a3b20f6308c35dde8c1bc5cda88dedaf5b105a81cda65106fef6c9ef48acc7b"}},
		#CacheHistoryRevision & {revision: 17, uploadDay: "2021-07-25", bytes: 107880, sha256: "b70892c634eef7576b865b7219b9a89045a7fbd80886343abee2075f85c313cb", exceptionStated: true, mustUnderstand: {startByte: 64676, endByte: 65195, sha256: "4a3b20f6308c35dde8c1bc5cda88dedaf5b105a81cda65106fef6c9ef48acc7b"}},
		#CacheHistoryRevision & {revision: 18, uploadDay: "2021-08-18", bytes: 108822, sha256: "daf356bd7edda2f3ba93631a545050776fc07bdccca69e429e6c32190cd3dd0c", exceptionStated: true, mustUnderstand: {startByte: 65335, endByte: 65854, sha256: "4a3b20f6308c35dde8c1bc5cda88dedaf5b105a81cda65106fef6c9ef48acc7b"}},
		#CacheHistoryRevision & {revision: 19, uploadDay: "2021-09-12", bytes: 108946, sha256: "2f1f8e6602d9b9c599325ba467f2a5cbefc81155c7b2316671d64c157cc3907d", exceptionStated: true, mustUnderstand: {startByte: 65404, endByte: 65923, sha256: "4a3b20f6308c35dde8c1bc5cda88dedaf5b105a81cda65106fef6c9ef48acc7b"}},
	]
	editorialRecord: {
		issue:       "https://github.com/httpwg/http-core/issues/661"
		pull:        "https://github.com/httpwg/http-core/pull/668"
		mergeAt:     "2021-01-08T19:32:49Z"
		mergeCommit: "f990da52863152ff88cf6bea887d3394d20c8a17"
		patch:       "https://github.com/httpwg/http-core/commit/b9ad0d23ae9f2bbd481e022fa595b41f3496ca46.patch"
		patchBytes:  2259
		patchSHA256: "444a140368cb1f578d271c32ade5694485f077efe3141da1c3329676b194b6a7"
		technicalSpan: #CacheHistorySpan & {startByte: 543, endByte: 1272, sha256: "af3bdba1474e661d45a2a8e2eff6d818a168e403d94e70e72420e0b65d83c788"}
		boundary: "The numbered draft changelog links the compatibility change to the issue. Issue and PR bodies are locators, not reconstructed historical discussion or evidence of consensus. Merge time is not draft publication time."
	}
}
