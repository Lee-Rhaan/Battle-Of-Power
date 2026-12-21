//go:build js && wasm

package main

import "testing"

func TestMatchOpeningMemory(t *testing.T) {
	p := bopStrategy{moves: map[int32]bopMove{
		200: {id: 1, direct: true}, 210: {id: 2, direct: true}, 220: {id: 3, projectile: true},
	}}
	p.observe(200, 1, true, false, true)
	p.observe(200, 2, true, true, false)
	p.observe(0, 3, true, false, false)
	if p.history[1].state != 0 || !p.history[0].hit || p.rest(0, 40) != 1 {
		t.Fatal("a multi-hit move must occupy one history slot")
	}
	p.observe(210, 12, true, false, false)
	p.observe(0, 13, true, false, false)
	if !p.history[0].missed || p.rest(1, 14) != 1 || p.score(210, 14) >= p.score(200, 14) {
		t.Fatal("missing at this distance should reduce the move's priority")
	}
	miss := p.score(210, 20)
	p.band = 2
	if p.score(210, 20) <= miss || p.score(220, 20) <= 0 {
		t.Fatal("distance should change the response")
	}
	p.observe(220, 21, true, false, false)
	p.observe(0, 22, true, false, false)
	if p.history[0].missed {
		t.Fatal("a projectile could still be travelling")
	}
	p.observe(200, 24, true, false, false)
	p.observe(210, 25, false, false, false)
	if p.active || p.history[0].missed || p.rest(0, 560) != 0 || p.score(200, 560) != 0 {
		t.Fatal("borrowed states must not create misses or permanent exclusions")
	}
}

func TestMatchObjectiveRelease(t *testing.T) {
	c, e := matchScript(t, "goku_dbs")
	c.setAILevel(8)
	defer c.setAILevel(0)
	c.mapArray = make(map[string]float32)
	c.ss.sb = c.gi().states[0]
	c.ss.sb.playerNo = c.playerNo
	e.pos[0] = 140
	m := bop29Memory{state: -999, life: c.life}
	bop30Tick(c, &m, 12)
	m.state = 0
	r := bop33Routes["goku_dbs"][800]
	c.mapArray[r.ready] = 13
	c.varSet(2, 1)
	m.bop41Since = 12
	c.power = 400
	bop33Rank(c, &m, 24, [6]float32{})
	if m.bop40Goal != 800 || c.mapArray["bop33_save"] == 0 {
		t.Fatal("failed to plan a discounted form")
	}
	c.power = 500
	bop33Rank(c, &m, 36, [6]float32{})
	if c.mapArray["bop33_save"] != 0 || m.bop40Goal != 800 {
		t.Fatal("a funded objective must allow alternatives")
	}
	m.bop41Since = 40
	bop33Rank(c, &m, 48, [6]float32{})
	if m.bop40Goal != 0 {
		t.Fatal("old objective survived a transformation")
	}
}

func TestMatchRecoveredCommands(t *testing.T) {
	for key, targets := range map[string][]int32{
		"bang": {610}, "blackbeard_kuro": {70}, "sagat": {254, 30099, 31099, 32099},
		"reverse_flash_kimisei": {110, 115}, "sukuna_shibuya": {80}, "m_bison": {750},
	} {
		t.Run(key, func(t *testing.T) {
			c, _ := matchScript(t, key)
			c.localcoord = 320
			c.mapArray = make(map[string]float32)
			matchAnimationTable(t, c)
			for _, n := range targets {
				sb, ok := c.gi().states[n]
				if !ok {
					t.Fatal("missing destination", n)
				}
				c.ss.no, c.ss.time, c.ss.sb, c.power = n, 0, sb, 3000
				sb.init(c)
				if c.anim == nil || len(c.anim.frames) == 0 {
					t.Fatal("missing opening animation", n, c.animNo)
				}
				switch n {
				case 750:
					sb.run(c)
					if c.power != 1000 || c.ss.no != 750 {
						t.Fatal("counter cost or startup", c.power, c.ss.no)
					}
					c.ss.time = 2
					sb.run(c)
					if c.ss.no != 220 {
						t.Fatal("counter remained in held pose", c.ss.no)
					}
				case 80:
					c.gi().velocity.jump.neu[1] = -8
					c.ss.time = 4
					sb.run(c)
					if c.ss.no != 50 || c.vel[1] != -10 {
						t.Fatal("super jump failed to launch", c.ss.no, c.vel)
					}
				}
			}
		})
	}
}

// Compile every selectable pack. Exercise the actual StateDef, including
// forms that assign their animation in a time-zero controller.
func checkMatchRoutes(t *testing.T, c *Char, key string) {
	t.Helper()
	if len(bopMoves[key]) == 0 || !bopRecoveryOwner(c.playerNo) {
		t.Fatal("missing fighter metadata", key)
	}
	for _, n := range bopAlternatives[key] {
		if _, ok := c.gi().states[n]; !ok || bopMoves[key][n].scoreKey == "" {
			t.Errorf("invalid alternate attack %d", n)
		}
	}
	loaded := false
	for n, r := range bop33Routes[key] {
		sb, ok := c.gi().states[n]
		if !ok {
			t.Errorf("missing ranked state %d", n)
			continue
		}
		if r.kind != 0 {
			continue
		}
		if !loaded {
			matchAnimationTable(t, c)
			c.localcoord = 320
			c.mapArray = make(map[string]float32)
			loaded = true
		}
		c.anim = nil
		c.ss.no, c.ss.sb, c.ss.time, c.power = n, sb, 0, c.powerMax
		sb.init(c)
		if c.anim == nil && (n == 99671 || key == "sanji" && n == 900) {
			sb.run(c)
		}
		if c.anim == nil || len(c.anim.frames) == 0 {
			t.Errorf("form %d missing opening action %d", n, c.animNo)
		}
	}
}

func TestMatchObitoActivation(t *testing.T) {
	c, _ := matchScript(t, "obito")
	c.mapArray = make(map[string]float32)
	c.localcoord = 320
	c.minus = -3
	sb := c.gi().states[-3]
	sb.run(c)
	if c.varGet(2).ToI() != 0 {
		t.Fatal("lost base moves before activating Rikudou")
	}
	h := newChar(0, 1)
	h.helperId, h.id = 950, 3
	sys.chars[0] = append(sys.chars[0], h)
	sys.charList.add(h)
	sb.run(c)
	if c.varGet(2).ToI() != 1 {
		t.Fatal("Rikudou helper failed to activate form")
	}
}

func TestMatchGearFiveGuard(t *testing.T) {
	c, e := matchScript(t, "luffy")
	c.setAILevel(8)
	defer c.setAILevel(0)
	c.localcoord, e.localcoord = 320, 320
	c.mapArray, e.mapArray = make(map[string]float32), make(map[string]float32)
	c.gi().palettedata = newPaldata()
	sys.gameWidth, sys.gameHeight, sys.preMatchTime = 320, 240, 0
	Srand(8328)
	bop30Sequence = 23412
	m := bop29Memory{state: -999, life: c.life}
	sb := c.gi().states[-2]
	for i := int32(0); i < 36; i++ {
		decisionScene(c, e, i)
		c.varSet(16, 1)
		e.ss.moveType = MT_A
		c.power = 0
		sys.matchTime = 12 + i*36
		bop30Tick(c, &m, sys.matchTime)
		m.state = 0
		c.minus = -2
		if sb.run(c) && c.ss.no == 130 {
			return
		}
	}
	t.Fatal("Gear 5 lost its standing reversal against an incoming attack")
}
