//go:build js && wasm

package main

import "testing"

func TestMatchDuelRead(t *testing.T) {
	c, e := matchScript(t, "genos")
	var p bopStrategy
	d := &p.duel
	d.gap = 145
	d.choose(&p, 10, 400, 3000, false)
	if d.intent != bopBuild {
		t.Fatal("failed to use a safe charge window")
	}
	p.exchange.charging = true
	d.choose(&p, 11, 400, 3000, false)
	if d.intent != bopPunish || d.direction() != 1 {
		t.Fatal("failed to pursue a charge")
	}
	d.incoming, d.blockUntil = true, 20
	d.choose(&p, 12, 400, 3000, false)
	if d.intent != bopCover || d.direction() != -1 || d.hold(&p, "counter", 600, true) {
		t.Fatal("threat should preempt pursuit and allow counter")
	}
	if !bopLowGuard(int32(HF_L), false) || bopLowGuard(int32(HF_H), true) {
		t.Fatal("wrong guard height")
	}
	old := sys.projs[1]
	defer func() { sys.projs[1] = old }()
	shot := &Projectile{status: ProjActive, hits: 1, localscl: 2, facing: -1}
	shot.hitdef.guardflag = int32(HF_M)
	shot.pos[0], shot.pos[1], shot.velocity[0] = 35, -16, 3
	sys.projs[1] = []*Projectile{nil, shot}
	if bopIncoming(c, e) == 0 {
		t.Fatal("missed approaching shot in a different local scale")
	}
	shot.facing = 1
	if bopIncoming(c, e) != 0 {
		t.Fatal("guarded a receding shot")
	}
	shot.facing, shot.pos[1] = -1, -110
	if bopIncoming(c, e) != 0 {
		t.Fatal("guarded a shot passing overhead")
	}
}

func TestMatchDuelMemory(t *testing.T) {
	c, e := matchScript(t, "genos")
	var d bopDuel
	c.ss.moveType, c.ss.no = MT_A, 200
	d.opening.observe(c, 10)
	c.ss.no = 201
	d.opening.observe(c, 110)
	c.ss.moveType = MT_I
	d.opening.observe(c, 120)
	if !d.opening.recovering(200, 130) || d.opening.recovering(201, 130) || d.opening.recovering(200, 420) {
		t.Fatal("recovery must follow the opener, expire and leave follow-ups available")
	}
	for i := int32(1); i <= 8; i++ {
		d.observeOpponent(e, i, true, i == 3)
	}
	d.observeOpponent(e, 9, false, false)
	if d.punishUntil != 0 {
		t.Fatal("a connected string was treated as a miss")
	}
	for i := int32(10); i <= 18; i++ {
		d.observeOpponent(e, i, true, false)
	}
	d.observeOpponent(e, 19, false, false)
	if d.punishUntil <= 19 || d.streak != 2 {
		t.Fatal("missed a repeated whiff")
	}
}

func TestMatchDuelMovement(t *testing.T) {
	c, e := matchScript(t, "genos")
	old, left, right := bop29Memo, sys.xmin, sys.xmax
	defer func() { bop29Memo = old; sys.xmin, sys.xmax = left, right; c.setAILevel(0); e.setAILevel(0) }()
	sys.xmin, sys.xmax = -160, 160
	sys.stage.leftbound, sys.stage.rightbound, sys.stage.localscl = -200, 200, 1
	for i, f := range []*Char{c, e} {
		f.setAILevel(8)
		f.ss.sb.playerNo = i
		f.setCSF(CSF_stagebound | CSF_screenbound)
		f.mapArray = make(map[string]float32)
		bop29Memo[i] = bop29Memory{id: f.id, plan: bopStrategy{lastTick: sys.matchTime, moves: map[int32]bopMove{}}}
	}
	c.pos[0], e.pos[0] = -160, -120
	c.ss.no, c.ss.time, c.ss.moveType = 150, 1, MT_H
	c.ghv.attr, c.ghv.guarded = int32(AT_NA), true
	c.power = 600
	p := &bop29Memo[0].plan
	p.exchange.clock = 30
	d := &p.duel
	d.contacts(c, 20)
	c.ss.no = 151
	d.contacts(c, 24)
	if d.guardRun != 1 {
		t.Fatal("counted guard recovery as another impact")
	}
	c.ss.no = 150
	d.contacts(c, 30)
	e.setAILevel(0)
	bopResolveDuels(&sys)
	e.setAILevel(8)
	c.bindTime = 3
	bopResolveDuels(&sys)
	c.bindTime = 0
	e.mapArray["bop33_safe"] = 1
	bopResolveDuels(&sys)
	e.mapArray["bop33_safe"] = 0
	if c.power != 600 || e.pos[0] != -120 {
		t.Fatal("spent meter or moved an ineligible pair")
	}
	for i := 0; i < 7; i++ {
		p.exchange.clock++
		bopResolveDuels(&sys)
	}
	if c.power != 350 || d.stagger.repels != 1 || c.pos[0] != -160 || e.pos[0] <= -120 || c.ss.no != 150 {
		t.Fatal("corner push, cost or stun changed", c.power, d.stagger, c.pos, e.pos)
	}
	c.ss.no, c.ghv.guarded, c.ghv.hitcount = 5000, false, 1
	for i := int32(300); i <= 330; i += 10 {
		d.contacts(c, i)
	}
	if k, _ := d.relief(c, 330); k != "" {
		t.Fatal("unfunded breakaway")
	}
	c.power = 500
	c.ghv.attr = int32(AT_NT)
	if k, _ := d.relief(c, 330); k != "" {
		t.Fatal("escaped a throw")
	}
	c.ghv.attr = int32(AT_SA)
	if k, cost := d.relief(c, 330); k != "breakAway" || cost != 500 {
		t.Fatal("missing breakaway")
	}
}

func TestMatchDuelForms(t *testing.T) {
	c, e := matchScript(t, "luffy")
	c.setAILevel(8)
	defer c.setAILevel(0)
	c.mapArray = map[string]float32{"bop_tank_until": float32(sys.matchTime + 600)}
	c.localcoord, e.localcoord = 320, 320
	for _, tc := range []struct {
		prev int32
		gap  float32
		want int32
	}{
		{13600, 30, 13602}, {13602, 30, 13604}, {13604, 120, 13603}, {13608, 120, 13604},
	} {
		e.pos[0] = tc.gap
		c.ss.no, c.ss.prevno, c.ss.sb, c.ss.time = 13601, tc.prev, c.gi().states[13601], 12
		c.ss.sb.run(c)
		if c.ss.no != tc.want {
			t.Fatalf("after %d at %.0f got %d, want %d", tc.prev, tc.gap, c.ss.no, tc.want)
		}
	}
}

func TestMatchDuelPursuit(t *testing.T) {
	c, e := matchScript(t, "genos")
	e.pos[0] = 110
	d := bopDuel{intent: bopPunish, punishUntil: 100, gap: 82}
	if !d.canPursue(c, e, false, 99) || d.canPursue(c, e, false, 101) {
		t.Fatal("incorrect punish window")
	}
	d.incoming = true
	if d.canPursue(c, e, true, 99) {
		t.Fatal("ran through an incoming attack")
	}
	d.incoming = false
	c.facing = -1
	if d.canPursue(c, e, true, 101) {
		t.Fatal("pursuit while facing away")
	}
	v := bopImpulse{kind: "pursuit", left: 6, direction: 1}
	e.pos[0] = -1
	v.step(c, e)
	if v.left > 0 || c.pos[0] != 0 {
		t.Fatal("carried momentum through a side switch")
	}
	d.opening.guarded = 2
	d.gap = 15
	if d.guardMix(bopMove{throw: true}, 5) <= 0 {
		t.Fatal("didn't adapt to a recurring guard")
	}
	d.airborne = true
	if d.guardMix(bopMove{throw: true}, 5) != 0 {
		t.Fatal("preferred ground throw against airborne opponent")
	}
}

func TestMatchDuelCancel(t *testing.T) {
	c, _ := matchScript(t, "whitebeard")
	c.setAILevel(8)
	defer c.setAILevel(0)
	old := bop29Memo[0]
	defer func() { bop29Memo[0] = old }()
	c.ss.sb.playerNo = c.playerNo
	c.ss.moveType, c.ss.no, c.minus, c.power = MT_A, 1500, -3, 500
	bop29Memo[0] = bop29Memory{id: c.id, plan: bopStrategy{lastTick: sys.matchTime, moves: map[int32]bopMove{}}}
	p := &bop29Memo[0].plan
	if !bopDeferOpener(c, 33200) {
		t.Fatal("paid a half bar for the walk")
	}
	c.power = 1000
	if bopDeferOpener(c, 33200) {
		t.Fatal("first affordable walk was blocked")
	}
	p.finisher.observe(33200, "special", 1)
	p.finisher.observe(33201, "", 2)
	p.exchange.clock = 310
	if !bopDeferOpener(c, 33200) || bopDeferOpener(c, 1400) {
		t.Fatal("wrong special deferred")
	}
	p.exchange.clock = 601
	if bopDeferOpener(c, 33200) {
		t.Fatal("permanent walk cooldown")
	}
	p.finisher.observe(1200, "super", 601)
	p.finisher.observe(200, "", 602)
	p.exchange.clock = 630
	if !bopDeferOpener(c, 1200) {
		t.Fatal("unconfirmed cancel bypassed rest")
	}
	c.mctype, c.mctime = MC_Hit, 1
	if bopDeferOpener(c, 1200) {
		t.Fatal("blocked a real hit confirm")
	}
	c.mctime, c.minus = 0, 0
	if bopDeferOpener(c, 1200) {
		t.Fatal("blocked an internal transition")
	}
}
