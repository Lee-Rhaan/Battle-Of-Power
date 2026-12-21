package main

// These windows describe the opponent on the completed tick. Only select
// among legal routes, never splice a new state into an active animation.
type bopOpportunityRead struct {
	power, life, reserve, deadline, source, hitUntil, counterUntil int32
	lastSwing, lastBox, missedAt, previousForm, recheck            int32
	wasSwing, touched, confirmed, unsafeCharge, lowLife, guard     bool
}

func (o *bopOpportunityRead) recovery(e *Char, t int32) {
	o.deadline = 0
	if e.ss.sb.playerNo != e.playerNo || e.bindTime != 0 || e.inGuardState() || e.ss.stateType == ST_L {
		o.wasSwing, o.missedAt = false, 0
		return
	}
	if e.ss.moveType != MT_A {
		o.afterSwing(e, t)
		return
	}
	if !o.wasSwing || o.lastSwing != e.ss.no {
		o.lastSwing, o.lastBox, o.touched, o.missedAt = e.ss.no, 0, false, 0
	}
	o.wasSwing = true
	o.touched = o.touched || e.moveContact() != 0
	if bopActiveBox(e) {
		o.lastBox = t
		return
	}
	// A gap between two active frames is not recovery. Require that
	// the current, finite AIR sequence has no further attack boxes.
	if o.touched || o.lastBox <= 0 || t-o.lastBox < 2 || e.ctrl() || e.anim == nil {
		return
	}
	o.deadline = bopTail(e)
}

func bopTail(e *Char) int32 {
	left := -e.animTime()
	a := e.anim
	if left <= 0 || left > 36 || a.curelem < 0 || int(a.curelem) >= len(a.frames) {
		return 0
	}
	remaining := a.frames[a.curelem:]
	if len(remaining) > 40 {
		return 0
	}
	for _, f := range remaining {
		if len(f.Clsn1) > 0 || f.Time < 0 {
			return 0
		}
	}
	return left
}

func (p *bopStrategy) assess(c, e *Char) {
	o, d, t := &p.reading, &p.duel, p.exchange.clock
	previous := o.deadline
	o.recovery(e, t)
	d.recovery = o.deadline > 0 && !d.projectile
	if previous == 0 && o.deadline > 0 || o.previousForm != p.form {
		o.recheck = p.lastTick
	}
	o.previousForm = p.form
	o.power, o.life, o.lowLife = c.getPower(), e.life, c.life*5 < c.lifeMax
	o.guard = e.inGuardState()
	o.reserve = 0
	if d.hitRun >= 2 && t-d.lastWound < 110 && d.stagger.rest <= t+30 && !o.lowLife {
		o.reserve = 500
	}
	o.unsafeCharge = d.incoming || d.projectile || d.attacking && (d.gap < 150 || d.approach > 2)
	o.confirm(c, e, d, t)
	if d.recovery && c.ctrl() && c.ss.moveType == MT_I {
		d.intent = bopPunish
		d.incoming = false
		d.blockUntil = 0
		d.punishUntil = t + o.deadline
	}
}

func (o *bopOpportunityRead) confirm(c, e *Char, d *bopDuel, t int32) {
	if c.ss.moveType == MT_H || o.guard || e.ss.moveType != MT_H || e.ss.sb.playerNo != e.playerNo {
		o.hitUntil = 0
	}
	if c.ss.moveType == MT_A && c.moveHit() > 0 && !o.guard && e.ss.moveType == MT_H && e.ss.sb.playerNo == e.playerNo {
		o.source = d.opening.state
		if o.hitUntil == 0 {
			o.recheck = sys.matchTime
		}
		o.hitUntil = t + Clamp(e.ghv.hittime, int32(0), int32(18))
	}
	o.confirmed = o.hitUntil > t && e.ss.stateType != ST_L && e.bindTime == 0
	// This flag only affects reviewed optional AI transitions with
	// an independent native end. A successful hit always takes priority.
	c.mapArray["bop11_reset"] = 0
	if c.moveGuarded() > 0 && !d.opening.hit && (d.opening.guarded > 0 || d.gap > 32 || o.power < o.reserve) {
		c.mapArray["bop11_reset"] = 1
	}
}

func (p *bopStrategy) meterScore(v bopTiming, kind int) int32 {
	o := &p.reading
	switch {
	case kind == 3 && o.counterUntil > p.exchange.clock && p.duel.incoming:
		return 415
	case kind == 2 && o.unsafeCharge:
		return -650
	case kind == 2 && p.duel.intent == bopBuild:
		return 155
	case kind == 0 && p.duel.incoming:
		return -270
	case v.damage >= o.life && o.life > 0 && !o.guard && v.cost <= o.power:
		return 380
	case v.cost > 0 && o.reserve > 0 && o.power-v.cost < o.reserve && !o.confirmed && o.deadline == 0:
		return -345
	case o.guard && v.cost >= 1000 && p.duel.opening.guarded > 0:
		return -185
	case v.cost > 0 && v.damage > 0:
		return min(80, v.damage*250/v.cost)
	}
	return 0
}

func (p *bopStrategy) linkScore(v bopTiming, r bopRecord, m bopMove) int32 {
	o := &p.reading
	left := o.deadline
	if o.confirmed {
		left = o.hitUntil - p.exchange.clock
	}
	if left <= 0 {
		return 0
	}
	if m.throw && o.confirmed {
		return -300
	}
	if r.followFrom != 0 && o.confirmed && r.followFrom == o.source {
		return 330
	}
	if v.start == 0 {
		return 0
	}
	travel := int32(0)
	if m.direct && !m.projectile && v.reach > 0 {
		travel = max(0, int32(p.duel.gap)-v.reach+3) / 4
	}
	if v.start+travel > left {
		return -210
	}
	return 315 - min(90, v.start*4)
}

func (p *bopStrategy) evaluate(n int32, kind int) int32 {
	v, r := p.book.lookup(p.form, n)
	score := p.meterScore(v, kind)
	if kind != 1 && kind != 5 {
		return score
	}
	m := p.moves[n]
	score += p.reachScore(v, r, m) + r.reliability(p.duel.airborne)
	if v.duration > v.last && v.last > 0 && !p.reading.confirmed && (p.duel.incoming || p.reading.guard) {
		score -= min(150, (v.duration-v.last)*3)
	}
	return score + p.linkScore(v, r, m) + p.stanceBonus(n, m, v)
}

// A short decline on both native and ranked entry paths. Reopen after
// eight free ticks so a sparse moveset cannot get stuck saving forever.
func (p *bopStrategy) reconsider(n int32, kind string) bool {
	o := &p.reading
	if kind == "charge" {
		return o.unsafeCharge
	}
	if p.exchange.quiet > 8 || o.confirmed || (kind != "super" && kind != "special") {
		return false
	}
	v, r := p.book.lookup(p.form, n)
	if v.damage >= o.life && o.life > 0 && !o.guard {
		return false
	}
	if o.deadline > 0 {
		return v.start > o.deadline+3
	}
	if o.reserve > 0 && v.cost > 0 && o.power-v.cost < o.reserve {
		return true
	}
	return r.hits+r.blocks >= 3 && !p.moves[n].projectile && p.exchange.distance > float32(r.far+28) && p.duel.approach <= 0
}

func (o *bopOpportunityRead) afterSwing(e *Char, t int32) {
	if e.ctrl() || e.ss.moveType != MT_I {
		o.missedAt = 0
	} else if o.wasSwing && !o.touched && o.lastBox > 0 {
		o.missedAt = t
	}
	o.wasSwing = false
	if o.missedAt > 0 && t-o.missedAt < 24 {
		o.deadline = Clamp(-e.animTime(), int32(0), int32(24))
	}
}
