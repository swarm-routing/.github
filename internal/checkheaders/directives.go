// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only

package checkheaders

import (
	"regexp"
	"strings"
)

// An include is found as the compiler finds it (#121, the review of #1498):
// continued lines are joined, a comment is a space, and the text of a string,
// a raw string or a comment is no directive. Conditionals are not evaluated:
// an include under `#if 0` counts.

var (
	// a backslash that continues the line; GCC lets spaces follow it
	spliceRE = regexp.MustCompile(`\\[ \t\v\f\r]*\n`)
	// `#` or its digraph `%:`, then one of the directives that read a file
	includeRE = regexp.MustCompile(`^` + sp + `*(?:#|%:)` + sp + `*(include|include_next|import)\b(.*)$`)
	// the same up to its target, where `<` and `"` open a file name
	beforeTargetRE = regexp.MustCompile(`^` + sp + `*(?:#|%:)` + sp + `*(?:include|include_next|import)` + sp + `*$`)
)

var rawPrefix = map[string]bool{"R": true, "LR": true, "uR": true, "UR": true, "u8R": true}

// literal stands for a string or character just read: letters right after it
// are its suffix, so the R of `'a'R"(` opens no raw string.
const literal = `"`

// rawDelimMax is the standard's limit on a raw string's delimiter.
const rawDelimMax = 16

// include is one directive: its 1-based line, its name and what follows it.
type include struct {
	line         int
	name, target string
}

// includes returns every include directive of a C++ source.
func includes(text string) []include {
	src, pos := splice(text)
	var out []include
	var line strings.Builder // the logical line, comments as spaces, strings empty
	word := ""               // the identifier or number just read
	first := -1              // the line's first `#` or `%`, in src
	lines, counted := 1, 0   // the line of text[counted]
	flush := func() {
		if m := includeRE.FindStringSubmatch(line.String()); m != nil {
			lines += strings.Count(text[counted:pos[first]], "\n")
			counted = pos[first]
			out = append(out, include{lines, m[1], pyStrip(m[2])})
		}
		line.Reset()
		word, first = "", -1
	}
	for k := 0; k < len(src); {
		rest := src[k:]
		c := src[k]
		switch {
		case c == '\n':
			flush()
			k++
			continue
		case strings.HasPrefix(rest, "/*"):
			end := strings.Index(rest[2:], "*/")
			if end < 0 {
				k = len(src)
			} else {
				k += 2 + end + 2
			}
			line.WriteByte(' ')
			word = ""
			continue
		case strings.HasPrefix(rest, "//"):
			if end := strings.IndexByte(rest, '\n'); end >= 0 {
				k += end
			} else {
				k = len(src)
			}
			continue
		case (c == '<' || c == '"') && beforeTargetRE.MatchString(line.String()):
			// a file name: no comment or escape inside it
			n := fileName(rest)
			line.WriteString(rest[:n])
			k += n
			word = ""
			continue
		case c == '"' && rawPrefix[word] && !includeRE.MatchString(line.String()):
			// after an include's target GCC may drop the line instead: count what
			// follows then, rather than miss an include
			if end := rawEnd(text, pos[k]); end > 0 {
				for k < len(src) && pos[k] < end {
					k++
				}
				line.WriteString(`""`)
				word = literal
				continue
			}
		}
		if c == '"' || c == '\'' {
			line.WriteString(`""`)
			k += quoted(rest)
			word = literal
			continue
		}
		if n := token(rest); n > 0 {
			line.WriteString(rest[:n])
			if word != literal { // else its suffix
				word = rest[:n]
			}
			k += n
			continue
		}
		if first < 0 && (c == '#' || c == '%') {
			first = k
		}
		line.WriteByte(c)
		word = ""
		k++
	}
	flush()
	return out
}

// splice joins continued lines; pos is each byte's offset in text, and text's
// length after the last.
func splice(text string) (src string, pos []int) {
	var b strings.Builder
	at := 0
	add := func(end int) {
		b.WriteString(text[at:end])
		for ; at < end; at++ {
			pos = append(pos, at)
		}
	}
	for _, m := range spliceRE.FindAllStringIndex(text, -1) {
		add(m[0])
		at = m[1]
	}
	add(len(text))
	return b.String(), append(pos, len(text))
}

func isDigit(c byte) bool { return c >= '0' && c <= '9' }

func isWord(c byte) bool {
	return c == '_' || c >= 0x80 || isDigit(c) || c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z'
}

// token is the length of the identifier or number s opens with, or 0. A number
// is the preprocessor's: 0x1.F'Fp-3 is one, its quote and sign included.
func token(s string) int {
	number := isDigit(s[0]) || s[0] == '.' && len(s) > 1 && isDigit(s[1])
	if !number && !isWord(s[0]) {
		return 0
	}
	i := 1
	for i < len(s) {
		switch c := s[i]; {
		case isWord(c) || number && c == '.':
			i++
		case number && c == '\'' && i+1 < len(s) && isWord(s[i+1]):
			i += 2
		case number && (c == '+' || c == '-') && strings.IndexByte("eEpP", s[i-1]) >= 0:
			i++
		default:
			return i
		}
	}
	return i
}

// fileName is the length of the <...> or "..." s opens with, or of its line.
func fileName(s string) int {
	closing := byte('>')
	if s[0] == '"' {
		closing = '"'
	}
	for i := 1; i < len(s); i++ {
		switch s[i] {
		case closing:
			return i + 1
		case '\n':
			return i
		}
	}
	return len(s)
}

// quoted is the length of the string or character literal s opens with. A lone
// quote (`#pragma x don't`) takes the rest of its line, as in GCC.
func quoted(s string) int {
	i := 1
	for ; i < len(s) && s[i] != '\n'; i++ {
		switch s[i] {
		case s[0]:
			return i + 1
		case '\\':
			if i+1 < len(s) && s[i+1] != '\n' {
				i++
			}
		}
	}
	return i
}

// rawEnd is where the raw string whose quote is text[at] ends, or 0 when it is
// none or never ends. It reads the text before line joining, which a raw string keeps.
func rawEnd(text string, at int) int {
	open := strings.IndexByte(text[at:], '(')
	if open < 0 || open-1 > rawDelimMax || strings.ContainsAny(text[at+1:at+open], " )\\\t\v\f\n") {
		return 0
	}
	closing := ")" + text[at+1:at+open] + `"`
	end := strings.Index(text[at+open:], closing)
	if end < 0 {
		return 0
	}
	return at + open + end + len(closing)
}
