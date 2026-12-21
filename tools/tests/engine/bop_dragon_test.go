//go:build js && wasm

package main

import "testing"

// Check actual compiled openings against their AIR actions and packed sprites.
// Include alternate releases even when they do not use a transformation variable.
func TestMatchDragonBallOpenings(t *testing.T) {
	type opening struct{ state, action int32 }
	for _, tc := range []struct {
		key    string
		starts []opening
	}{
		{"android_17", []opening{{1600, 1600}}},
		{"beerus", []opening{{1600, 1600}, {1700, 1600}, {1800, 1600}}},
		{"broly", []opening{{700, 700}, {800, 800}}},
		{"buutenks_ismael", []opening{{200, 200}}},
		{"cell", []opening{{1700, 1100}}},
		{"champa_micheal", []opening{{200, 200}}},
		{"dyspo_saxcreed", []opening{{200, 200}}},
		{"frieza", []opening{{701, 700}}},
		{"fused_zamasu_micheal", []opening{{800, 800}}},
		{"gogeta", []opening{{800, 800}, {802, 802}, {804, 803}, {806, 805}, {810, 809}, {812, 810}, {830, 898}, {31300, 31300}, {31700, 31700}, {37700, 37700}}},
		{"gohan", []opening{{700, 700}, {800, 800}, {900, 900}, {1900, 1900}}},
		{"goku_dbs", []opening{{700, 700}, {800, 800}, {900, 900}, {1900, 1900}, {1901, 901}, {1903, 1903}, {1906, 1904}}},
		{"goku_gt_rafamugen", []opening{{700, 700}, {800, 800}, {900, 900}, {1900, 1900}}},
		{"goku_majin_projectex", []opening{{200, 200}}},
		{"gotenks_mikel", []opening{{800, 700}, {900, 700}, {1700, 1400}}},
		{"hit", []opening{{1600, 1600}}},
		{"janemba_knightmare", []opening{{200, 200}}},
		{"jiren", []opening{{620, 400}}},
		{"jiren_full_power", []opening{{620, 400}, {1600, 1600}, {1700, 1700}, {1800, 1800}}},
		{"kefla_doly", []opening{{1600, 1600}}},
		{"kid_buu", []opening{{200, 200}}},
		{"majin_buu", []opening{{1600, 1000}, {1700, 605}, {1800, 1800}}},
		{"master_roshi_definitive", []opening{{200, 200}}},
		{"piccolo_planeptune", []opening{{200, 200}}},
		{"toppo_salah", []opening{{800, 800}}},
		{"trunks", []opening{{610, 610}, {900, 700}, {11610, 11610}}},
		{"vegeta", []opening{{700, 700}, {800, 800}, {1700, 1700}, {1800, 1800}, {1900, 1900}, {12200, 12200}}},
		{"vegeta_majin_doly", []opening{{1600, 1600}}},
		{"vegeta_omni_god", []opening{{200, 200}}},
		{"vegito", []opening{{800, 800}, {803, 803}, {12670, 12670}, {12675, 12655}, {12800, 12800}}},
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

func TestMatchDragonBallBuu(t *testing.T) {
	c, enemy := matchScript(t, "majin_buu")
	matchAnimationTable(t, c)
	c.localcoord, c.palfx, c.mapArray = 320, newPalFX(), make(map[string]float32)
	c.minus = 0
	oldLimit, oldProjs := sys.cfg.Config.ProjectileMax, sys.projs[0]
	sys.cfg.Config.ProjectileMax = 8
	defer func() {
		sys.cfg.Config.ProjectileMax, sys.projs[0] = oldLimit, oldProjs
	}()
	enemy.pos[0] = 130
	for _, tc := range []struct{ n, anim, cost, count int32 }{
		{1600, 1000, 500, 1}, {1700, 605, 500, 0}, {1800, 1800, 1500, 3},
	} {
		sys.projs[0] = nil
		checkMatchStart(t, c, bopMotion["majin_buu"], tc.n, tc.anim)
		if c.power != c.powerMax-tc.cost {
			t.Fatal("wrong power cost", tc.n, c.power)
		}
		for tick := int32(0); tick <= 90; tick++ {
			c.ss.time = tick
			if c.ss.sb.run(c) {
				break
			}
			c.anim.Action()
		}
		if c.ss.no != 0 || int32(len(sys.projs[0])) != tc.count {
			t.Fatal("special did not release or recover", tc.n, c.ss.no, len(sys.projs[0]))
		}
		if tc.n == 1800 {
			for i, p := range sys.projs[0] {
				if p.pos[0] != enemy.pos[0]+float32(i-1)*24 || p.removetime != 28 {
					t.Fatal("grenade placement or lifetime", p.pos, p.removetime)
				}
			}
		}
	}
}

func TestMatchDragonBallPalette(t *testing.T) {
	c, _ := matchScript(t, "android_17")
	gi := c.gi()
	gi.sff.header.Version[0] = 2
	spr := &Sprite{palidx: 0}
	gi.sff.sprites[[2]uint16{0, 0}] = spr
	gi.palettedata = newPaldata()
	gi.palettedata.palList.PalTable = map[[2]uint16]int{{1, 1}: 1}
	draw := &SpriteData{anim: &Animation{spr: spr, sff: gi.sff}, pfx: &PalFX{remap: []int{1, 0, 2}}}
	if !bopOriginalPalette(c, draw) {
		t.Fatal("lost Android 17's default outfit")
	}
	draw.pfx.remap[0] = 2
	if bopOriginalPalette(c, draw) {
		t.Fatal("replaced an alternate costume")
	}
}

func TestMatchDragonBallSpentHelpers(t *testing.T) {
	for _, tc := range []struct {
		key            string
		state, timeout int32
	}{
		{"jiren_full_power", 3241, 240},
		{"vegeta_majin_doly", 1115, 120},
	} {
		c, _ := matchScript(t, tc.key)
		helper := newChar(0, 1)
		helper.localscl = 1
		helper.id = 3
		helper.ss.no, helper.ss.sb, helper.ss.time = tc.state, c.gi().states[tc.state], tc.timeout
		helper.ss.sb.run(helper)
		if !helper.csf(CSF_destroy) {
			t.Fatal(tc.key, "missed attack stayed active", tc.state)
		}
	}
}
