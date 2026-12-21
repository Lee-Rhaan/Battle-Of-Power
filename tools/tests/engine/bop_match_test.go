//go:build js && wasm

package main

import (
	"os"
	"path/filepath"
	"testing"
)

// Run against the installed scripts in a disposable engine test process.
// Exercise actual compiled controllers without loading audio or textures.
func matchScript(t *testing.T, key string) (*Char, *Char) {
	t.Helper()
	root := os.Getenv("BOP_CHAR_ROOT")
	if root == "" {
		t.Fatal("set BOP_CHAR_ROOT to the installed content/chars directory")
	}
	sys.fightScreen.round = &FightScreenRound{}
	sys.stage = &Stage{}
	sys.round, sys.intro = 1, 0
	c, e := newChar(0, 0), newChar(1, 0)
	sys.chars[0], sys.chars[1] = []*Char{c}, []*Char{e}
	c.id, e.id, c.teamside, e.teamside = 1, 2, 0, 1
	c.facing, c.localscl, e.localscl = 1, 1, 1
	sys.charList = CharList{idMap: make(map[int32]*Char)}
	sys.charList.add(c)
	sys.charList.add(e)
	c.gi().def = filepath.Join(root, key, key+".def")
	c.gi().sff = newSff()
	sys.ignoreMostErrors = true
	states, err := newCharCompiler().Compile(0, c.gi().def, nil)
	if err != nil {
		t.Fatal(key, err)
	}
	c.gi().states = states
	c.powerMax = 3000
	for _, fighter := range []*Char{c, e} {
		fighter.lifeMax, fighter.life = 4000, 4000
		fighter.setCtrl(true)
		fighter.ss.stateType, fighter.ss.moveType = ST_S, MT_I
	}
	return c, e
}

func TestMatchEntei(t *testing.T) {
	c, e := matchScript(t, "ace")
	for _, facing := range []float32{-1, 1} {
		for _, gap := range []float32{-45, 38, 105, 260, 470} {
			c.ss.no, c.ss.time, c.ss.sb = 3260, 0, c.gi().states[3260]
			c.facing = facing
			c.pos[0], c.pos[1], e.pos[0] = -39*facing, -363.762, gap*facing
			c.ss.sb.run(c)
			// 71 updates from the scaled release point to the Y >= -10 trigger.
			delta := c.pos[0] + c.vel[0]*facing*71 - e.pos[0]
			if Abs(delta) > 1 || c.vel[1] != 5 {
				t.Errorf("facing %f gap %f velocity %v miss %f", facing, gap, c.vel, delta)
			}
			initial := c.vel[0]
			e.pos[0] += 80
			c.ss.time++
			c.ss.sb.run(c)
			if c.vel[0] != initial {
				t.Error("projectile retargeted after release")
			}
		}
	}
}

func TestMatchHaki(t *testing.T) {
	c, _ := matchScript(t, "jinbei_pintax")
	for _, vy := range []float32{-10, 0, 2} {
		c.ss.no, c.ss.time, c.ss.sb = 990, 0, c.gi().states[990]
		c.pos[1], c.vel[1] = -85, vy
		c.ss.sb.run(c)
		if c.vel[1] != 4 {
			t.Errorf("expected descent after velocity %f, got %v", vy, c.vel)
		}
	}
}

func TestMatchScale(t *testing.T) {
	for _, sign := range []float32{1, -1} {
		rp := RenderParams{x: 100, xts: sign, xbs: sign, ys: 1, size: [2]uint16{34, 69}}
		pose := bopPose{source: [6]float32{34, 69, 0, 0, 34, 69}, rect: [4]int32{0, 0, 252, 368}}
		bopFitBody(&rp, pose)
		if Abs(rp.x+rp.xts*17-(100+sign*17)) > .001 || rp.ys != 1 || Abs(rp.xts*34-sign*45.9) > .01 {
			t.Fatal("unstable centre or scale", rp.x, rp.xts)
		}
	}
}

func TestMatchCharge(t *testing.T) {
	for _, key := range []string{"ace", "akainu", "crocodile", "doflamingo", "fujitora", "kid", "lucci", "law", "shanks", "kuma", "ben_ultimate_alien"} {
		c, e := matchScript(t, key)
		c.setAILevel(8)
		e.pos[0], c.power = 170, 0
		c.ss.no, c.ss.sb, c.ss.time = 889990, c.gi().states[889990], 1
		c.ss.sb.run(c)
		if c.ss.no != 889990 || c.power <= 0 {
			t.Errorf("%s missing gain in state %d, power %d", key, c.ss.no, c.power)
		}
		e.pos[0], c.ss.time = 25, 2
		c.ss.sb.run(c)
		if c.ss.no != 0 {
			t.Errorf("%s failed to exit charge at close range", key)
		}
		c.setAILevel(0)
	}
}

func TestMatchRoster(t *testing.T) {
	root := os.Getenv("BOP_CHAR_ROOT")
	entries, err := os.ReadDir(root)
	if err != nil {
		t.Fatal(err)
	}
	count := 0
	for _, entry := range entries {
		key := entry.Name()
		if _, err := os.Stat(filepath.Join(root, key, key+".def")); os.IsNotExist(err) {
			continue
		}
		t.Run(key, func(t *testing.T) {
			c, _ := matchScript(t, key)
			if _, playable := bop30Profiles[key]; playable {
				checkMatchRoutes(t, c, key)
			}
		})
		count++
	}
	if count < 203 {
		t.Fatalf("incomplete roster, found %d", count)
	}
}

// Repeated opportunities at full meter should produce several distinct
// techniques. Hold spacing constant to isolate the selector from movement.
func TestMatchWhitebeard(t *testing.T) {
	for _, key := range []string{"whitebeard", "whitebeard_prime"} {
		c, e := matchScript(t, key)
		c.setAILevel(8)
		c.mapArray = make(map[string]float32)
		m := bop29Memory{state: -999, life: c.life}
		choices := map[int32]int{}
		selector := c.gi().states[-2]
		for i := int32(0); i < 600; i++ {
			c.setCtrl(true)
			c.power = c.powerMax
			c.ss.no, c.ss.time, c.ss.stateType, c.ss.moveType = 0, 16, ST_S, MT_I
			e.pos[0] = 75
			e.interPos = e.pos
			sys.matchTime = i * 30
			bop30Tick(c, &m, sys.matchTime)
			m.state = 0
			c.minus = -2
			if !selector.run(c) {
				continue
			}
			state := c.ss.no
			if state >= 1000 {
				choices[state]++
			}
			c.ss.moveType = MT_A
			c.setCtrl(false)
			sys.matchTime += 25
			bop30Tick(c, &m, sys.matchTime)
			m.state = state
		}
		c.setAILevel(0)
		if len(choices) < 3 {
			t.Errorf("%s insufficient variety at full meter %v", key, choices)
		}
	}
}
