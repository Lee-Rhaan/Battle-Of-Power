//go:build js && wasm

package main

import "testing"

func TestMatchV11Tail(t *testing.T) {
	frames := []AnimFrame{{Time: 4}, {Time: 3, Clsn1: [][4]float32{{0, -60, 41, 0}}}, {Time: 12}}
	e := newChar(1, 0)
	e.anim = &Animation{frames: frames, totaltime: 19, curtime: 2}
	if bopTail(e) != 0 {
		t.Fatal("punish during a gap before an active frame")
	}
	e.anim.curelem, e.anim.curtime = 2, 8
	if bopTail(e) != 11 {
		t.Fatal("incorrect remaining recovery")
	}
	e.anim.frames[2].Time = -1
	if bopTail(e) != 0 {
		t.Fatal("unbounded animation was a timed opening")
	}
}

func TestMatchV11Plan(t *testing.T) {
	p := bopStrategy{moves: map[int32]bopMove{200: {direct: true}, 300: {direct: true}}}
	p.book.timings = map[int32]bopTiming{
		200: {start: 4, reach: 32, damage: 40}, 300: {start: 18, reach: 90, damage: 180, cost: 1000},
	}
	p.reading = bopOpportunityRead{deadline: 8, power: 1200, life: 300}
	p.duel.gap = 25
	if p.evaluate(200, 5) <= p.evaluate(300, 5) || !p.canReach() {
		t.Fatal("preferred a move that cannot fit")
	}
	p.duel.gap = 95
	if p.canReach() {
		t.Fatal("attempted an unreachable punish")
	}
	p.reading.deadline, p.reading.reserve = 0, 500
	if !p.reconsider(300, "special") {
		t.Fatal("spent escape reserve")
	}
	p.reading.life = 120
	if p.reconsider(300, "special") {
		t.Fatal("failed to take affordable finisher")
	}
	p.reading.life, p.exchange.quiet = 500, 9
	if p.reconsider(300, "special") {
		t.Fatal("permanent reserve gate")
	}
	p.reading.unsafeCharge = true
	if !p.reconsider(500, "charge") {
		t.Fatal("charged into incoming projectile")
	}
	p.reading.confirmed, p.reading.hitUntil, p.reading.source = true, 24, 200
	if p.linkScore(bopTiming{}, bopRecord{followFrom: 200}, bopMove{}) <= 0 {
		t.Fatal("missed confirmed route")
	}
	p.reading.confirmed = false
	if p.linkScore(bopTiming{}, bopRecord{followFrom: 200}, bopMove{}) != 0 {
		t.Fatal("converted a blocked hit")
	}
}

func TestMatchV11Forms(t *testing.T) {
	for _, n := range []int32{222077, 222088, 224259, 22208, 22211} {
		if bopCombatKind("kaido", n) == "" || bopSpecs["kaido"][n].avatar != 22201 {
			t.Fatal("untracked dragon action", n)
		}
	}
	c, _ := matchScript(t, "kaido")
	c.ss.no = 22208
	if bopStance(c, "kaido", 0) != 22201 {
		t.Fatal("missed dragon form")
	}
	c.ss.no = 0
	if bopStance(c, "kaido", 0) != 0 {
		t.Fatal("stale dragon form")
	}
	slot := bopSlot{22201, 22208}
	b := bopBook{timings: map[int32]bopTiming{22208: {}}, records: map[bopSlot]bopRecord{}}
	b.episode = bopEpisode{slot: slot, air: true, hit: true, first: 8, distance: 124, hp: 500}
	b.endHP = 400
	b.settle(34, false)
	_, base := b.lookup(0, 22208)
	_, form := b.lookup(22201, 22208)
	if base.attempts != 0 || form.airHits != 1 || form.far != 124 || form.damage != 100 {
		t.Fatal("contaminated form evidence", base, form)
	}
}

func TestMatchV11Escape(t *testing.T) {
	c, e := matchScript(t, "genos")
	c.ss.no, c.ss.sb.playerNo, e.ss.sb.playerNo = 5000, 0, 1
	c.hittmp = 0
	c.setCtrl(false)
	c.ghv.p2getp1state = true
	if bopEscape(c, e) {
		t.Fatal("escaped scripted capture")
	}
	c.ghv.p2getp1state = false
	c.setSCF(SCF_dizzy)
	if bopEscape(c, e) {
		t.Fatal("escaped dizzy")
	}
	c.unsetSCF(SCF_dizzy)
	c.minus = 2
	if !bopEscape(c, e) || !c.ctrl() || c.ss.no != 0 || !c.hitOver() || c.unhittableTime != 6 {
		t.Fatal("escape failed to return actionable state")
	}
}

func TestMatchV11Windup(t *testing.T) {
	c, _ := matchScript(t, "komamura")
	p := bopStrategy{}
	c.ss.no = 400
	c.setCtrl(false)
	p.windup.observe(c)
	c.ss.no, c.ss.prevno, c.ss.moveType = 401, 400, MT_A
	p.windup.observe(c)
	p.duel.opening = bopOpening{state: 401, end: 12, run: 2}
	p.exchange.clock = 14
	if p.repeatedWindup(c, 400) {
		t.Fatal("cancelled an internal release")
	}
	c.ss.no, c.ss.moveType = 0, MT_I
	c.setCtrl(true)
	if !p.repeatedWindup(c, 400) || p.repeatedWindup(c, 300) {
		t.Fatal("wrong windup deferred")
	}
	p.exchange.quiet = 13
	if p.repeatedWindup(c, 400) {
		t.Fatal("windup locked out")
	}
}

func TestMatchV11Sand(t *testing.T) {
	a := &Animation{frames: []AnimFrame{{Group: 5, Number: 0, Time: 2}, {Group: 5, Number: 6, Time: 6},
		{Group: 5, Number: 15, Time: 6}, {Group: 5, Number: 3, Time: 6}, {Group: 5, Number: 5, Time: -1}}}
	if !a.bopSandThrow() {
		t.Fatal("unrecognized sand throw")
	}
	a.frames[4].Time = 1
	if a.bopSandThrow() {
		t.Fatal("overbroad group fallback")
	}
}

func TestMatchV11Boxes(t *testing.T) {
	c := newChar(0, 0)
	c.anim = &Animation{frames: []AnimFrame{{Time: 3}, {Time: 2, Clsn1: [][4]float32{{1, -42, 28, 0}}}}}
	c.curFrame = &c.anim.frames[1]
	for _, phase := range []int8{-2, 0, 2} {
		c.minus = phase
		if bopActiveBox(c) != (len(c.getClsn(1)) > 0) {
			t.Fatal("wrong active frame", phase)
		}
	}
	if allocations := testing.AllocsPerRun(100, func() { bopActiveBox(c) }); allocations != 0 {
		t.Fatal("allocated on hot path", allocations)
	}
}
