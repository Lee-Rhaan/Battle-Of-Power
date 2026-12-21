//go:build js && wasm

package main

import "testing"

// Read the installed animation file so the test follows the same action IDs
// and group/number pairs a transformation actually uses.
func matchAnimationTable(t *testing.T, c *Char) {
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
			matchAnimationTable(t, c)
			c.localcoord = 320
			c.mapArray = make(map[string]float32)
			for _, first := range tc.starts {
				checkMatchStart(t, c, bopMotion[tc.key], first.state, first.action)
			}
		})
	}
}

func checkMatchStart(t *testing.T, c *Char, atlas bopAtlas, state, want int32) {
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
	// AIR group -1 holds time without requesting a sprite.
	for _, frame := range c.anim.frames {
		if frame.Group == -1 {
			continue
		}
		if _, ok := atlas.pose(uint16(frame.Group), uint16(frame.Number)); !ok {
			t.Errorf("action %d missing opening drawing %d,%d", want, frame.Group, frame.Number)
		}
		return
	}
	t.Errorf("action %d has no drawable frames", want)
}

func TestMatchBleachRecovery(t *testing.T) {
	c, victim := matchScript(t, "toshiro")
	c.localcoord, victim.localcoord = 320, 320
	helper := newChar(0, 1)
	helper.id = 3
	helper.stateChange1(987654, 0)
	if !helper.csf(CSF_destroy) {
		t.Fatal("missing effect left a fighter copy")
	}
	cutIn := Explod{playerno: 0, time: 20, removetime: -1}
	if cutIn.bopOrphaned(c) || !cutIn.bopOrphaned(nil) {
		t.Fatal("orphaned cut-in did not follow its spawner")
	}
	victim.ss.no, victim.ss.sb = 13722, c.gi().states[13722]
	victim.minus, victim.vel[1], victim.pos[1] = -4, -12, -2000
	victim.setCtrl(false)
	for i := 0; i < 119; i++ {
		victim.bopRecoveryTick()
	}
	if victim.ss.no != 13722 {
		t.Fatal("interrupted freeze early")
	}
	victim.bopRecoveryTick()
	if victim.ss.no != 50 || victim.vel[1] <= 0 || !victim.ctrl() {
		t.Fatal("victim remained offscreen")
	}
}

func TestMatchBleachAirDash(t *testing.T) {
	c, _ := matchScript(t, "ichigo")
	matchAnimationTable(t, c)
	c.localcoord = 320
	c.mapArray = make(map[string]float32)
	for _, tc := range []struct{ offset, forward, back int32 }{
		{0, 110, 115}, {2000, 2102, 2107}, {11000, 11110, 11115}, {15000, 15110, 15115},
	} {
		c.varSet(11, tc.offset)
		checkMatchStart(t, c, bopMotion["ichigo"], 62, tc.forward)
		checkMatchStart(t, c, bopMotion["ichigo"], 72, tc.back)
	}
}

func TestMatchBleachPillars(t *testing.T) {
	c, _ := matchScript(t, "toshiro")
	matchAnimationTable(t, c)
	c.localcoord = 320
	c.mapArray = make(map[string]float32)
	checkMatchStart(t, c, bopMotion["toshiro"], 13340, 13340)
	checkMatchStart(t, c, bopMotion["toshiro"], 131600, 131800)
	if c.anim.totaltime <= 50 {
		t.Fatal("cast ended before the large ice pillar")
	}
	if _, ok := c.gi().states[131650]; !ok {
		t.Fatal("small ice pillar missing")
	}
}

func TestMatchBleachPetals(t *testing.T) {
	c, _ := matchScript(t, "byakuya")
	end, ok := c.gi().states[716]
	if !ok {
		t.Fatal("petals have no release state")
	}
	parent := newChar(0, 1)
	parent.ss.no, parent.ss.sb = 716, end
	parent.ss.time = 1
	end.run(parent)
	if parent.csf(CSF_destroy) {
		t.Fatal("petal layers lost their parent too early")
	}
	parent.ss.time = 2
	end.run(parent)
	if !parent.csf(CSF_destroy) {
		t.Fatal("petal spawner did not finish")
	}
}
