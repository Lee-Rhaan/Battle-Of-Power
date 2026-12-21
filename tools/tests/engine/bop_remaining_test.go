//go:build js && wasm

package main

import "testing"

// Exercise a normal attack and a second route in each of the final 30 packs.
// Resolve the animation through the compiled state. The two numbers can differ.
func TestMatchRemainingOpenings(t *testing.T) {
	for _, tc := range []struct {
		key                                          string
		normal, normalAction, special, specialAction int32
	}{
		{"abyss_rugal", 200, 200, 2310, 2210},
		{"akuma", 200, 201, 3900, 3200},
		{"baki_hanma", 200, 200, 1200, 1200},
		{"bang", 200, 200, 3200, 3095},
		{"ben_master_control", 200, 200, 6300, 6000},
		{"ben_ultimate_alien", 200, 200, 32600, 32600},
		{"deadpool", 200, 200, 1200, 1200},
		{"edward_elric", 200, 200, 1000, 1000},
		{"furnace_sonic", 200, 200, 22006, 22005},
		{"garou", 200, 200, 11060, 11100},
		{"garou_cosmic", 200, 200, 13610, 13610},
		{"genos", 200, 200, 1100, 1100},
		{"gojo", 200, 200, 2902, 2901},
		{"gouken", 200, 205, 3150, 3150},
		{"jay_garrick", 200, 200, 1100, 1100},
		{"ken", 230, 230, 3210, 3210},
		{"kratos", 200, 200, 18060, 18100},
		{"m_bison", 200, 201, 3077, 3052},
		{"orochi_bluerose", 200, 200, 1400, 1400},
		{"reverse_flash_kimisei", 200, 200, 3000, 3000},
		{"ryu", 200, 200, 1210, 1200},
		{"sagat", 201, 201, 1610, 155011},
		{"saitama", 200, 200, 3000, 3000},
		{"sonic_2017x", 200, 200, 2610, 2330},
		{"sukuna_heian", 200, 200, 1303, 1301},
		{"sukuna_shibuya", 220, 220, 10500, 10400},
		{"sun_wukong_htdd", 200, 200, 1600, 1300},
		{"sung_jinwoo", 200, 200, 14002, 14002},
		{"tanjiro", 240, 240, 13900, 2348},
		{"tatsumaki_kuro", 200, 200, 3001, 1302},
	} {
		t.Run(tc.key, func(t *testing.T) {
			c, _ := matchScript(t, tc.key)
			matchAnimationTable(t, c)
			c.localcoord = 320
			c.mapArray = make(map[string]float32)
			atlas := bopMotion[tc.key]
			checkMatchStart(t, c, atlas, tc.normal, tc.normalAction)
			if tc.key == "orochi_bluerose" {
				frames := c.anim.frames
				if len(frames) < 2 || frames[0].Group != -1 || frames[0].Time != 8 ||
					frames[1].Group != 9 || frames[1].Number != 10 {
					t.Fatal("action 200 should hold eight invisible ticks before sprite 9,10")
				}
			}
			checkMatchStart(t, c, atlas, tc.special, tc.specialAction)
		})
	}
}
