//go:build js && wasm

package main

import (
	"os"
	"testing"
)

// Enter an installed move directly to isolate its effects from CPU choice.
// Run real controllers, collision, pauses, damage and both recovery checks.
type abilityCase struct {
	key              string
	move, form       int32
	ticks, interrupt int
	hp, targetHP     int32
	heal, damage     int32
}

func TestLiveAbilities(t *testing.T) {
	if os.Getenv("BOP_CHECK_ABILITIES") != "1" {
		t.Skip("run with duels.py abilities and the installed roster")
	}
	cases := map[string]abilityCase{
		"shield":     {"ichigo", 27300, 2, 550, 0, 3250, 4000, 100, 0},
		"attack":     {"ichigo", 31100, 4, 550, 0, 3250, 4000, 100, 92},
		"cap":        {"ichigo", 31100, 4, 550, 0, 3999, 4000, 1, 92},
		"noSummon":   {"ichigo", 31100, 4, 150, 15, 3250, 4000, 0, 0},
		"noShield":   {"ichigo", 27300, 2, 500, 15, 3250, 4000, 0, 0},
		"full":       {"gojo", 3000, 0, 600, 0, 3250, 4000, 0, 240},
		"short":      {"gojo", 3059, 0, 450, 0, 3250, 4000, 0, 180},
		"nonlethal":  {"gojo", 3059, 0, 450, 0, 3250, 21, 0, 20},
		"noDomain":   {"gojo", 3000, 0, 200, 35, 3250, 4000, 0, 0},
		"finisher":   {"renji", 3000, 0, 1650, 0, 3250, 1200, 0, 1200},
		"noFinisher": {"renji", 3000, 0, 1750, 1350, 3250, 1200, 0, 0},
		"kunai":      {"boruto_sage", 3000, 0, 1250, 0, 3250, 4000, 0, 405},
		"noKunai":    {"boruto_sage", 3000, 0, 1250, 830, 3250, 4000, 0, 0},
		"jiren":      {"jiren", 3000, 0, 850, 0, 3250, 4000, 0, 90},
		"noJiren":    {"jiren", 3000, 0, 850, 290, 3250, 4000, 0, 0},
		"tsunade":    {"tsunade_babydesu", 3000, 0, 1400, 0, 3250, 4000, 0, 450},
		"noTsunade":  {"tsunade_babydesu", 3000, 0, 1400, 830, 3250, 4000, 0, 0},
	}
	for name, tc := range cases {
		t.Run(name, tc.play)
	}
}

func (tc abilityCase) play(t *testing.T) {
	duelInit()
	Srand(203)
	bop30Sequence = 23412
	a, b := duelLoad(t, tc.key, 0), duelLoad(t, "genos", 1)
	startDuel(t, [2]*Char{a, b})
	for _, c := range []*Char{a, b} {
		c.setAILevel(0)
		c.selfState(0, -1, -1, 1, "")
		c.pos[0] = -c.facing * 32.5 / c.localscl
	}
	a.life, a.redLife, a.power = tc.hp, tc.hp, a.powerMax
	b.life, b.redLife = tc.targetHP, tc.targetHP
	if tc.form != 0 {
		a.cnsvar[2] = tc.form
	}
	a.selfState(tc.move, -1, -1, 0, "")
	lastPulse := -45
	for tick := 0; tick < tc.ticks; tick++ {
		if tc.interrupt > 0 && tick == tc.interrupt {
			a.selfState(0, -1, -1, 1, "")
		}
		before := b.life
		sys.curRoundTime--
		sys.curPlayTime++
		duelFrame(&sys)
		if tc.key == "gojo" && before != b.life {
			checkVoidPulse(t, b, tick-lastPulse, lastPulse < 0)
			lastPulse = tick
		}
	}
	if a.life != tc.hp+tc.heal || b.life != tc.targetHP-tc.damage {
		t.Fatalf("got heal %d, damage %d, wanted %d, %d", a.life-tc.hp, tc.targetHP-b.life, tc.heal, tc.damage)
	}
	if b.life > 0 && (!b.ctrl() || b.ss.sb.playerNo != b.playerNo) {
		t.Fatalf("opponent still trapped in state %d", b.ss.no)
	}
	if tc.move == 27300 && tc.interrupt == 0 && a.cnsvar[3] != 1 {
		t.Fatal("Orihime's protection did not activate")
	}
}

func checkVoidPulse(t *testing.T, target *Char, elapsed int, first bool) {
	t.Helper()
	if target.ss.no != 3007 && target.ss.no != 3062 {
		t.Fatal("damage outside capture", target.ss.no)
	}
	if elapsed < 45 || first && target.ss.time > 1 {
		t.Fatal("incorrect Domain pulse timing", elapsed, target.ss.time)
	}
}
