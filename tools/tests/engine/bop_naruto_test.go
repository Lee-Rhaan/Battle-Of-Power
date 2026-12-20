//go:build js && wasm

package main

import "testing"

func TestNarutoHelpers(t *testing.T) {
	c, _ := matchScript(t, "naruto")
	c.localcoord = 320
	h := newChar(0, 1)
	h.id = 3
	h.stateChange1(29350, 0)
	if h.csf(CSF_destroy) || h.ss.no != 29350 {
		t.Fatal("lost a live summon")
	}
	h.stateChange1(987654, 0)
	if !h.csf(CSF_destroy) {
		t.Fatal("missing helper state retained a copy")
	}
	e := Explod{playerno: 0, time: 24, removetime: -1}
	if e.bopOrphaned(c) || !e.bopOrphaned(nil) {
		t.Fatal("persistent effect lifetime")
	}
	e.removetime = 60
	if e.bopOrphaned(nil) {
		t.Fatal("cut short a timed effect")
	}
	e.removetime, e.anim = -2, &Animation{totaltime: 50}
	if e.bopOrphaned(nil) {
		t.Fatal("cut short a finite animation")
	}
	e.anim.totaltime = -1
	if !e.bopOrphaned(nil) {
		t.Fatal("orphaned held animation")
	}
}

func TestNarutoCharge(t *testing.T) {
	for _, key := range []string{"itachi", "kakashi"} {
		c, _ := matchScript(t, key)
		c.localcoord = 320
		c.ss.no, c.ss.time, c.ss.sb = 39501, 8, c.gi().states[39501]
		c.power, c.minus = c.powerMax, -2
		c.setAILevel(8)
		c.ss.sb.run(c)
		c.setAILevel(0)
		if c.ss.no != 39001 {
			t.Errorf("%s left Susanoo charge for %d", key, c.ss.no)
		}
	}
}

func TestNarutoRecovery(t *testing.T) {
	c, enemy := matchScript(t, "rock_lee")
	c.localcoord, enemy.localcoord = 320, 320
	enemy.ss.sb, enemy.ss.no = c.gi().states[105053], 105053
	enemy.minus = -4
	enemy.vel[1], enemy.pos[1] = -8, -2000
	enemy.setCtrl(false)
	enemy.hitPauseTime = 1
	for i := 0; i < 150; i++ {
		enemy.bopRecoveryTick()
	}
	if enemy.bopRecovery.outside != 0 {
		t.Fatal("counted hit pause")
	}
	enemy.hitPauseTime, enemy.bindTime = 0, -1
	for i := 0; i < 125; i++ {
		enemy.bopRecoveryTick()
	}
	if enemy.ss.no != 105053 {
		t.Fatal("interrupted a live grab")
	}
	enemy.bindTime = 0
	enemy.bopRecoveryTick()
	if enemy.ss.no != 50 || enemy.pos[1] != -48 || enemy.vel[1] <= 0 || !enemy.ctrl() {
		t.Fatal("victim did not return to descent", enemy.ss.no, enemy.pos, enemy.vel)
	}
	c.ss.no, c.ss.time, c.aimg = 0, 15, &AfterImage{time: -1}
	c.bopRecoveryTick()
	if c.aimg.time != 0 {
		t.Fatal("unbounded trail survived return to neutral")
	}
}

func TestNarutoGuardian(t *testing.T) {
	for _, tc := range []struct {
		key   string
		group uint16
		dst   int32
		solid bool
	}{
		{"kakashi", 3000, 255, true}, {"kakashi", 7201, 255, false},
		{"itachi", 4090, 255, true}, {"madara_all_forms", 30000, 255, true},
		{"sasuke", 3000, 64, false}, {"luffy", 3000, 255, false},
	} {
		rp := RenderParams{blendMode: TT_add, blendAlpha: [2]int32{225, tc.dst}}
		rp.bopUV[2] = 1
		bopGuardianBlend(&rp, tc.key, tc.group)
		if (rp.blendMode == TT_none) != tc.solid || rp.blendAlpha[0] != 225 {
			t.Errorf("unexpected guardian blend for %v", tc)
		}
	}
}
