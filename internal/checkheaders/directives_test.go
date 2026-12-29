// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only

package checkheaders

import (
	"reflect"
	"testing"
)

// The line of the `#`, the directive and its target as written.
func TestIncludes(t *testing.T) {
	for _, c := range []struct {
		text string
		want []include
	}{
		{"", nil},
		{"#include <a>", []include{{1, "include", "<a>"}}},
		{"\n/* x\n*/ # /**/ include /**/ \"a//b.h\" // c\n", []include{{3, "include", `"a//b.h"`}}},
		{"#inc\\\nlude \\  \n <a>\nint x;\n%:import <b>\n", []include{{1, "include", "<a>"}, {5, "import", "<b>"}}},
		{"#include <a/*b>\n#include_next \"c\"\n", []include{{1, "include", "<a/*b>"}, {2, "include_next", `"c"`}}},
		{"#include <a> R\"(\n#include <b>\n)\"\n", []include{{1, "include", "<a> R\"\""}, {2, "include", "<b>"}}},
		{"x = 'a'R\"(\n#include <a>\n)\"\n", []include{{2, "include", "<a>"}}},
		{"// a \\\n#include <a>\n#include HEADER(1)\n", []include{{3, "include", "HEADER(1)"}}},
		{"x = u8R\"d(\\\n#include <a>\n)d\"; #include <b>\n#include <c>\n", []include{{4, "include", "<c>"}}},
		{"c = '\"'; n = 0x1'F; /*\n#include <a>\n*/\n#include <b>\n", []include{{4, "include", "<b>"}}},
		{"s = \"/*\"; FOOR\"(\"; // )\"\n#include <a>\n", []include{{2, "include", "<a>"}}},
		{"double v = 0x1.F'Fp0; /*\nR\"(\n*/\n#include <a>\n// )\"\n", []include{{4, "include", "<a>"}}},
		{"v = .5'0e-1'0 + '\"'; /*\n#include <a>\n*/\n#include <b>\n", []include{{4, "include", "<b>"}}},
		{"#define S \"\\\"/*\"\n#include <a>\n/* open\n#include <b>\n", []include{{2, "include", "<a>"}}},
	} {
		if got := includes(c.text); !reflect.DeepEqual(got, c.want) {
			t.Errorf("%q: %v, want %v", c.text, got, c.want)
		}
	}
}
