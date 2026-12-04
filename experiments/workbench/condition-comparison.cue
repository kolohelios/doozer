package workbench

import "list"

#Comparison: {
	operator: "gt" | "ge" | "lt" | "le" | "eq"
	minutes:  int & >=0 & <=1440
	phrase:   string & !=""
}

#ComparisonRule: {
	audience: string & !=""
	route:    string & !=""
	effect:   "use" | "do-not-use"
	quote:    string & !=""
	comparisons: [#Comparison, ...#Comparison] & list.MaxItems(3)
}

#ComparisonExtraction: {
	sources: [=~"^[a-z]+(-[a-z]+)*$"]: {
		disposition: "rules" | "unresolved" | "no-rule"
		if disposition == "rules" {rules: [#ComparisonRule, ...#ComparisonRule] & list.MaxItems(8)}
		if disposition != "rules" {rules: []}
	}
}
