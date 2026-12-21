package main

// One plan per root fighter, reset with bopStrategy. Times below are active
// simulation ticks. Decisions use completed frames and never read queued input.
type bopIntent uint8

const (
	bopNeutral bopIntent = iota
	bopClose
	bopCover
	bopBait
	bopPunish
	bopBuild
	bopPress
	bopIntercept
)

type bopDuel struct {
	recovery                                                     bool
	intent                                                       bopIntent
	until, punishUntil, baitUntil, baitRest                      int32
	attackAge, threatAge, blockUntil, projectileUntil            int32
	enemyAttack, lastOpener, lastAttack, streak                  int32
	shotFlags                                                    int32
	lastGuard, lastWound                                         int32
	guardRun, hitRun                                             int32
	previousGap, approach, gap, altitude                         float32
	style                                                        int
	guardLow, incoming, projectile, attacking, contact, airborne bool
	stagger                                                      bopImpulse
	opening                                                      bopOpening
}

func (d *bopDuel) observeOpponent(e *Char, clock int32, attacking, contact bool) {
	if attacking {
		if !d.attacking {
			d.streak = bopSequence(d.lastOpener == e.ss.no && clock-d.lastAttack < 300, d.streak)
			d.lastOpener, d.lastAttack = e.ss.no, clock
			d.contact, d.attackAge = false, 0
		}
		d.attackAge++
		d.contact = d.contact || contact
		d.enemyAttack = e.ss.no
	} else if d.attacking && !d.contact && d.attackAge >= 5 && e.ss.moveType == MT_I && !e.inGuardState() {
		// A real swing just ended without contact. Do not confuse a hit,
		// throw, block or an interrupted move with whiff recovery.
		d.punishUntil = clock + 18
	}
	d.attacking = attacking
}

func bopSequence(continues bool, old int32) int32 {
	if continues {
		return min(old+1, 8)
	}
	return 1
}

// A projectile counts only if it is approaching this fighter's lane. Sample
// on alternate ticks and bound work even in effect-heavy character packs.
func bopIncoming(c, e *Char) int32 {
	shots := sys.projs[e.playerNo]
	for _, s := range shots[:min(24, len(shots))] {
		if s == nil || !s.isActive() || s.hits <= 0 || s.hitdef.guardflag == 0 || s.platform {
			continue
		}
		dx := c.pos[0]*c.localscl - s.pos[0]*s.localscl
		speed := s.velocity[0] * s.facing * s.localscl
		if dx*speed <= 0 || Abs(dx) > Abs(speed)*16+24*c.localscl {
			continue
		}
		y := s.pos[1] + s.velocity[1]*min(float32(16), dx/speed)
		height := (c.pos[1]*c.localscl - y*s.localscl) / c.localscl
		if height >= -16 && height <= 90 {
			return s.hitdef.guardflag
		}
	}
	return 0
}

// Read a live hit definition only after the normal reaction delay. A standing
// sweep can hit low, and a crouching animation need not be a low attack.
func bopLowGuard(flags int32, crouching bool) bool {
	switch flags & int32(HF_M) {
	case int32(HF_L):
		return true
	case int32(HF_H):
		return false
	}
	return crouching
}

// Learn from the actual attack state, including computed native commands and
// dash attacks that never passed through the ranked list. A multi-state move
// is one opening. Rest begins on recovery, not when a long move was selected.
type bopOpening struct {
	state, end, run, guarded, free int32
	active, hit, blocked           bool
}

func (o *bopOpening) observe(c *Char, t int32) {
	if c.ss.moveType == MT_A {
		if !o.active {
			o.run = bopSequence(o.state == c.ss.no && t-o.end < 480, o.run)
			o.state, o.active, o.hit, o.blocked = c.ss.no, true, false, false
		}
		o.hit = o.hit || c.moveHit() > 0
		o.blocked = o.blocked || c.moveGuarded() > 0
		return
	}
	if (c.ctrl() || bopShukakuNeutral(c)) && c.ss.moveType == MT_I {
		o.free = min(o.free+1, 20)
	}
	if o.active {
		o.active, o.end, o.free = false, t, 0
		if o.blocked && !o.hit {
			o.guarded = min(o.guarded+1, 4)
		} else if o.hit || c.ss.moveType == MT_H {
			o.guarded = 0
		}
	}
}

func (o *bopOpening) recovering(n, t int32) bool {
	if o.active || o.state != n || o.end == 0 {
		return false
	}
	wait := int32(60)
	if !o.hit {
		wait = 84
	}
	if o.run >= 2 {
		wait += 96
	}
	// If the opponent monopolized the clock, still give another move a
	// few actionable frames to compete. Always expire even without control.
	return t-o.end < wait || t-o.end < 300 && o.free < min(20, 9*o.run)
}

func (d *bopDuel) contacts(c *Char, clock int32) {
	if c.ss.moveType != MT_H || c.ss.time > 1 {
		return
	}
	// 151/153/155 and the 50x1 recovery states are follow-through,
	// not additional impacts. Hit pause can repeat the first frame.
	switch c.ss.no {
	case 150, 152, 154:
		if d.lastGuard > 0 && clock-d.lastGuard < 3 {
			return
		}
		d.guardRun = bopSequence(d.lastGuard > 0 && clock-d.lastGuard < 105, d.guardRun)
		d.lastGuard = clock
		d.punishUntil = clock + 28
	case 5000, 5010:
		if c.ghv.guarded || c.ghv.hitcount < 1 || d.lastWound > 0 && clock-d.lastWound < 3 {
			return
		}
		d.hitRun = bopSequence(d.lastWound > 0 && clock-d.lastWound < 70, d.hitRun)
		d.lastWound = clock
		d.punishUntil = 0
	}
}

func (d *bopDuel) read(c, e *Char, p *bopStrategy, style int) {
	x := &p.exchange
	t := x.clock
	d.style = style
	d.gap = max(float32(0), Abs(c.distX(e, c))-c.sizeWidth[0]-e.sizeWidth[0]*e.localscl/c.localscl)
	if t > 1 {
		d.approach = .65*d.approach + .35*Clamp(d.previousGap-d.gap, float32(-9), float32(9))
	}
	d.previousGap = d.gap
	d.altitude = Abs(c.distY(e, c))
	d.airborne = e.ss.stateType == ST_A
	d.observeOpponent(e, t, e.ss.moveType == MT_A && e.ss.sb.playerNo == e.playerNo, e.moveHit() > 0 || e.moveGuarded() > 0)
	d.contacts(c, t)
	d.opening.observe(c, t)
	d.readThreat(c, e, p, t)
	if !c.ctrl() || c.ss.moveType != MT_I {
		d.intent = bopNeutral
		if c.inGuardState() && t <= d.blockUntil {
			d.intent = bopCover
		}
		return
	}
	d.choose(p, t, c.getPower(), c.powerMax, e.ss.stateType == ST_L)
}

func (d *bopDuel) readThreat(c, e *Char, p *bopStrategy, t int32) {
	if t%2 == 0 {
		if flags := bopIncoming(c, e); flags != 0 {
			d.projectileUntil, d.shotFlags = t+4, flags
		}
	}
	d.projectile = t <= d.projectileUntil || c.inguarddist && !d.attacking
	d.incoming = d.projectile || d.attacking && (c.inguarddist || d.gap-5*d.approach < 65 && d.altitude < 94)
	if d.incoming {
		d.threatAge = min(180, d.threatAge+1)
	} else {
		d.threatAge = 0
	}
	// The first read has a reaction delay. Recognizable sequences are
	// easier to defend. A committed guard lasts across impact and recovery.
	if d.canRead(p, t, int32(c.getAILevel())) {
		d.blockUntil = t + 9
		flags := e.hitdef.guardflag
		if t <= d.projectileUntil {
			flags = d.shotFlags
		}
		d.guardLow = bopLowGuard(flags, e.ss.stateType == ST_C && !d.projectile)
	}
}

func (d *bopDuel) canRead(p *bopStrategy, t, level int32) bool {
	if !d.incoming || d.threatAge > 27 {
		return false
	}
	delay := max(int32(3), 12-level-Clamp(d.streak-1, int32(0), int32(2)))
	if d.threatAge != delay && d.threatAge != delay+11 {
		return false
	}
	chance := int32(30) + 5*level + 7*min(d.streak, 4)
	if d.style == 1 || d.projectile || d.hitRun >= 2 && t-d.lastWound < 90 {
		chance += 18
	}
	return p.mix(d.enemyAttack+97, t) < chance
}

func (d *bopDuel) choose(p *bopStrategy, t, power, capacity int32, down bool) {
	x := &p.exchange
	switch {
	case t <= d.blockUntil && (d.incoming || d.threatAge == 0 && t+4 <= d.blockUntil):
		d.intent = bopCover
	case !d.incoming && (t <= d.punishUntil || x.charging || x.vulnerable):
		d.intent = bopPunish
	case d.airborne && d.gap < 78 && d.altitude > 22:
		d.intent = bopIntercept
	case x.response > 0 && x.retreat:
		d.intent = bopBait
	case !d.incoming && capacity > 0 && power*2 < capacity && (d.gap > 125 || down && d.gap > 70):
		d.intent = bopBuild
	case t < d.baitUntil && d.gap < 76 && x.retreat:
		d.intent = bopBait
	case t < d.until && (d.intent == bopClose || d.intent == bopPress):
		return
	default:
		d.commit(p, t)
	}
}

func (d *bopDuel) commit(p *bopStrategy, t int32) {
	x := &p.exchange
	d.until = t + 9 + p.mix(812, t)%9
	d.intent = bopPress
	if d.gap > 42 {
		d.intent = bopClose
		return
	}
	chance := int32(13)
	if d.style == 1 || d.streak >= 2 || d.opening.guarded >= 2 {
		chance += 19
	}
	if x.retreat && d.gap < 38 && d.baitRest <= t && !d.incoming && p.mix(97, t) < chance {
		d.intent = bopBait
		d.baitUntil = t + 8
		d.baitRest = t + 115
	}
}

// Positive means move towards the opponent, negative means hold back.
// The input reader still handles facing, SOCD, native command buffering
// and any fighter-specific input restrictions.
func (d *bopDuel) direction() int {
	switch d.intent {
	case bopCover, bopBait:
		return -1
	case bopClose, bopPunish, bopIntercept, bopPress:
		if d.gap > 18 {
			return 1
		}
	case bopBuild:
		if d.gap > 170 {
			return 1
		}
	}
	return 0
}

func (d *bopDuel) adjustment(m bopMove, kind int) int32 {
	if bonus := d.guardMix(m, kind); bonus != 0 {
		return bonus
	}
	switch d.intent {
	case bopCover:
		if kind == 3 {
			return 400
		}
		if kind == 2 || kind == 0 {
			return -470
		}
	case bopBuild:
		if kind == 2 {
			return 325
		}
		if kind == 0 {
			return 140
		}
	case bopPunish, bopIntercept:
		return d.punishBonus(m, kind)
	case bopClose:
		if m.projectile && d.gap > 85 {
			return 160
		}
		if kind == 4 {
			return 95
		}
	case bopPress:
		if m.direct && !m.throw && d.gap < 40 {
			return 95
		}
	}
	return 0
}

// A throw beats a predictable guard at close range. At longer range,
// prefer to reposition or vary the line of attack.
func (d *bopDuel) guardMix(m bopMove, kind int) int32 {
	if d.opening.guarded >= 2 && !d.airborne && d.intent != bopCover {
		if m.throw && d.gap < 30 {
			return 390
		}
		if kind == 4 && d.gap < 55 {
			return 185
		}
		if m.projectile && d.gap > 65 {
			return 120
		}
	}
	return 0
}

func (d *bopDuel) punishBonus(m bopMove, kind int) int32 {
	if kind == 2 {
		return -520
	}
	if m.direct && d.gap < 48 && !m.throw {
		return 245
	}
	if m.projectile && d.gap >= 48 {
		return 270
	}
	if kind == 4 && d.gap > 80 {
		return 150
	}
	if kind == 1 && d.gap < 90 {
		return 180
	}
	return 0
}

// Defer only neutral openers. Native cancels, hit confirms, counters and
// internal follow-ups retain the pack's own timing and resource checks.
func (d *bopDuel) hold(p *bopStrategy, kind string, n int32, attack bool) bool {
	if d.intent == bopNeutral || kind == "counter" || kind == "mobility" {
		return false
	}
	if d.intent == bopCover {
		return true
	}
	if kind == "charge" {
		return d.incoming || d.intent == bopPunish && d.gap < 110
	}
	if !attack || kind == "form" {
		return false
	}
	if d.intent == bopBait && !d.incoming && !p.moves[n].throw {
		return true
	}
	m := p.moves[n]
	if m.throw && !m.projectile && (d.gap > 39 || d.airborne) && p.exchange.quiet < 12 {
		return true
	}
	// Do not swing another short normal into empty space while approaching.
	// Never permanently lock out a command on an unusual fighter.
	return kind == "" && !m.projectile && d.gap > 69 &&
		p.exchange.quiet < 24 && d.intent == bopClose && n >= 200 && n < 500
}
