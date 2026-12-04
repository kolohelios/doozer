package workbench

import "list"

#ExtractedCondition: {
	audience: string & =~"^[a-z]+(-[a-z]+)*$"
	first:    int & >=0 & <=1440
	last:     null | (int & >=first & <=1440)
	effect:   "use" | "do-not-use"
	route:    string & =~"^[a-z]+(-[a-z]+)*$"
	quote:    string & !=""
}

#SourceConditions: {
	if disposition == "rules" {
		rules: [#ExtractedCondition, ...#ExtractedCondition] & list.MaxItems(8)
	}
	if disposition != "rules" {
		rules: []
	}
	disposition: "rules" | "unresolved" | "no-rule"
}

#ConditionExtraction: {
	sources: [=~"^[a-z]+(-[a-z]+)*$"]: #SourceConditions
}

#FieldCondition: {
	#ExtractedCondition
	last: null | int
	support: {
		audience: string & !=""
		first:    string & !=""
		last:     null | (string & !="")
	}
	if last == null {support: last: null}
	if last != null {support: last: string}
}

#FieldExtraction: {
	sources: [=~"^[a-z]+(-[a-z]+)*$"]: {
		disposition: "rules" | "unresolved" | "no-rule"
		if disposition == "rules" {
			rules: [#FieldCondition, ...#FieldCondition] & list.MaxItems(8)
		}
		if disposition != "rules" {rules: []}
	}
}
