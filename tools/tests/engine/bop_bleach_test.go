//go:build js && wasm

package main

import "testing"

// Read the installed animation file so the test follows the same action IDs
// and group/number pairs a transformation actually uses.
func bleachAnimationTable(t *testing.T, c *Char) {
	t.Helper()
	gi := c.gi()
	def, err := LoadText(gi.def)
	if err != nil {
		t.Fatal(err)
	}
	lines := SplitAndTrim(def, "\n")
	var file string
	for i := 0; i < len(lines); {
		section, name, _ := ReadIniSection(lines, &i)
		if name == "files" {
			file = section["anim"]
			break
		}
	}
	if file == "" {
		t.Fatal("missing animation file in", gi.def)
	}
	gi.palettedata = newPaldata()
	err = LoadFile(&file, []string{gi.def}, "", func(path string) error {
		text, err := LoadText(path)
		if err != nil {
			return err
		}
		index := 0
		gi.animTable = ReadAnimationTable(path, gi.sff, nil, SplitAndTrim(text, "\n"), &index, false)
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
}

func TestMatchBleachForms(t *testing.T) {
	type opening struct{ state, action int32 }
	// State numbers and animation numbers differ for several releases.
	for _, tc := range []struct {
		key    string
		starts []opening
	}{
		{"ichigo", []opening{{800, 800}, {814, 814}, {15800, 15800}, {2800, 2800}}},
		{"byakuya", []opening{{700, 700}}},
		{"ikkaku", []opening{{800, 800}}},
		{"kenpachi", []opening{{2700, 700}, {3700, 800}, {4700, 900}, {4710, 910}}},
		{"toshiro", []opening{{800, 800}, {190000, 190000}}},
		{"shunsui", []opening{{2000, 2000}}},
		{"renji", []opening{{3500, 132501}}},
	} {
		t.Run(tc.key, func(t *testing.T) {
			c, _ := matchScript(t, tc.key)
			bleachAnimationTable(t, c)
			c.localcoord = 320
			c.mapArray = make(map[string]float32)
			for _, first := range tc.starts {
				checkBleachStart(t, c, bopMotion[tc.key], first.state, first.action)
			}
		})
	}
}

func checkBleachStart(t *testing.T, c *Char, atlas bopAtlas, state, want int32) {
	t.Helper()
	sb, ok := c.gi().states[state]
	if !ok {
		t.Fatal("missing state", state)
	}
	c.anim = nil
	c.ss.no, c.ss.sb, c.ss.time, c.power = state, sb, 0, c.powerMax
	sb.init(c)
	if c.anim == nil || c.animNo != want || len(c.anim.frames) == 0 {
		t.Fatalf("state %d needs action %d, got %d", state, want, c.animNo)
	}
	first := c.anim.frames[0]
	if _, ok := atlas.pose(uint16(first.Group), uint16(first.Number)); !ok {
		t.Errorf("action %d missing opening drawing %d,%d", want, first.Group, first.Number)
	}
}
