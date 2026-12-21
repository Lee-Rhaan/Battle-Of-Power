//go:build js && wasm

package main

import "testing"

func TestMatchOpenerTiming(t *testing.T) {
	p := bopStrategy{band: 2, lastTick: 140}
	x := &p.exchange
	x.remember(400)
	x.clock = 5
	if !p.shouldWait(400) || p.shouldWait(401) {
		t.Fatal("rapid identical opener or unrelated move suppressed")
	}
	x.clock = 36
	if p.shouldWait(400) {
		t.Fatal("cooldown did not expire")
	}
	x.remember(400)
	x.clock = 75
	if !p.shouldWait(400) {
		t.Fatal("second restart within a short exchange")
	}
	x.clock = 100
	x.distance = 130
	p.history[0] = bopAttempt{state: 200, band: 2, missed: true, end: 110}
	if !p.shouldWait(200) {
		t.Fatal("retrying a whiff without changing distance")
	}
	p.band = 1
	if p.shouldWait(200) {
		t.Fatal("changed range should reopen attack")
	}
}

func TestMatchResponse(t *testing.T) {
	var x bopExchange
	for i := 0; i < 110; i++ {
		x.tempo(true, false, false)
	}
	if x.response != 22 {
		t.Fatal("knockdown consumed response time")
	}
	for i := 0; i < 21; i++ {
		x.tempo(false, true, false)
	}
	if x.response != 1 {
		t.Fatal("wrong wake-up window")
	}
	x.tempo(false, true, false)
	if x.response != 0 {
		t.Fatal("permanent attack lock")
	}
	x.response = 22
	x.tempo(false, false, true)
	if x.response != 0 || x.pressure != 0 {
		t.Fatal("counterattack did not reopen combat")
	}
}

func TestMatchExchangeInput(t *testing.T) {
	c, e := matchScript(t, "genos")
	save := bop29Memo[0]
	defer func() { bop29Memo[0] = save; c.setAILevel(0) }()
	c.ss.sb = c.gi().states[0]
	c.ss.sb.playerNo = c.playerNo
	c.minus = -1
	c.mapArray = make(map[string]float32)
	c.setAILevel(8)
	p := bopStrategy{moves: map[int32]bopMove{400: {id: 1}}, lastTick: sys.matchTime}
	bop29Memo[0] = bop29Memory{id: c.id, plan: p}
	if bopDeferOpener(c, 400) || !bopDeferOpener(c, 400) {
		t.Fatal("first entry must run, immediate repeated entry must wait")
	}
	c.minus = 0
	if bopDeferOpener(c, 400) {
		t.Fatal("intercepted an internal continuation")
	}
	c.minus = -2
	c.ss.sb.playerNo = e.playerNo
	if bopDeferOpener(c, 400) {
		t.Fatal("intercepted borrowed state")
	}
	c.ss.sb.playerNo = c.playerNo
	c.mapArray["bop33_safe"] = 1
	if bopDeferOpener(c, 400) {
		t.Fatal("intercepted safe mode")
	}
	c.mapArray["bop33_safe"] = 0
	x := &bop29Memo[0].plan.exchange
	x.distance, x.charging = 120, true
	buttons := [14]bool{0: true, 4: true, 7: true}
	c.facing = -1
	bopFootwork(c, &buttons)
	if !buttons[2] || buttons[3] || buttons[0] || !buttons[4] || !buttons[7] {
		t.Fatal("incorrect approach or changed attack inputs", buttons)
	}
	x.threat = 7
	if x.direction(40) != -1 {
		t.Fatal("should defend under pressure")
	}
	c.setAILevel(0)
	c.facing = 1
	previous := buttons
	bopFootwork(c, &buttons)
	if bopDeferOpener(c, 400) || buttons != previous {
		t.Fatal("changed human controls")
	}
}

func TestMatchCinematicLimit(t *testing.T) {
	c, v := matchScript(t, "master_roshi_definitive")
	c.ss.no, c.ss.sb, c.ss.moveType = 1301, c.gi().states[1301], MT_A
	v.ss.no, v.ss.sb, v.ss.moveType = 1310, c.gi().states[1310], MT_H
	v.minus = -4
	v.setCtrl(false)
	for i := 0; i < 950; i++ {
		v.bopRecoveryTick()
	}
	if v.ss.no != 1310 || v.ctrl() {
		t.Fatal("released during scripted throw")
	}
	c.ss.moveType = MT_H
	if v.bopCinematic() {
		t.Fatal("interrupted attacker still owns cinematic")
	}
	c.ss.moveType = MT_A
	for i := 950; i < 1700; i++ {
		v.bopRecoveryTick()
	}
	if v.ss.no != 0 || !v.ctrl() {
		t.Fatal("failed to release a stuck throw")
	}
	if bopCapturePair("sagat", 2703, 200) || bopCapturePair("boruto_sage", 0, 3550) {
		t.Fatal("unrelated states exempt from release")
	}
}

// Run both branches with the compiled controllers, including the airborne
// miss and the frame on which the grab connects at its timeout.
func TestMatchContactExits(t *testing.T) {
	for _, tc := range []struct {
		key                    string
		state, tick, hit, miss int32
	}{
		{"as_nodt", 3602, 15, 3603, 0},
		{"goku_dbs", 25602, 30, 25603, 50},
	} {
		for _, contact := range []bool{false, true} {
			c, _ := matchScript(t, tc.key)
			matchAnimationTable(t, c)
			c.localcoord = 320
			sb := c.gi().states[tc.state]
			c.ss.no, c.ss.sb = tc.state, sb
			sb.init(c)
			c.ss.time = tc.tick
			want := tc.miss
			if contact {
				c.mctype, c.mctime = MC_Hit, 1
				want = tc.hit
			}
			sb.run(c)
			if c.ss.no != want {
				t.Errorf("%s on hit=%t got %d, expected %d", tc.key, contact, c.ss.no, want)
			}
		}
	}
}
